"""Offline threaded support tests. Real SQLite, no Telegram requests."""
import asyncio
import re
import tempfile
import unittest
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage

import billing
import storage
import support_tickets as support
from tests.test_support import callback, failure, message, sent_text


OWNER, USER, OTHER = 870001, 870002, 870003


def actions(call):
    return [b.callback_data for row in call.message.answer.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row]


class SupportConversations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for setting in (patch.object(storage, "DB_PATH", Path(self.temp.name) / "conversations.db"),
                        patch.object(billing, "ADMIN_ID", OWNER),
                        patch.object(support, "_drafts", {})):
            setting.start()
            self.addCleanup(setting.stop)
        await storage.init()
        await support.init()
        self.bot = SimpleNamespace(send_message=AsyncMock())

    async def click(self, uid, data, lang="en", **kw):
        call = callback(uid, data, self.bot, **kw)
        await support.on_callback(call, lang)
        return call

    async def ticket(self, uid=USER, nonce="initial"):
        return (await support.submit_ticket(uid, "en", "Initial private question", nonce))[0]

    async def draft_followup(self, tid, body):
        await self.click(USER, f"support:followup:{tid}")
        self.assertTrue(support.has_user_draft(USER))
        msg = message(USER, body)
        self.assertTrue(await support.handle_input(msg, "en"))
        self.assertNotIn(body, str(await storage._rows("SELECT body FROM support_followups")))
        return support._draft_for(USER).token

    async def test_unconfirmed_text_private_then_saved_once_and_owner_only_notified(self):
        tid = await self.ticket()
        view = await self.click(USER, f"support:read:{tid}")
        self.assertIn(f"support:followup:{tid}", actions(view))
        self.assertIn(f"support:conversation:{tid}:0", actions(view))
        denied = await self.click(OTHER, f"support:followup:{tid}")
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        self.assertIsNone(support._draft_for(OTHER))
        denied = await self.click(USER, f"support:followup:{tid}", private=False)
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])

        token = await self.draft_followup(tid, "Cancel this")
        cancel = await self.click(USER, f"support:cancel:{token}")
        self.assertIn("Initial private question", sent_text(cancel.message))
        self.assertEqual(await storage._rows("SELECT id FROM support_followups"), [])
        self.bot.send_message.assert_not_awaited()

        token = await self.draft_followup(tid, "A private <follow-up> & example")
        denied = await self.click(OTHER, f"support:confirm:{token}")
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(await storage._rows("SELECT id FROM support_followups"), [])
        saved = await self.click(USER, f"support:confirm:{token}")
        self.assertIn("saved", sent_text(saved.message))
        await self.click(USER, f"support:confirm:{token}")
        self.assertFalse(support.has_user_draft(USER))
        rows = await storage._rows("SELECT id,body,notify_state,notify_owner_id FROM support_followups")
        self.assertEqual(len(rows), 1)
        fid, body, state, recipient = rows[0]
        self.assertEqual((body, state, recipient), ("A private <follow-up> & example", "sent", OWNER))
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], OWNER)
        self.assertNotIn("A private", self.bot.send_message.await_args.args[1])
        self.assertIn(f"support:followup_read:{fid}", actions(saved))
        user_view = await self.click(USER, f"support:followup_read:{fid}")
        self.assertIn("A private &lt;follow-up&gt; &amp; example", sent_text(user_view.message))
        self.assertNotIn("accepted by Telegram", sent_text(user_view.message))
        self.assertEqual((await support.followup_for(USER, fid)).notify_state, "unknown")
        self.assertIsNone((await support.followup_for(USER, fid)).notify_owner_id)
        self.assertEqual((await support.followup_for(OWNER, fid, owner=True)).notify_state, "sent")
        owner_view = await self.click(OWNER, f"support:owner_followup_read:{fid}")
        self.assertIn("accepted by Telegram", sent_text(owner_view.message))
        for route in (f"support:followup_read:{fid}", f"support:conversation:{tid}:0",
                      f"support:read:{tid}:conversation:0"):
            denied = await self.click(OTHER, route)
            self.assertEqual(sent_text(denied.message), support.COPY["en"]["denied"])
        for route in (f"support:owner_followup_read:{fid}", f"support:owner_conversation:{tid}:0"):
            denied = await self.click(OTHER, route)
            self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
            denied.message.answer.assert_not_awaited()

    async def test_late_followup_remains_unanswered_after_owner_confirms_older_draft(self):
        tid = await self.ticket()
        first_reply = await support.save_reply(OWNER, tid, "First response", "initial-reply")
        self.assertIsNotNone(first_reply)
        self.assertIsNone((await support.ticket_for(USER, tid)).waiting_since)
        first = (await support.save_followup(USER, tid, "First clarification", "f1"))[0]
        ticket = await support.ticket_for(USER, tid)
        self.assertIsNotNone(ticket.waiting_since)
        self.assertEqual(ticket.latest_followup_id, first)
        waiter = await self.click(OWNER, "support:owner_waiting:0")
        self.assertIn(f"support:owner_read:{tid}:owner_waiting:0", actions(waiter))

        begin = await self.click(OWNER, f"support:owner_reply:{tid}")
        self.assertIn("First clarification", sent_text(begin.message))
        self.assertEqual(support._draft_for(OWNER).through_followup_id, first)
        second = (await support.save_followup(USER, tid, "Late clarification", "f2"))[0]
        await support.handle_input(message(OWNER, "Answer first clarification"), "en")
        receipt = await self.click(OWNER, f"support:confirm:{support._draft_for(OWNER).token}")
        self.assertIn(support.COPY["en"]["late_followup"], sent_text(receipt.message))
        self.assertIn(f"support:owner_followup_read:{second}", actions(receipt))
        ticket = await support.ticket_for(USER, tid)
        self.assertEqual(ticket.latest_followup_id, second)
        self.assertEqual(ticket.waiting_since, (await support.followup_for(USER, second)).created)
        self.assertEqual((await storage._rows("SELECT answered_through FROM support_replies ORDER BY id"))[-1][0], first)
        owner_ticket = await self.click(OWNER, f"support:owner_read:{tid}")
        self.assertIn("Late clarification", sent_text(owner_ticket.message))
        self.assertIn("Awaiting reply", sent_text(owner_ticket.message))

        begin = await self.click(OWNER, f"support:owner_reply:{tid}")
        self.assertIn("Late clarification", sent_text(begin.message))
        await support.handle_input(message(OWNER, "Answer late clarification"), "en")
        await self.click(OWNER, f"support:confirm:{support._draft_for(OWNER).token}")
        self.assertIsNone((await support.ticket_for(USER, tid)).waiting_since)
        self.assertEqual(await support._list_for(OWNER, 0, owner=True, waiting_only=True), ([], False))
        user_ticket = await self.click(USER, f"support:read:{tid}")
        self.assertIn("Reply available", sent_text(user_ticket.message))
        self.assertEqual([x.args[0] for x in self.bot.send_message.await_args_list], [USER, USER])
        for sent in self.bot.send_message.await_args_list:
            self.assertIn(f"support:followup:{tid}", [b.callback_data for row in sent.kwargs["reply_markup"].inline_keyboard
                                                     for b in row])

    async def test_limits_are_independent_bounded_and_transactional(self):
        tid = await self.ticket()
        second = await self.ticket(nonce="second")
        self.assertIsNone(await support.save_followup(OTHER, tid, "For another user", "bad"))
        self.assertIsNone(await support.save_followup(USER, tid, "x" * (support.MAX_TEXT + 1), "long"))
        for n in range(support.FOLLOWUP_DAILY_LIMIT - 1):
            self.assertIsNotNone(await support.save_followup(USER, tid, f"Message {n}", f"f{n}"))
        got = await asyncio.gather(support.save_followup(USER, tid, "Final slot first candidate", "last-a"),
                                   support.save_followup(USER, second, "Final slot second candidate", "last-b"))
        self.assertEqual(sum(r is not None for r in got), 1)
        self.assertEqual((await storage._rows("SELECT COUNT(*) FROM support_followups"))[0][0],
                         support.FOLLOWUP_DAILY_LIMIT)
        limits = await support.limits_for_user(USER)
        self.assertEqual((limits["new_remaining"], limits["followup_remaining"]), (1, 0))
        self.assertEqual((limits["new_limit"], limits["followup_limit"], limits["window_sec"], limits["max_text"]),
                         (support.DAILY_LIMIT, support.FOLLOWUP_DAILY_LIMIT, support.WINDOW, support.MAX_TEXT))
        denied = await self.click(USER, f"support:followup:{tid}")
        self.assertIn(str(support.FOLLOWUP_DAILY_LIMIT), denied.answer.await_args.args[0])
        self.assertIsNone(support._draft_for(USER))
        self.assertIsNotNone(await support.submit_ticket(USER, "en", "Third ticket still allowed", "third"))
        self.assertIsNone(await support.submit_ticket(USER, "en", "Fourth ticket not allowed", "fourth"))
        # A separate account is not affected by another user's support limit.
        own = await self.ticket(OTHER, "other")
        self.assertIsNotNone(await support.save_followup(OTHER, own, "Own followup", "own"))
        self.bot.send_message.assert_not_awaited()

    async def test_close_during_draft_cannot_create_new_followup_or_notify(self):
        tid = await self.ticket()
        token = await self.draft_followup(tid, "A clarification before closure")
        await support.close_ticket(OWNER, tid)
        result = await self.click(USER, f"support:confirm:{token}")
        self.assertEqual(sent_text(result.message), support.COPY["en"]["already_closed"])
        self.assertEqual(await storage._rows("SELECT id FROM support_followups"), [])
        self.bot.send_message.assert_not_awaited()
        closed = await self.click(USER, f"support:read:{tid}")
        self.assertNotIn(f"support:followup:{tid}", actions(closed))
        self.assertIn(f"support:conversation:{tid}:0", actions(closed))

    async def test_delivery_retry_requires_owner_confirmation_never_resends_unknown(self):
        tid = await self.ticket()
        fid = (await support.save_followup(USER, tid, "Private details", "failed"))[0]
        self.bot.send_message.side_effect = failure(OWNER)
        self.assertEqual(await support._deliver_followup(self.bot, fid), "failed")
        self.bot.send_message.reset_mock()
        self.bot.send_message.side_effect = None
        with patch.object(billing, "ADMIN_ID", OTHER):
            denied = await self.click(OTHER, f"support:owner_retry_followup:{fid}")
            self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
            self.assertIsNone(await support._deliver_followup(self.bot, fid))
        denied = await self.click(USER, f"support:owner_retry_followup:{fid}")
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        await self.click(OWNER, f"support:owner_retry_followup:{fid}")
        token = support._draft_for(OWNER).token
        self.bot.send_message.assert_not_awaited()
        await self.click(OWNER, f"support:confirm:{token}")
        await self.click(OWNER, f"support:confirm:{token}")
        self.bot.send_message.assert_awaited_once()
        self.assertEqual((await support.followup_for(OWNER, fid, owner=True)).notify_state, "sent")

        uncertain = (await support.save_followup(USER, tid, "Uncertain", "uncertain"))[0]
        self.bot.send_message.side_effect = TelegramNetworkError(
            method=SendMessage(chat_id=OWNER, text="offline"), message="timeout")
        self.assertEqual(await support._deliver_followup(self.bot, uncertain), "unknown")
        interrupted = (await support.save_followup(USER, tid, "Interrupted", "interrupted"))[0]
        self.bot.send_message.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await support._deliver_followup(self.bot, interrupted)
        self.assertEqual((await support.followup_for(OWNER, interrupted, owner=True)).notify_state, "sending")
        await support.init()
        self.bot.send_message.side_effect = None
        self.bot.send_message.reset_mock()
        for row in (uncertain, interrupted):
            denied = await self.click(OWNER, f"support:owner_retry_followup:{row}")
            self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
            self.assertIsNone(await support._deliver_followup(self.bot, row))
        self.bot.send_message.assert_not_awaited()

    async def test_conversation_pagination_localized_safe_and_chronological(self):
        tid = await self.ticket()
        body = "😀" * support.MAX_TEXT
        expected = [("initial", tid)]
        start = 1735689600
        for n in range(support.FOLLOWUP_DAILY_LIMIT):
            with patch.object(support.time, "time", return_value=start + n * 2):
                fid = (await support.save_followup(USER, tid, body, f"thread-{n}"))[0]
                expected.append(("followup", fid))
            with patch.object(support.time, "time", return_value=start + n * 2 + 1):
                rid = (await support.save_reply(OWNER, tid, body, f"reply-{n}", through_followup_id=fid))[3]
                expected.append(("reply", rid))
        first, more = await support._conversation_page(USER, tid, 0)
        second, more2 = await support._conversation_page(USER, tid, 1)
        self.assertTrue(more); self.assertFalse(more2)
        self.assertEqual([(r[0], r[1]) for r in first + second], expected)
        self.assertTrue(all(r[4] == "unknown" for r in first + second))
        for lang, t in support.COPY.items():
            for uid, prefix in ((USER, ""), (OWNER, "owner_")):
                call = await self.click(uid, f"support:{prefix}conversation:{tid}:0", lang)
                text = unescape(re.sub(r"<[^>]*>", "", sent_text(call.message)))
                self.assertIn(t["thread_hint"], text)
                self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4096, lang)
                self.assertTrue(all(len(data.encode()) <= 64 for data in actions(call)))
                self.assertIn(f"support:{prefix}conversation:{tid}:1", actions(call))
                details = await self.click(uid, f"support:{prefix}read:{tid}", lang)
                self.assertIn(f"support:{prefix}conversation:{tid}:1", actions(details))
                self.assertIn(f"support:{prefix}reply_read:{expected[-1][1]}", actions(details))
                page2 = await self.click(uid, f"support:{prefix}conversation:{tid}:10000", lang)
                self.assertIn(f"support:{prefix}conversation:{tid}:0", actions(page2))
                last = await self.click(uid, f"support:{prefix}reply_read:{expected[-1][1]}:1", lang)
                self.assertIn(f"support:{prefix}conversation:{tid}:1", actions(last))
                self.assertEqual(sent_text(last.message).count("😀"), support.MAX_TEXT)
        self.assertEqual(await support._conversation_page(OTHER, tid, 0), ([], False))

    async def test_migration_idempotent_old_replies_and_new_followups(self):
        old = Path(self.temp.name) / "old.db"
        with patch.object(storage, "DB_PATH", old):
            await storage.init()
            async with storage._db() as db:
                await db.execute("CREATE TABLE support_tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL, lang TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open', closed_at REAL)")
                await db.execute("CREATE TABLE support_replies (id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, ticket_id INTEGER NOT NULL, body TEXT NOT NULL, created REAL NOT NULL)")
                await db.execute("INSERT INTO support_tickets (id,nonce,user_id,lang,body,created) VALUES (42,'old',?,'en','Old question',100)", (USER,))
                await db.execute("INSERT INTO support_replies (id,nonce,ticket_id,body,created) VALUES (27,'oldreply',42,'Old reply',200)")
            await support.init()
            await support.init()
            self.assertEqual(await storage._rows("SELECT id,body,delivery_state,answered_through FROM support_replies"),
                             [(27, "Old reply", "unknown", 0)])
            self.assertIsNone((await support.ticket_for(USER, 42)).waiting_since)
            done = await support.save_followup(USER, 42, "New clarification", "f")
            self.assertIsNotNone(done)
            await support.init()
            self.assertEqual(len((await support._conversation_page(USER, 42, 0))[0]), 3)
            self.assertIsNotNone((await support.ticket_for(USER, 42)).waiting_since)

    async def test_exact_nonce_replay_stays_safe_between_chat_and_web(self):
        tid = (await support.submit_ticket(USER, "en", "  Question  ", "web:1"))[0]
        self.assertEqual(await support.submit_ticket(USER, "ru", "Question", "web:1"), (tid, False))
        self.assertIsNone(await support.submit_ticket(USER, "en", "Changed text", "web:1"))
        self.assertIsNone(await support.submit_ticket(OTHER, "en", "Question", "web:1"))
        another = await self.ticket(nonce="another")
        first = (await support.save_followup(USER, tid, "Details", "web:f1"))[0]
        self.assertEqual(await support.save_followup(USER, tid, " Details ", "web:f1"), (first, False))
        self.assertIsNone(await support.save_followup(USER, tid, "Changed details", "web:f1"))
        self.assertIsNone(await support.save_followup(USER, another, "Details", "web:f1"))
        self.assertIsNone(await support.save_followup(OTHER, tid, "Details", "web:f1"))
        await support.close_ticket(OWNER, tid)
        self.assertEqual(await support.save_followup(USER, tid, "Details", "web:f1"), (first, False))
        self.assertEqual((await support.limits_for_user(USER))["followup_remaining"],
                         support.FOLLOWUP_DAILY_LIMIT - 1)
        self.bot.send_message.assert_not_awaited()

    async def test_recent_conversations_surface_old_ticket_with_new_activity(self):
        with patch.object(support.time, "time", return_value=1000):
            old = await self.ticket(nonce="old")
        with patch.object(support.time, "time", return_value=1100):
            recent = await self.ticket(nonce="recent")
        with patch.object(support.time, "time", return_value=1200):
            await support.save_reply(OWNER, old, "A new answer", "answer")
        mine, _ = await support._list_for(USER, 0)
        self.assertEqual([(r[0], r[2]) for r in mine], [(old, 1200), (recent, 1100)])
        waiting, _ = await support._list_for(OWNER, 0, owner=True, waiting_only=True)
        self.assertEqual([(r[0], r[2]) for r in waiting], [(recent, 1100)])
        with patch.object(support.time, "time", return_value=1300):
            await support.save_followup(USER, old, "A fresh issue", "fresh")
        waiting, _ = await support._list_for(OWNER, 0, owner=True, waiting_only=True)
        self.assertEqual([(r[0], r[2]) for r in waiting], [(recent, 1100), (old, 1300)])
        mine, _ = await support._list_for(USER, 0)
        self.assertEqual([(r[0], r[2]) for r in mine], [(old, 1300), (recent, 1100)])

    async def test_invalid_unicode_and_record_id_rejected_before_storage(self):
        tid = await self.ticket()
        for body in ("\x00embedded", "\ud800broken", " " * 4097, "\x01control", "  \t"):
            self.assertFalse(support._bounded(body))
            self.assertIsNone(await support.save_followup(USER, tid, body, "invalid-body"))
        self.assertTrue(support._bounded("Привет\n\t👩‍💻"))
        self.assertIsNone(await support.save_followup(USER, 2**63, "Details", "invalid-id"))
        self.assertIsNone(await support.save_followup(USER, True, "Details", "invalid-bool"))
        self.assertIsNone(await support.ticket_for(USER, 2**63))
        self.assertIsNone(await support.followup_for(USER, 2**63))
        self.assertEqual(await support._conversation_page(USER, 2**63, 0), ([], False))
        self.assertEqual(await support._list_for(USER, -1), ([], False))
        for nonce in (None, 42, "x" * 257, "bad\x00nonce"):
            self.assertIsNone(await support.save_followup(USER, tid, "Details", nonce))
        self.assertEqual(await storage._rows("SELECT id FROM support_followups"), [])

    async def test_author_resolution_requires_one_use_confirmation_keeps_conversation_and_never_notifies(self):
        tid = await self.ticket()
        fid = (await support.save_followup(USER, tid, "I figured it out", "resolved-f"))[0]
        rid = (await support.save_reply(OWNER, tid, "A solved response", "resolved-r", through_followup_id=fid))[3]
        before = (await support._conversation_page(USER, tid, 0))[0]
        view = await self.click(USER, f"support:read:{tid}")
        self.assertIn(f"support:resolve:{tid}", actions(view))
        unauthorized = await self.click(OTHER, f"support:resolve:{tid}")
        self.assertTrue(unauthorized.answer.await_args.kwargs["show_alert"])
        self.assertIsNone(support._draft_for(OTHER))
        self.assertFalse(await support.close_own_ticket(OTHER, tid))
        for lang,t in support.COPY.items():
            confirm = await self.click(USER, f"support:resolve:{tid}", lang)
            self.assertIn(t["resolve_preview"].format(id=tid), sent_text(confirm.message))
            self.assertTrue(support.has_user_draft(USER))
            token = support._draft_for(USER).token
            self.assertEqual((await support.ticket_for(USER, tid)).status, "open")
            self.assertIsNone((await support.ticket_for(USER, tid)).closed_at)
            cancelled = await self.click(USER, f"support:cancel:{token}", lang)
            self.assertIn(f"support:resolve:{tid}", actions(cancelled))
            self.assertEqual((await support.ticket_for(USER, tid)).status,"open")
        self.bot.send_message.assert_not_awaited()

        await self.click(USER, f"support:resolve:{tid}")
        token=support._draft_for(USER).token
        denied=await self.click(OTHER,f"support:confirm:{token}")
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        self.assertEqual((await support.ticket_for(USER, tid)).status,"open")
        # Access to one's support rights remains available even if no bot owner is configured.
        with patch.object(billing,"ADMIN_ID",0):
            closed=await self.click(USER,f"support:confirm:{token}")
        self.assertIn("marked resolved",sent_text(closed.message))
        ticket=await support.ticket_for(USER,tid)
        self.assertEqual(ticket.status,"closed")
        self.assertIsNotNone(ticket.closed_at)
        replay=await self.click(USER,f"support:confirm:{token}")
        self.assertTrue(replay.answer.await_args.kwargs["show_alert"])
        self.assertFalse(support.has_user_draft(USER))
        self.assertFalse(await support.close_own_ticket(USER,tid))
        self.assertFalse(await support.close_ticket(OWNER,tid))
        self.assertEqual((await support._conversation_page(USER, tid, 0))[0],before)
        self.assertIsNotNone(await support.reply_for(USER,rid))
        self.assertIsNotNone(await support.followup_for(USER,fid))
        self.assertIsNone(await support.save_followup(USER,tid,"No new followup","closed-user"))
        self.assertIsNone(await support.save_reply(OWNER,tid,"No new reply","closed-owner"))
        detail=await self.click(USER,f"support:read:{tid}")
        self.assertIn("Closed:",sent_text(detail.message))
        self.assertNotIn(f"support:resolve:{tid}",actions(detail))
        self.assertNotIn(f"support:followup:{tid}",actions(detail))
        self.assertIn(f"support:conversation:{tid}:0",actions(detail))
        self.bot.send_message.assert_not_awaited()

    async def test_owner_and_author_close_race_only_one_changes_open_status(self):
        tid=await self.ticket()
        outcomes=await asyncio.gather(support.close_ticket(OWNER,tid),support.close_own_ticket(USER,tid))
        self.assertEqual(sum(bool(x) for x in outcomes),1)
        self.assertEqual((await support.ticket_for(USER,tid)).status,"closed")
        self.assertFalse(await support.close_own_ticket(USER,tid))
        self.assertFalse(await support.close_own_ticket(OTHER,tid))
        self.assertFalse(await support.close_own_ticket(USER,2**63))
        self.assertFalse(await support.close_own_ticket(True,tid))
        closed=await self.click(USER,f"support:resolve:{tid}")
        self.assertTrue(closed.answer.await_args.kwargs["show_alert"])
        self.assertEqual(closed.answer.await_args.args[0],support.COPY["en"]["already_closed"])
        self.assertIsNone(support._draft_for(USER))
        self.assertEqual(await support._list_for(OWNER,0,owner=True,waiting_only=True),([],False))
        self.bot.send_message.assert_not_awaited()

    async def test_malformed_resolution_callbacks_do_not_create_drafts(self):
        tid=await self.ticket()
        for data in (f"support:resolve:+{tid}",f"support:resolve:{tid}:extra","support:resolve:0",
                     "support:resolve:9223372036854775808","support:resolve:１",
                     f"support:conversation:{tid}:10001",f"support:read:{tid}:conversation:+1"):
            rejected=await self.click(USER,data)
            self.assertTrue(rejected.answer.await_args.kwargs["show_alert"])
            self.assertIsNone(support._draft_for(USER))
        self.assertEqual((await support.ticket_for(USER,tid)).status,"open")
        self.bot.send_message.assert_not_awaited()

    async def test_owner_reply_draft_learns_when_author_closed_the_ticket(self):
        tid=await self.ticket()
        await self.click(OWNER,f"support:owner_reply:{tid}")
        await support.handle_input(message(OWNER,"Prepared response"),"en")
        token=support._draft_for(OWNER).token
        self.assertTrue(await support.close_own_ticket(USER,tid))
        result=await self.click(OWNER,f"support:confirm:{token}")
        self.assertEqual(sent_text(result.message),support.COPY["en"]["already_closed"])
        self.assertIn(f"support:owner_conversation:{tid}:0",actions(result))
        self.assertEqual(await storage._rows("SELECT id FROM support_replies"),[])
        self.bot.send_message.assert_not_awaited()
