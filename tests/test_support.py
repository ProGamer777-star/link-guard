"""Offline support workflow tests. All Telegram methods are AsyncMocks."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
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
