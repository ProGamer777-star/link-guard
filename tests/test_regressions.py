"""Offline regressions for AntiScam. Run with python -m unittest discover -s tests -v."""

import asyncio
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from string import Formatter
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Chat, Message, User

import admin
import admin_roles
import billing
import consent
import main
import storage
from texts import TEXTS


ADMIN_ID = 12345678
USER_ID = 87654321
DAY = 86400
CREDIT_URLS = {"https://t.me/wodazu", "https://t.me/vkshu"}


def timestamp(year, month, day, hour=0):
    return datetime(year, month, day, hour, tzinfo=timezone.utc).timestamp()


def mock_message(user_id=USER_ID, text=None, **extra):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=user_id, type=ChatType.PRIVATE),
        text=text,
        answer=AsyncMock(),
        **extra,
    )


def buttons(markup):
    return [button for row in markup.inline_keyboard for button in row]


class TemporaryDatabaseTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="linkguard-test-")
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "test.db"
        self.addCleanup(patch.stopall)
        patch.object(storage, "DB_PATH", self.db_path).start()
        patch.object(billing, "ADMIN_ID", ADMIN_ID).start()
        admin.state.clear()
        self.addCleanup(admin.state.clear)
        await storage.init()
        await admin_roles.init()


class IdentityTests(TemporaryDatabaseTest):
    async def test_case_insensitive_identity_and_user_fields(self):
        await storage.save_user(USER_ID, "verified", 1)
        await storage.save_user(USER_ID, "lang", "en")
        await storage.record_user_identity(USER_ID, "Known_User")
        self.assertEqual(await storage.user_id_by_username("@known_user"), USER_ID)
        self.assertEqual(await storage.user_id_by_username("KNOWN_USER"), USER_ID)
        self.assertEqual(await storage.get_user(USER_ID), (True, "en"))

        await storage.record_user_identity(USER_ID, "Changed_User")
        self.assertIsNone(await storage.user_id_by_username("known_user"))
        self.assertEqual(await storage.user_id_by_username("@changed_user"), USER_ID)

        await storage.record_user_identity(USER_ID, None)
        self.assertIsNone(await storage.user_id_by_username("changed_user"))
        self.assertEqual(await storage.get_user(USER_ID), (True, "en"))

    async def test_reassigned_username_resolves_only_latest_owner(self):
        await storage.record_user_identity(USER_ID, "Shared_Name")
        await storage.record_user_identity(USER_ID + 1, "shared_name")
        self.assertEqual(await storage.user_id_by_username("@SHARED_NAME"), USER_ID + 1)
        await storage.record_user_identity(USER_ID, "Other_Name")
        self.assertEqual(await storage.user_id_by_username("@shared_name"), USER_ID + 1)
        self.assertEqual(await storage.user_id_by_username("other_name"), USER_ID)

    async def test_middleware_tracks_private_user_without_real_api_calls(self):
        await consent.init()
        await consent.record_decision(USER_ID, True)
        await storage.save_user(USER_ID, "verified", 1)
        event = Message(
            message_id=1,
            date=datetime.now(timezone.utc),
            chat=Chat(id=USER_ID, type=ChatType.PRIVATE),
            from_user=User(id=USER_ID, is_bot=False, first_name="Test", username="Fresh_Name"),
            text="test",
        )
        handler = AsyncMock(return_value="handled")
        result = await main.require_captcha(handler, event, {})
        self.assertEqual(result, "handled")
        handler.assert_awaited_once()
        self.assertEqual(await storage.user_id_by_username("FRESH_NAME"), USER_ID)

    async def test_init_migrates_existing_users_without_losing_progress(self):
        old_db_path = Path(self.temp.name) / "old.db"
        with sqlite3.connect(old_db_path) as db:
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0, lang TEXT, premium_until REAL)")
            db.execute("INSERT INTO users VALUES (?, ?, ?, ?)", (USER_ID, 1, "uk", 1234567.0))
        with patch.object(storage, "DB_PATH", old_db_path):
            await storage.init()
            await storage.record_user_identity(USER_ID, "Migrated_User")
            await storage.init()  # migration can be retried after every restart
            self.assertEqual(await storage.get_user(USER_ID), (True, "uk"))
            self.assertEqual(await storage.premium_until(USER_ID), 1234567.0)
            self.assertEqual(await storage.user_id_by_username("migrated_user"), USER_ID)


