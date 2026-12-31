"""Offline support workflow tests. All Telegram methods are AsyncMocks."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import SendMessage

import billing
import storage
import support_tickets as support

OWNER, USER, OTHER = 900, 901, 902


def message(user_id, text=None, private=True):
    return SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE if private else ChatType.GROUP,
                                                id=user_id if private else -100),
                           from_user=SimpleNamespace(id=user_id), text=text, answer=AsyncMock())


def callback(user_id, data, bot, msg=None, private=True):
    return SimpleNamespace(from_user=SimpleNamespace(id=user_id), data=data, bot=bot,
                           message=msg or message(user_id, private=private), answer=AsyncMock())


def sent_text(msg):
    return msg.answer.await_args.args[0]


def failure(target):
    return TelegramBadRequest(method=SendMessage(chat_id=target, text="test"), message="offline mock failure")


class SupportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patcher in (patch.object(storage, "DB_PATH", Path(self.tmp.name) / "support.db"),
                        patch.object(billing, "ADMIN_ID", OWNER), patch.object(support, "_drafts", {})):
            patcher.start()
            self.addCleanup(patcher.stop)
        await storage.init()
        await support.init()
        self.bot = SimpleNamespace(send_message=AsyncMock())

    async def create_through_ui(self, body="My question"):
        start = callback(USER, "support:new", self.bot)
        await support.on_callback(start, "en")
        draft = support._draft_for(USER)
        self.assertIsNone(draft.body)
        msg = message(USER, body)
        self.assertTrue(await support.handle_input(msg, "en"))
        self.assertEqual(await storage._rows("SELECT id FROM support_tickets"), [])
        self.bot.send_message.assert_not_awaited()
        token = support._draft_for(USER).token
        confirm = callback(USER, f"support:confirm:{token}", self.bot)
        await support.on_callback(confirm, "en")
        self.assertIn("saved", sent_text(confirm.message))
        return token, (await storage._rows("SELECT id FROM support_tickets"))[0][0]

    async def test_confirmation_idempotency_owner_only_notification_and_privacy(self):
        token, ticket_id = await self.create_through_ui("My <private> & literal text")
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], OWNER)
        self.assertIn(str(ticket_id), self.bot.send_message.await_args.args[1])
        self.assertNotIn("private", self.bot.send_message.await_args.args[1])
        self.assertEqual((await support.ticket_for(USER, ticket_id)).body, "My <private> & literal text")
        self.assertIsNone(await support.ticket_for(OTHER, ticket_id))
        self.assertIsNone(await support.ticket_for(OTHER, ticket_id, owner=True))
        duplicate = callback(USER, f"support:confirm:{token}", self.bot)
        await support.on_callback(duplicate, "en")
        self.assertTrue(duplicate.answer.await_args.kwargs["show_alert"])
        self.bot.send_message.assert_awaited_once()
        forged = callback(OTHER, f"support:owner_read:{ticket_id}", self.bot)
        await support.on_callback(forged, "en")
        forged.message.answer.assert_not_awaited()
        wrong = callback(OTHER, f"support:read:{ticket_id}", self.bot)
        await support.on_callback(wrong, "en")
        self.assertNotIn("private", sent_text(wrong.message))
        mine = callback(USER, f"support:read:{ticket_id}", self.bot)
        await support.on_callback(mine, "en")
        self.assertIn("&lt;private&gt; &amp; literal", sent_text(mine.message))
        await support.init()
        self.assertIsNotNone(await support.ticket_for(USER, ticket_id))

    async def test_owner_reply_and_close_require_confirmation_and_use_ticket_sender(self):
        _, ticket_id = await self.create_through_ui()
        self.bot.send_message.reset_mock()
        begin = callback(OWNER, f"support:owner_reply:{ticket_id}", self.bot)
        await support.on_callback(begin, "ru")
        self.assertTrue(await support.handle_input(message(OWNER, "Reply <safe> & test"), "ru"))
        self.bot.send_message.assert_not_awaited()
        self.assertIsNone((await support.ticket_for(USER, ticket_id)).latest_reply)
        token = support._draft_for(OWNER).token
        forged = callback(OTHER, f"support:confirm:{token}", self.bot)
        await support.on_callback(forged, "en")
        self.bot.send_message.assert_not_awaited()
        confirm = callback(OWNER, f"support:confirm:{token}", self.bot)
        await support.on_callback(confirm, "ru")
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], USER)
        self.assertIn("Reply &lt;safe&gt; &amp; test", self.bot.send_message.await_args.args[1])
        self.assertEqual((await support.ticket_for(USER, ticket_id)).latest_reply, "Reply <safe> & test")
        duplicate = callback(OWNER, f"support:confirm:{token}", self.bot)
        await support.on_callback(duplicate, "ru")
        self.bot.send_message.assert_awaited_once()
        close = callback(OWNER, f"support:owner_close:{ticket_id}", self.bot)
        await support.on_callback(close, "ru")
        self.assertEqual((await support.ticket_for(USER, ticket_id)).status, "open")
        confirm_close = callback(OWNER, f"support:confirm:{support._draft_for(OWNER).token}", self.bot)
        await support.on_callback(confirm_close, "ru")
        self.assertEqual((await support.ticket_for(USER, ticket_id)).status, "closed")
        self.assertIsNone(await support.save_reply(OWNER, ticket_id, "Late reply", "late"))
        self.assertFalse(await support.close_ticket(OTHER, ticket_id))
        self.assertIsNone(await support.save_reply(OTHER, ticket_id, "forged", "forged"))

    async def test_rate_limit_is_rolling_and_atomic(self):
        now = 1760000000.0
        with patch.object(support.time, "time", return_value=now):
            results = await asyncio.gather(*(support.submit_ticket(USER, "en", "Test", f"nonce-{i}") for i in range(10)))
            accepted = [item for item in results if item]
            self.assertEqual(len(accepted), 3)
            self.assertTrue(all(item[1] for item in accepted))
            self.assertEqual(len(await storage._rows("SELECT id FROM support_tickets")), 3)
            nonce = (await storage._rows("SELECT nonce FROM support_tickets LIMIT 1"))[0][0]
            self.assertFalse((await support.submit_ticket(USER, "en", "Test", nonce))[1])
            self.assertIsNone(await support.submit_ticket(OTHER, "en", "Test", nonce))
        with patch.object(support.time, "time", return_value=now + 86399):
            self.assertIsNone(await support.submit_ticket(USER, "en", "Test", "early"))
        with patch.object(support.time, "time", return_value=now + 86400):
            self.assertIsNotNone(await support.submit_ticket(USER, "en", "Test", "later"))

    async def test_owner_notification_failure_does_not_lose_ticket_or_reply(self):
        self.bot.send_message.side_effect = failure(OWNER)
        _, ticket_id = await self.create_through_ui()
        ticket = await support.ticket_for(OWNER, ticket_id, owner=True)
        self.assertEqual(ticket.user_id, USER)
        self.bot.send_message.side_effect = failure(USER)
        await support.on_callback(callback(OWNER, f"support:owner_reply:{ticket_id}", self.bot), "en")
        await support.handle_input(message(OWNER, "Reply despite blocked notifications"), "en")
        confirm = callback(OWNER, f"support:confirm:{support._draft_for(OWNER).token}", self.bot)
        await support.on_callback(confirm, "en")
        self.assertIn("did not confirm delivery", sent_text(confirm.message))
        self.assertEqual((await support.ticket_for(USER, ticket_id)).latest_reply, "Reply despite blocked notifications")

    async def test_private_context_invalid_text_and_cancel_never_persist_draft(self):
        group = callback(USER, "support:new", self.bot, private=False)
        await support.on_callback(group, "en")
        self.assertIsNone(support._draft_for(USER))
        await support.on_callback(callback(USER, "support:new", self.bot), "en")
        self.assertFalse(await support.handle_input(message(USER, "Group text", private=False), "en"))
        too_long = message(USER, "a" * (support.MAX_TEXT + 1))
        self.assertTrue(await support.handle_input(too_long, "en"))
        self.assertIn("1200", sent_text(too_long))
        self.assertIsNone(support._draft_for(USER).body)
        await support.handle_input(message(USER, "Unconfirmed text"), "en")
        token = support._draft_for(USER).token
        self.assertTrue(support.cancel_input(USER))
        stale = callback(USER, f"support:confirm:{token}", self.bot)
        await support.on_callback(stale, "en")
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(await storage._rows("SELECT id FROM support_tickets"), [])

    async def test_definite_rejection_retry_requires_owner_confirmation_and_original_target(self):
        self.bot.send_message.side_effect = failure(OWNER)
        _, ticket_id = await self.create_through_ui()
        original = await support.ticket_for(OWNER, ticket_id, owner=True)
        self.assertEqual((original.notify_state, original.notify_owner_id), ("failed", OWNER))
        await support.init()
        self.bot.send_message.side_effect = None
        self.bot.send_message.reset_mock()
        # Even another configured owner may not re-notify a former owner.
        with patch.object(billing, "ADMIN_ID", OTHER):
            moved = callback(OTHER, f"support:owner_retry_notify:{ticket_id}", self.bot)
            await support.on_callback(moved, "en")
            self.assertTrue(moved.answer.await_args.kwargs["show_alert"])
            self.assertIsNone(support._draft_for(OTHER))
        forged = callback(USER, f"support:owner_retry_notify:{ticket_id}", self.bot)
        await support.on_callback(forged, "en")
        self.assertTrue(forged.answer.await_args.kwargs["show_alert"])
        await support.on_callback(callback(OWNER, f"support:owner_retry_notify:{ticket_id}", self.bot), "en")
        self.bot.send_message.assert_not_awaited()
        token = support._draft_for(OWNER).token
        await support.on_callback(callback(OWNER, f"support:confirm:{token}", self.bot), "en")
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], OWNER)
        self.assertEqual((await support.ticket_for(OWNER, ticket_id, owner=True)).notify_state, "sent")
        await support.on_callback(callback(OWNER, f"support:confirm:{token}", self.bot), "en")
        self.bot.send_message.assert_awaited_once()
        # A previous definitive reply rejection is independently retryable.
        self.bot.send_message.side_effect = failure(USER)
        self.bot.send_message.reset_mock()
        await support.on_callback(callback(OWNER, f"support:owner_reply:{ticket_id}", self.bot), "en")
        await support.handle_input(message(OWNER, "Exact <reply>"), "en")
        await support.on_callback(callback(OWNER, f"support:confirm:{support._draft_for(OWNER).token}", self.bot), "en")
        reply_id = (await storage._rows("SELECT id FROM support_replies"))[0][0]
        self.assertEqual((await support.reply_for(OWNER, reply_id, owner=True)).delivery_state, "failed")
        self.bot.send_message.side_effect = None
        self.bot.send_message.reset_mock()
        begin = callback(OWNER, f"support:owner_retry_reply:{reply_id}", self.bot)
        await support.on_callback(begin, "en")
        self.assertIn("Exact &lt;reply&gt;", sent_text(begin.message))
        self.bot.send_message.assert_not_awaited()
        token = support._draft_for(OWNER).token
        await support.on_callback(callback(OWNER, f"support:confirm:{token}", self.bot), "en")
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], USER)
        self.assertIn("Exact &lt;reply&gt;", self.bot.send_message.await_args.args[1])
        self.assertEqual((await support.reply_for(OWNER, reply_id, owner=True)).delivery_state, "sent")
        self.assertEqual(len(await storage._rows("SELECT id FROM support_replies")), 1)

    async def test_uncertain_or_interrupted_send_never_retries(self):
        self.bot.send_message.side_effect = TelegramNetworkError(method=SendMessage(chat_id=OWNER, text="test"), message="timeout")
        _, ticket_id = await self.create_through_ui()
        self.assertEqual((await support.ticket_for(OWNER, ticket_id, owner=True)).notify_state, "unknown")
        await support.init()
        self.bot.send_message.side_effect = None
        self.bot.send_message.reset_mock()
        retry = callback(OWNER, f"support:owner_retry_notify:{ticket_id}", self.bot)
        await support.on_callback(retry, "en")
        self.assertTrue(retry.answer.await_args.kwargs["show_alert"])
        self.bot.send_message.assert_not_awaited()
        self.assertIsNone(await support._deliver_notification(self.bot, ticket_id))
        # Interruption after durable claim is deliberately not recovered as pending.
        saved = await support.save_reply(OWNER, ticket_id, "Maybe sent", "interrupted")
        reply_id = saved[3]
        self.bot.send_message.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await support._deliver_reply(self.bot, OWNER, reply_id)
        self.assertEqual((await support.reply_for(OWNER, reply_id, owner=True)).delivery_state, "sending")
        await support.init()
        self.bot.send_message.side_effect = None
        self.bot.send_message.reset_mock()
        retry = callback(OWNER, f"support:owner_retry_reply:{reply_id}", self.bot)
        await support.on_callback(retry, "en")
        self.assertTrue(retry.answer.await_args.kwargs["show_alert"])
        self.assertIsNone(await support._deliver_reply(self.bot, OWNER, reply_id))
        self.bot.send_message.assert_not_awaited()

    async def test_concurrent_delivery_claim_is_single_send(self):
        ticket_id, _ = await support.submit_ticket(USER, "en", "Test", "claim-notification")
        self.assertEqual(sorted(str(v) for v in await asyncio.gather(
            support._deliver_notification(self.bot, ticket_id), support._deliver_notification(self.bot, ticket_id))),
            ["None", "sent"])
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], OWNER)
        self.bot.send_message.reset_mock()
        reply_id = (await support.save_reply(OWNER, ticket_id, "Test reply", "claim-reply"))[3]
        self.assertEqual(sorted(str(v) for v in await asyncio.gather(
            support._deliver_reply(self.bot, OWNER, reply_id), support._deliver_reply(self.bot, OWNER, reply_id))),
            ["None", "sent"])
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], USER)

    async def test_reply_history_paginates_and_cannot_expose_another_user(self):
        ticket_id, _ = await support.submit_ticket(USER, "en", "😀" * support.MAX_TEXT, "history-user")
        other_ticket, _ = await support.submit_ticket(OTHER, "en", "Other ticket", "history-other")
        reply_ids = [(await support.save_reply(OWNER, ticket_id, f"Reply {i}", f"h-{i}"))[3] for i in range(8)]
        reply_ids.append((await support.save_reply(OWNER, ticket_id, "😀" * support.MAX_TEXT, "h-9"))[3])
        other_reply = (await support.save_reply(OWNER, other_ticket, "Private other reply", "h-other"))[3]
        detail = callback(USER, f"support:read:{ticket_id}", self.bot)
        await support.on_callback(detail, "en")
        self.assertIn("complete reply", sent_text(detail.message))
        self.assertLessEqual(len(sent_text(detail.message).encode("utf-16-le")) // 2, 4096)
        page0 = callback(USER, f"support:history:{ticket_id}:0", self.bot)
        await support.on_callback(page0, "en")
        markup = page0.message.answer.await_args.kwargs["reply_markup"]
        callbacks = [b.callback_data for row in markup.inline_keyboard for b in row]
        self.assertIn(f"support:reply_read:{reply_ids[-1]}", callbacks)
        self.assertNotIn(f"support:reply_read:{reply_ids[0]}", callbacks)
        self.assertIn(f"support:history:{ticket_id}:1", callbacks)
        page1 = callback(USER, f"support:history:{ticket_id}:1", self.bot)
        await support.on_callback(page1, "en")
        callbacks = [b.callback_data for row in page1.message.answer.await_args.kwargs["reply_markup"].inline_keyboard for b in row]
        self.assertIn(f"support:reply_read:{reply_ids[0]}", callbacks)
        first = callback(USER, f"support:reply_read:{reply_ids[0]}", self.bot)
        await support.on_callback(first, "en")
        self.assertIn("Reply 0", sent_text(first.message))
        self.assertNotIn("Reply delivery", sent_text(first.message))
        denied = callback(OTHER, f"support:reply_read:{reply_ids[0]}", self.bot)
        await support.on_callback(denied, "en")
        self.assertNotIn("Reply 0", sent_text(denied.message))
        denied_history = callback(USER, f"support:history:{other_ticket}:0", self.bot)
        await support.on_callback(denied_history, "en")
        self.assertEqual(sent_text(denied_history.message), support.COPY["en"]["denied"])
        owner = callback(OWNER, f"support:owner_reply_read:{other_reply}", self.bot)
        await support.on_callback(owner, "en")
        self.assertIn("Private other reply", sent_text(owner.message))
        self.assertIn("not attempted", sent_text(owner.message))
        self.bot.send_message.assert_not_awaited()

    async def test_migrated_deliveries_are_unknown_not_retryable(self):
        old = Path(self.tmp.name) / "old-support.db"
        with patch.object(storage, "DB_PATH", old):
            await storage.init()
            async with storage._db() as db:
                await db.execute("CREATE TABLE support_tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL, lang TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open', closed_at REAL)")
                await db.execute("CREATE TABLE support_replies (id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, ticket_id INTEGER NOT NULL, body TEXT NOT NULL, created REAL NOT NULL)")
                await db.execute("INSERT INTO support_tickets (id,nonce,user_id,lang,body,created) VALUES (1,'old',?,'en','Old ticket',100)", (USER,))
                await db.execute("INSERT INTO support_replies (id,nonce,ticket_id,body,created) VALUES (1,'old-reply',1,'Old reply',100)")
            await support.init()
            await support.init()
            ticket = await support.ticket_for(OWNER, 1, owner=True)
            self.assertEqual((ticket.notify_state, ticket.notify_owner_id, ticket.body), ("unknown", None, "Old ticket"))
            self.assertEqual((await support.reply_for(OWNER, 1, owner=True)).delivery_state, "unknown")
            self.assertIsNone(await support._deliver_notification(self.bot, 1))
            self.assertIsNone(await support._deliver_reply(self.bot, OWNER, 1))
            self.bot.send_message.assert_not_awaited()

    async def test_owner_permission_and_all_languages(self):
        for lang in support.COPY:
            self.assertEqual(set(support.COPY[lang]), set(support.COPY["en"]))
            forged = callback(USER, "support:owner", self.bot)
            await support.on_callback(forged, lang)
            self.assertTrue(forged.answer.await_args.kwargs["show_alert"])
            forged.message.answer.assert_not_awaited()
            owner = callback(OWNER, "support:owner", self.bot)
            await support.on_callback(owner, lang)
            self.assertIn(support.COPY[lang]["empty"], sent_text(owner.message))
        with patch.object(billing, "ADMIN_ID", 0):
            dead = callback(USER, "support:new", self.bot)
            await support.on_callback(dead, "en")
            self.assertIsNone(support._draft_for(USER))
            self.bot.send_message.assert_not_awaited()
