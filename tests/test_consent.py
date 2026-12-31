"""Offline agreement/payment-boundary checks. No Telegram requests or live database."""
import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiogram.types import Message

import consent
import storage


def msg(uid=101, mid=50, kind="private"):
    m = Mock(spec=Message)
    m.chat = SimpleNamespace(type=kind, id=uid)
    m.business_connection_id = None
    m.message_id = mid
    m.edit_text = AsyncMock()
    m.answer = AsyncMock(return_value=SimpleNamespace(message_id=mid + 1))
    return m


def fake_call(data, message, uid=101, is_bot=False):
    return SimpleNamespace(data=data, message=message, from_user=SimpleNamespace(id=uid, is_bot=is_bot),
                           answer=AsyncMock())


def page_fixture(kind, lang):
    return tuple(f"<b>{lang} {kind}</b> {i}" for i in range(2 if kind == "terms" else 1))


class ConsentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 30.0
        self.s = consent.Sessions(lambda: self.now, ttl=20, limit=2)
        for obj, key, value in ((storage, "DB_PATH", Path(tmp.name) / "legacy.sqlite"),
                                (consent, "sessions", self.s), (consent.legal, "VERSION", "1.0"),
                                (consent.legal, "pages", page_fixture)):
            self.enterContext(patch.object(obj, key, value))
        await storage.init()
        await storage.save_user(101, "verified", 1)
        await storage.save_user(101, "lang", "uk")
        await storage.save_user(101, "premium_until", 9999999999)
        async with storage._db() as db:
            await db.execute("INSERT INTO payments (charge_id,user_id,stars,created) VALUES ('old-charge',101,5,700)")
        await consent.init()

    async def start(self, kind=None):
        incoming = msg()
        await consent.prompt(incoming, 101, "en", kind or "intro")
        mid = incoming.answer.return_value.message_id
        message = msg(mid=mid)
        return message, "legal:" + self.s.items[101].token + ":"

    async def callback(self, data, message, uid=101, is_bot=False):
        call = fake_call(data, message, uid, is_bot)
        await consent.on_legal(call, "en")
        return call

    async def read_both(self, message, prefix):
        for kind in consent.KINDS:
            for i in range(len(page_fixture(kind, "en"))):
                await self.callback(prefix + f"{kind}:{i}", message)

    async def test_old_users_are_not_migrated_to_acceptance_and_purchases_stay(self):
        await consent.init()  # additive, idempotent on a populated database
        self.assertFalse(await consent.has_accepted(101))
        self.assertEqual(await storage.get_user(101), (True, "uk"))
        m, p = await self.start()
        self.assertFalse(await consent.has_accepted(101))
        call = await self.callback(p + "yes", m)
        call.answer.assert_awaited_once_with(consent.COPY["en"]["review"], show_alert=True)
        self.assertEqual(await storage._rows("SELECT * FROM legal_decisions"), [])
        await self.read_both(m, p)
        await self.callback(p + "yes", m)
        self.assertTrue(await consent.has_accepted(101))
        self.assertIn("menu_new", [b.callback_data for row in m.edit_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row])
        self.assertFalse(await consent.has_accepted(202))
        # Replay of the old, opposite choice cannot reverse the committed decision.
        await self.callback(p + "no", m)
        self.assertTrue(await consent.has_accepted(101))
        m, p = await self.start()
        await self.callback(p + "no", m)
        self.assertFalse(await consent.has_accepted(101))
        self.assertTrue(await storage._rows("SELECT 1 FROM payments WHERE charge_id='old-charge' AND refunded=0"))
        self.assertEqual(await storage._rows("SELECT verified,lang,premium_until FROM users WHERE id=101"),
                         [(1, "uk", 9999999999.0)])
        self.assertNotIn("menu_new", [b.callback_data for row in m.edit_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row])

    async def test_new_document_version_requires_fresh_read_and_choice(self):
        await consent.record_decision(101, True)
        m, p = await self.start()
        await self.read_both(m, p)
        with patch.object(consent.legal, "VERSION", "1.1"):
            self.assertFalse(await consent.has_accepted(101))
            await self.callback(p + "yes", m)
            self.assertFalse(await consent.has_accepted(101))
            m, p = await self.start()
            await self.read_both(m, p)
            await self.callback(p + "yes", m)
            await consent.init()
            self.assertTrue(await consent.has_accepted(101))
        self.assertEqual(await storage._rows("SELECT version,accepted FROM legal_decisions ORDER BY version"),
                         [("1.0", 1), ("1.1", 1)])

    async def test_only_same_private_actor_message_and_live_challenge(self):
        m, p = await self.start()
        await self.read_both(m, p)
        for message, uid, bot, data in (
            (m, 202, False, p + "yes"), (msg(202, m.message_id), 202, False, p + "yes"),
            (msg(101, m.message_id + 1), 101, False, p + "yes"),
            (msg(-12, m.message_id, "group"), 101, False, p + "yes"),
            (m, 101, True, p + "yes"), (None, 101, False, p + "yes"),
            (m, 101, False, "legal:wrong:yes"), (m, 101, False, p + "yes:extra"),
        ):
            with self.subTest(uid=uid, data=data, message=message):
                result = await self.callback(data, message, uid, bot)
                self.assertTrue(result.answer.await_args.kwargs.get("show_alert"))
        self.assertEqual(await storage._rows("SELECT * FROM legal_decisions"), [])
        self.now += self.s.ttl
        await self.callback(p + "yes", m)
        self.assertFalse(await consent.has_accepted(101))

    async def test_public_read_commands_do_not_grant_or_enable_paid_marketing(self):
        self.assertEqual(consent.legal_command("/privacy@AntiScam22_bot"), "privacy")
        self.assertEqual(consent.legal_command("/agreement"), "terms")
        self.assertEqual(consent.legal_command("/legal"), "intro")
        for text in ("/paysupport", "/terms", "/privacy_nope", "", None):
            self.assertIsNone(consent.legal_command(text))
        for kind in ("terms", "privacy"):
            private = msg()
            await self.callback("legal:" + kind, private)
            self.assertEqual(private.answer.await_args.args, (page_fixture(kind, "en")[0],))
        self.assertEqual(await storage._rows("SELECT * FROM legal_decisions"), [])
        self.assertEqual(await storage._rows("SELECT * FROM user_identities"), [])
        self.assertEqual(await consent.prompt(msg(-100, kind="group"), 101, "en"), None)
        self.assertEqual(await consent.prompt(msg(uid=102), 101, "en"), None)

    async def test_failed_edit_and_switching_language_cannot_complete_unseen_pages(self):
        m, p = await self.start("privacy")
        m.edit_text.side_effect = RuntimeError("offline failed edit")
        with self.assertRaises(RuntimeError):
            await self.callback(p + "terms:0", m)
        self.assertEqual(self.s.items[101].seen, {("privacy", 0)})
        m.edit_text.side_effect = None
        await self.read_both(m, p)
        await self.callback(p + "lang:es", m)
        self.assertEqual(self.s.items[101].lang, "es")
        self.assertEqual(self.s.items[101].seen, set())
        await self.callback(p + "yes", m)
        self.assertFalse(await consent.has_accepted(101))
        await self.read_both(m, p)
        await self.callback(p + "yes", m)
        self.assertTrue(await consent.has_accepted(101))

    async def test_new_form_invalidates_old_form_and_double_click_is_consumed_once(self):
        m1, p1 = await self.start()
        await self.read_both(m1, p1)
        m2, p2 = await self.start()
        await self.callback(p1 + "yes", m1)
        self.assertFalse(await consent.has_accepted(101))
        await self.read_both(m2, p2)
        with patch.object(consent, "record_decision", wraps=consent.record_decision) as record:
            await asyncio.gather(self.callback(p2 + "yes", m2), self.callback(p2 + "yes", m2))
            record.assert_awaited_once_with(101, True)

    async def test_callback_and_message_sizes_in_all_languages(self):
        for lang in consent.LANGUAGES:
            for kind in ("intro", "langs", *consent.KINDS):
                s = self.s.new(lang, False)
                text, markup = consent._view(s, kind)
                self.assertTrue(0 < len(text.encode("utf-16-le")) // 2 <= 4096)
                for row in markup.inline_keyboard:
                    for button in row:
                        self.assertTrue(0 < len(button.callback_data.encode()) <= 64)
                        self.assertTrue(consent.is_legal_action(button.callback_data))

    async def test_burst_prompts_coalesce_without_limiting_manual_reopen(self):
        incoming = msg()
        await asyncio.gather(*(consent.prompt(incoming, 101, "en") for _ in range(12)))
        self.assertEqual(incoming.answer.await_count, 1)
        await consent.prompt(incoming, 101, "en", "intro")
        self.assertEqual(incoming.answer.await_count, 2)
        self.now += 5.0
        await consent.prompt(incoming, 101, "en")
        self.assertEqual(incoming.answer.await_count, 3)
        self.now += 5.0
        incoming.answer.side_effect = RuntimeError("offline send failed")
        with self.assertRaises(RuntimeError):
            await consent.prompt(incoming, 101, "en")
        incoming.answer.side_effect = None
        await consent.prompt(incoming, 101, "en")
        self.assertEqual(incoming.answer.await_count, 5)

    async def test_session_memory_bound_and_invalid_decisions(self):
        for uid in (1, 2, 3):
            s = self.s.new("ru", False)
            self.assertTrue(self.s.bind(uid, s, 100 + uid))
        self.assertEqual(len(self.s.items), 2)
        self.assertNotIn(1, self.s.items)
        for uid, value in ((True, True), (0, True), (1, 1)):
            with self.assertRaises(ValueError):
                await consent.record_decision(uid, value)