class DurationTests(TemporaryDatabaseTest):
    def test_calendar_boundaries_and_exact_hours_days(self):
        base = timestamp(2024, 1, 31, 10)
        self.assertEqual(storage.premium_expiry(base, 1, "hours"), base + 3600)
        self.assertEqual(storage.premium_expiry(base, 4, "days"), base + 4 * DAY)
        self.assertEqual(storage.premium_expiry(base, 1, "months"), timestamp(2024, 2, 29, 10))
        self.assertEqual(storage.premium_expiry(base, 13, "months"), timestamp(2025, 2, 28, 10))
        self.assertEqual(storage.premium_expiry(timestamp(2024, 2, 29), 1, "years"), timestamp(2025, 2, 28))

    def test_parse_grants_and_reject_invalid_values(self):
        self.assertEqual(admin.parse_grant("@Known_User 2 месяца"), ("@Known_User", 2, "months"))
        self.assertEqual(admin.parse_grant("123456789 30"), ("123456789", 30, "days"))
        for invalid in ("", "@Known_User", "@Known_User 0 дней", "@Known_User -1 день", "@Known_User 2 seconds", "0 1", "4503599627370496 1"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                admin.parse_grant(invalid)

    async def test_admin_grant_extends_active_and_starts_expired_from_now(self):
        now = timestamp(2025, 1, 31, 10)
        with patch.object(storage.time, "time", return_value=now):
            await storage.save_user(USER_ID, "premium_until", now - DAY)
            self.assertEqual(await storage.grant_premium(USER_ID, 2, "hours"), now + 7200)
            self.assertEqual(await storage.grant_premium(USER_ID, 3, "days"), now + 7200 + 3 * DAY)
            self.assertEqual(await storage.premium_until(USER_ID), now + 7200 + 3 * DAY)

    async def test_admin_grant_concurrent_extensions_do_not_overwrite(self):
        now = timestamp(2025, 1, 31, 10)
        with patch.object(storage.time, "time", return_value=now):
            await asyncio.gather(
                storage.grant_premium(USER_ID, 2, "hours"),
                storage.grant_premium(USER_ID, 3, "hours"),
            )
            self.assertEqual(await storage.premium_until(USER_ID), now + 5 * 3600)


class AdminGuardTests(TemporaryDatabaseTest):
    async def test_non_admin_input_cannot_consume_owner_grant_state(self):
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        msg = mock_message(USER_ID, "123456789 30")
        self.assertFalse(await admin.handle_input(msg))
        self.assertEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")
        msg.answer.assert_not_awaited()
        self.assertEqual(await storage.premium_until(123456789), 0)

    async def test_admin_callback_router_only_accepts_owner_in_private_chat(self):
        for user_id, chat_type, expected in (
            (USER_ID, ChatType.PRIVATE, False),
            (ADMIN_ID, ChatType.PRIVATE, True),
            (ADMIN_ID, ChatType.SUPERGROUP, False),
        ):
            with self.subTest(user_id=user_id, chat_type=chat_type):
                chat_id = user_id if chat_type == ChatType.PRIVATE else -10012345
                user = User(id=user_id, is_bot=False, first_name="Test")
                message = Message(
                    message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=chat_id, type=chat_type),
                )
                call = CallbackQuery(id="test-callback", from_user=user, chat_instance="test-chat", data="admin:grant", message=message)
                allowed, _ = await admin.router.callback_query.check_root_filters(event=call)
                self.assertEqual(allowed, expected)

    async def test_regular_start_does_not_clear_admin_pending_input(self):
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        msg = mock_message(USER_ID, "/start")
        with patch.object(main, "send_sticker", AsyncMock()), patch.object(main, "send_screen", AsyncMock()):
            await main.cmd_start(msg, "en")
        self.assertEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")


class LocalizedScreensTests(unittest.TestCase):
    def test_language_keys_and_top_level_placeholders_match(self):
        expected = set(TEXTS["en"])
        for lang, words in TEXTS.items():
            self.assertEqual(set(words), expected, lang)
            for k, english in TEXTS["en"].items():
                if isinstance(english, str):
                    def names(template):
                        return sorted(field for _, field, _, _ in Formatter().parse(template) if field is not None)
                    self.assertEqual(names(words[k]), names(english), f"{lang}:{k}")

    def test_credits_are_available_and_linked_in_all_languages(self):
        for lang in TEXTS:
            with self.subTest(lang=lang):
                _, caption, markup = main.screen("menu", lang)
                for url in CREDIT_URLS:
                    self.assertIn(f'href="{url}"', caption)
                self.assertIn("screen:helpdesk", [b.callback_data for b in buttons(markup)])
                _, _, helpdesk = main.screen("helpdesk", lang)
                self.assertIn("screen:credits", [b.callback_data for b in buttons(helpdesk)])
                _, caption, markup = main.screen("credits", lang)
                for url in CREDIT_URLS:
                    self.assertIn(url, caption)
                self.assertEqual(CREDIT_URLS, {b.url for b in buttons(markup) if b.url})
                self.assertIn("screen:menu", [b.callback_data for b in buttons(markup)])
                self.assertLessEqual(len(caption), 1024)

    def test_admin_panel_button_only_in_admin_menu(self):
        for lang in TEXTS:
            _, _, regular = main.screen("menu", lang, admin_button=False)
            _, _, owner = main.screen("menu", lang, admin_button=True)
            self.assertNotIn("admin", [b.callback_data for b in buttons(regular)])
            self.assertIn("admin", [b.callback_data for b in buttons(owner)])


class AdminGrantFlowTests(TemporaryDatabaseTest):
    async def test_known_username_grants_to_verified_current_numeric_id(self):
        await storage.record_user_identity(USER_ID, "Known_User")
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        bot = SimpleNamespace(get_chat=AsyncMock(return_value=SimpleNamespace(id=USER_ID, username="Known_User", type=ChatType.PRIVATE)))
        message = mock_message(ADMIN_ID, "@KNOWN_USER 2 часа", bot=bot)
        now = timestamp(2025, 1, 31, 10)
        with patch.object(storage.time, "time", return_value=now):
            self.assertTrue(await admin.handle_input(message))
        bot.get_chat.assert_awaited_once_with(USER_ID)
        self.assertEqual(await storage.premium_until(USER_ID), now + 7200)
        message.answer.assert_awaited_once()
        self.assertNotEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")

    async def test_stale_username_is_not_granted_and_allows_retry(self):
        await storage.record_user_identity(USER_ID, "Known_User")
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        bot = SimpleNamespace(get_chat=AsyncMock(return_value=SimpleNamespace(id=USER_ID, username="Renamed_User", type=ChatType.PRIVATE)))
        message = mock_message(ADMIN_ID, "@Known_User 3 дня", bot=bot)
        self.assertTrue(await admin.handle_input(message))
        self.assertEqual(await storage.premium_until(USER_ID), 0)
        self.assertEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")
        message.answer.assert_awaited_once()

    async def test_unknown_username_does_not_call_telegram_and_allows_retry(self):
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        bot = SimpleNamespace(get_chat=AsyncMock())
        msg = mock_message(ADMIN_ID, "@Missing_User 2 часа", bot=bot)
        self.assertTrue(await admin.handle_input(msg))
        bot.get_chat.assert_not_awaited()
        self.assertEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")
        self.assertEqual(await storage.premium_until(USER_ID), 0)

    async def test_bad_duration_does_not_mutate_entitlement(self):
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        msg = mock_message(ADMIN_ID, f"{USER_ID} 999999999 лет")
        self.assertTrue(await admin.handle_input(msg))
        self.assertEqual(await storage.premium_until(USER_ID), 0)
        self.assertEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")

    async def test_native_user_picker_can_grant_unknown_verified_username_once(self):
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        bot = SimpleNamespace(get_chat=AsyncMock())
        msg = mock_message(ADMIN_ID, "@Never_Started 2 часа", bot=bot)
        self.assertTrue(await admin.handle_input(msg))
        pending = admin.state[ADMIN_ID]["grant_share"]
        chosen = SimpleNamespace(user_id=USER_ID, username="never_started")
        share_msg = mock_message(ADMIN_ID, bot=bot, users_shared=SimpleNamespace(request_id=pending["request_id"], users=[chosen]))
        # Request and consumption are real-time; only expiry arithmetic is asserted with a tight time interval.
        start = time.time()
        self.assertTrue(await admin.handle_input(share_msg))
        expiry = await storage.premium_until(USER_ID)
        self.assertLessEqual(start + 7200, expiry)
        self.assertLessEqual(expiry, time.time() + 7200)
        self.assertNotEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")
        # A stale service message should be swallowed, not become a second grant.
        self.assertTrue(await admin.handle_input(share_msg))
        self.assertEqual(await storage.premium_until(USER_ID), expiry)

    async def test_native_user_picker_rejects_mismatched_target(self):
        admin.state[ADMIN_ID] = {"step": "grant", "generation": f"owner:{ADMIN_ID}"}
        bot = SimpleNamespace(get_chat=AsyncMock())
        msg = mock_message(ADMIN_ID, "@Never_Started 2 часа", bot=bot)
        self.assertTrue(await admin.handle_input(msg))
        pending = admin.state[ADMIN_ID]["grant_share"]
        chosen = SimpleNamespace(user_id=USER_ID, username="other_username")
        share_msg = mock_message(ADMIN_ID, bot=bot, users_shared=SimpleNamespace(request_id=pending["request_id"], users=[chosen]))
        self.assertTrue(await admin.handle_input(share_msg))
        self.assertEqual(await storage.premium_until(USER_ID), 0)
        self.assertEqual(admin.state.get(ADMIN_ID, {}).get("step"), "grant")
