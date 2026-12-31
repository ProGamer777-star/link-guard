"""AntiScam cross-module regressions; no production DB, Telegram or external web calls."""

import asyncio
import hashlib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Chat, Message, User
from PIL import Image

import admin
import admin_roles
import billing
import checker
import main
import payment_store
import storage
from texts import TEXTS

OWNER = 11111111
DELEGATE = 22222222
ALICE = 33333333
BOB = 44444444
BASE_TIME = datetime(2026, 1, 31, 10, tzinfo=timezone.utc).timestamp()
DAY = 86400


def callbacks(markup):
    return {button.callback_data for row in markup.inline_keyboard for button in row
            if button.callback_data is not None}


class TemporaryDatabase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(prefix="antiscam-integration-")
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "test.db"
        for change in (patch.object(storage, "DB_PATH", self.db),
                       patch.object(billing, "ADMIN_ID", OWNER),
                       patch.object(billing, "PRICE", 100),
                       patch.object(billing, "FREE_DAILY", 30)):
            change.start()
            self.addCleanup(change.stop)
        await self.migrate()

    async def migrate(self):
        await storage.init()
        await payment_store.init()
        await admin_roles.init()


class RoleAndMigrationIntegration(TemporaryDatabase):
    async def test_old_db_migration_preserves_existing_data_and_owner_policy(self):
        historical = self.db.with_name("historical.db")
        expiry = BASE_TIME + 40 * DAY
        with sqlite3.connect(historical) as db:
            db.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0,
                                    lang TEXT, alert_mode TEXT, premium_until REAL, ref_count INTEGER);
                CREATE TABLE checks (id INTEGER PRIMARY KEY, user_id INTEGER, target TEXT,
                                     verdict TEXT, created REAL);
                CREATE TABLE payments (charge_id TEXT PRIMARY KEY, user_id INTEGER, stars INTEGER,
                                       created REAL, refunded INTEGER NOT NULL DEFAULT 0);
            """)
            db.execute("INSERT INTO users VALUES (?,1,'uk','me',?,3)", (ALICE, expiry))
            db.execute("INSERT INTO checks VALUES (1,?,'example.test','warning',?)", (ALICE, BASE_TIME))
            db.execute("INSERT INTO payments VALUES ('legacy-test',?,100,?,0)", (ALICE, BASE_TIME))
        with patch.object(storage, "DB_PATH", historical):
            await self.migrate()
            await self.migrate()
            self.assertEqual(await storage.get_user(ALICE), (True, "uk"))
            self.assertEqual(await storage.get_alert_mode(ALICE), "me")
            self.assertEqual(await storage.premium_until(ALICE), expiry)
            progress = await storage.referral_progress(ALICE)
            self.assertEqual((progress.historical, progress.confirmed, progress.earned_months), (3, 0, 0))
            self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})
            self.assertEqual((await storage.recent_payments())[0][1:3], (ALICE, 100))
            self.assertEqual(await payment_store.legacy_cancel_candidates(ALICE), ["legacy-test"])
            self.assertEqual(await admin_roles.role(OWNER), "owner")
            self.assertIsNone(await admin_roles.role(ALICE))
            self.assertEqual(await admin_roles.list_roles(OWNER), [])
            self.assertTrue(await admin_roles.grant_role(OWNER, DELEGATE, "Helper"))
            await self.migrate()
            self.assertEqual(await admin_roles.role(DELEGATE), "admin")
            self.assertEqual((await admin_roles.list_roles(OWNER))[0][:2], (DELEGATE, "helper"))

    async def test_role_changes_immediately_gate_menu_and_stale_grants(self):
        self.assertIn("admin", callbacks((await main.screen_for(OWNER, "menu", "en"))[2]))
        self.assertNotIn("admin", callbacks((await main.screen_for(DELEGATE, "menu", "en"))[2]))
        with self.assertRaises(PermissionError):
            await admin_roles.grant_role(DELEGATE, BOB)
        with self.assertRaises(ValueError):
            await admin_roles.revoke_role(OWNER, OWNER)
        self.assertTrue(await admin_roles.grant_role(OWNER, DELEGATE))
        self.assertIn("admin", callbacks((await main.screen_for(DELEGATE, "menu", "en"))[2]))
        self.assertNotIn("admin", callbacks((await main.screen_for(ALICE, "menu", "en"))[2]))
        _, generation = await admin_roles.access(DELEGATE)
        for mutation in (admin_roles.grant_role(DELEGATE, BOB), admin_roles.revoke_role(DELEGATE, OWNER),
                         admin_roles.list_roles(DELEGATE)):
            with self.assertRaises(PermissionError):
                await mutation
        with patch.object(storage.time, "time", return_value=BASE_TIME):
            expected = BASE_TIME + 2 * DAY
            self.assertEqual(await admin_roles.grant_premium(DELEGATE, ALICE, 2, "days", generation=generation), expected)
            self.assertEqual(await storage.premium_until(ALICE), expected)
            self.assertEqual(await storage.premium_until(BOB), 0)
            self.assertTrue(await admin_roles.revoke_role(OWNER, DELEGATE))
            self.assertNotIn("admin", callbacks((await main.screen_for(DELEGATE, "menu", "en"))[2]))
            with self.assertRaises(PermissionError):
                await admin_roles.grant_premium(DELEGATE, ALICE, 1, "days", generation=generation)
            self.assertTrue(await admin_roles.grant_role(OWNER, DELEGATE))
            with self.assertRaises(PermissionError):  # old flow cannot revive on re-grant
                await admin_roles.grant_premium(DELEGATE, ALICE, 1, "days", generation=generation)
            self.assertEqual(await storage.premium_until(ALICE), expected)
        with patch.object(billing, "ADMIN_ID", BOB):
            self.assertEqual(await admin_roles.role(BOB), "owner")
            self.assertIsNone(await admin_roles.role(DELEGATE))
            self.assertIsNone(await admin_roles.role(OWNER))
            self.assertEqual(await admin_roles.list_roles(BOB), [])

    async def test_parallel_admin_workflows_and_callback_permissions_are_isolated(self):
        def message(user, text=None):
            return SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=user),
                                   from_user=SimpleNamespace(id=user), text=text, answer=AsyncMock())

        def callback(user, data):
            return SimpleNamespace(message=message(user), from_user=SimpleNamespace(id=user),
                                   data=data, answer=AsyncMock())

        def real_callback(user, data, chat_type=ChatType.PRIVATE):
            chat_id = user if chat_type == ChatType.PRIVATE else -10012345
            return CallbackQuery(id="test", from_user=User(id=user, is_bot=False, first_name="Tester"),
                                 chat_instance="test", data=data,
                                 message=Message(message_id=1, date=datetime.now(timezone.utc),
                                                 chat=Chat(id=chat_id, type=chat_type)))

        admin.state.clear()
        self.addCleanup(admin.state.clear)
        await admin_roles.grant_role(OWNER, DELEGATE)
        for actor, data, allowed in ((OWNER, "admin:roles", True), (DELEGATE, "admin:grant", True),
                                      (DELEGATE, "admin:stats", True), (DELEGATE, "admin:payments", False),
                                      (DELEGATE, "admin:refund:1", False), (DELEGATE, "admin:roles", False),
                                      (DELEGATE, "admin:broadcast", False), (ALICE, "admin:grant", False)):
            with self.subTest(actor=actor, data=data):
                actual, _ = await admin.router.callback_query.check_root_filters(event=real_callback(actor, data))
                self.assertEqual(actual, allowed)
        allowed, _ = await admin.router.callback_query.check_root_filters(
            event=real_callback(OWNER, "admin:roles", ChatType.SUPERGROUP))
        self.assertFalse(allowed)
        await admin.ask_input(callback(OWNER, "admin:grant"))
        await admin.ask_input(callback(DELEGATE, "admin:grant"))
        owner_flow = admin.state[OWNER]
        delegate_flow = admin.state[DELEGATE]
        self.assertIsNot(owner_flow, delegate_flow)
        self.assertFalse(await admin.handle_input(message(ALICE, f"{BOB} 2")))
        self.assertIs(admin.state[OWNER], owner_flow)
        self.assertIs(admin.state[DELEGATE], delegate_flow)
        with patch.object(storage.time, "time", return_value=BASE_TIME):
            self.assertTrue(await admin.handle_input(message(DELEGATE, f"{ALICE} 2")))
            self.assertEqual(await storage.premium_until(ALICE), BASE_TIME + 2 * DAY)
            self.assertIs(admin.state[OWNER], owner_flow)
            self.assertNotIn(DELEGATE, admin.state)
            await admin.ask_input(callback(DELEGATE, "admin:grant"))
            await admin_roles.revoke_role(OWNER, DELEGATE)
            await admin.handle_input(message(DELEGATE, f"{BOB} 3"))
            self.assertEqual(await storage.premium_until(BOB), 0)
            self.assertIs(admin.state[OWNER], owner_flow)
            self.assertTrue(await admin.handle_input(message(OWNER, f"{BOB} 1")))
            self.assertEqual(await storage.premium_until(BOB), BASE_TIME + DAY)


class QuotaAndReferralsIntegration(TemporaryDatabase):
    async def test_parallel_quota_and_utc_rollover_are_per_user(self):
        with patch.object(storage.time, "time", return_value=BASE_TIME):
            results = await asyncio.gather(*(billing.take_check(ALICE) for _ in range(35)))
            self.assertEqual(sum(results), 30)
            self.assertEqual(await storage.used_today(ALICE), 30)
            status = await billing.account_status(ALICE)
            self.assertEqual(status.used_today, 30)
            self.assertEqual(status.daily_limit, 30)
            self.assertEqual(status.remaining, 0)
            self.assertTrue(await billing.take_check(BOB))
            self.assertEqual((await billing.account_status(BOB)).used_today, 1)
            await admin_roles.grant_premium(OWNER, ALICE, 1, "months")
            self.assertTrue(await billing.take_check(ALICE))
            self.assertIsNone((await billing.account_status(ALICE)).remaining)
        with patch.object(storage.time, "time", return_value=BASE_TIME + DAY):
            self.assertEqual((await billing.account_status(BOB)).used_today, 0)
            self.assertTrue(await billing.take_check(BOB))

    async def test_unique_confirmed_referrals_award_one_calendar_month_once_after_restart(self):
        await storage.save_user(ALICE, "verified", 1)
        await storage.save_user(BOB, "verified", 1)
        invited = [ALICE + n for n in range(1, 6)]
        with patch.object(storage.time, "time", return_value=BASE_TIME):
            self.assertFalse(await storage.capture_referral(ALICE, ALICE))
            self.assertFalse(await storage.capture_referral(BOB, ALICE))
            for i, invitee in enumerate(invited):
                self.assertTrue(await storage.capture_referral(invitee, ALICE))
                self.assertFalse(await storage.capture_referral(invitee, BOB))
                await self.migrate()  # captured pending attribution must survive restart
                confirmation = await storage.confirm_user_with_referral(invitee)
                self.assertIsNotNone(confirmation)
                self.assertEqual(confirmation.inviter_id, ALICE)
                self.assertTrue((await storage.get_user(invitee))[0])
                progress = await storage.referral_progress(ALICE)
                self.assertEqual(progress.confirmed, i + 1)
                if i < 4:
                    self.assertEqual(await storage.premium_until(ALICE), 0)
            expected = storage.premium_expiry(BASE_TIME, 1, "months")
            self.assertEqual(await storage.premium_until(ALICE), expected)
            self.assertEqual((await storage.referral_progress(ALICE)).earned_months, 1)
            self.assertEqual((await storage.referral_progress(BOB)).confirmed, 0)
            await self.migrate()
            await asyncio.gather(*(storage.confirm_user_with_referral(invitee) for invitee in invited))
            self.assertEqual(await storage.premium_until(ALICE), expected)
            self.assertEqual((await storage.referral_progress(ALICE)).confirmed, 5)


class PrivacyIntegration(TemporaryDatabase):
    async def test_history_confirmation_is_user_message_bound_and_single_use(self):
        import safety_center

        def callback(user, msg_id, data, **extra):
            msg = SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=user), message_id=msg_id,
                                  answer=AsyncMock(return_value=SimpleNamespace(message_id=321)),
                                  edit_text=AsyncMock())
            return SimpleNamespace(message=msg, from_user=SimpleNamespace(id=user, is_bot=False),
                                   data=data, answer=AsyncMock(), **extra)

        self.assertTrue(await billing.take_check(ALICE))
        await storage.save_user(ALICE, "lang", "en")
        await storage.save_user(ALICE, "alert_mode", "me")
        await storage.grant_premium(ALICE, 3, "days")
        expiry = await storage.premium_until(ALICE)
        await storage.add_payment("history-test-payment", ALICE, 100)
        await storage.add_check(ALICE, "alice.example", "warning")
        await storage.add_check(BOB, "bob.example", "danger")
        with patch.object(safety_center, "sessions", safety_center.Sessions()):
            request = callback(ALICE, 100, "history_clear")
            await main.on_history(request, "en")
            markup = request.message.answer.await_args.kwargs["reply_markup"]
            confirm = next(data for data in callbacks(markup) if data.startswith("safety:erase:yes:"))
            self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})
            await main.on_safety(callback(BOB, 321, confirm), "en")
            await main.on_safety(callback(ALICE, 322, confirm), "en")
            self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})
            self.assertEqual((await storage.history(BOB))[0], {"danger": 1})
            await main.on_safety(callback(ALICE, 321, confirm), "en")
            self.assertEqual((await storage.history(ALICE))[0], {})
            self.assertEqual((await storage.history(BOB))[0], {"danger": 1})
            await storage.add_check(ALICE, "new.example", "warning")
            await main.on_safety(callback(ALICE, 321, confirm), "en")
            self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})
        self.assertEqual(await storage.premium_until(ALICE), expiry)
        self.assertEqual(await storage.get_alert_mode(ALICE), "me")
        self.assertEqual((await storage.get_user(ALICE))[1], "en")
        self.assertEqual(await storage.used_today(ALICE), 1)
        self.assertEqual((await storage.recent_payments())[0][1:3], (ALICE, 100))

    async def test_explicit_scam_text_mode_is_local_without_echo_or_history(self):
        import safety_center
        secret = "Synthetic confidential regression message 124585321 with a payment request"
        user = SimpleNamespace(id=ALICE, is_bot=False)
        chat = SimpleNamespace(type=ChatType.PRIVATE, id=ALICE)
        request = SimpleNamespace(message=SimpleNamespace(chat=chat), from_user=user,
                                  data="screen:scam", answer=AsyncMock())
        message = SimpleNamespace(chat=chat, from_user=user, text=secret,
                                  answer=AsyncMock(), photo=None, document=None, video=None,
                                  audio=None, voice=None, animation=None, caption=None)
        bot = SimpleNamespace(send_chat_action=AsyncMock())
        with patch.object(safety_center, "sessions", safety_center.Sessions()), \
             patch.object(main, "show", AsyncMock()), \
             patch.object(main, "too_fast", return_value=False), \
             patch.object(main, "reports", side_effect=AssertionError("external analysis disabled")) as reports, \
             patch.object(admin, "state", {}):
            await main.on_screen(request, "en")
            self.assertTrue(safety_center.sessions.text_pending(ALICE))
            self.assertFalse(safety_center.sessions.text_pending(BOB))
            await main.on_message(message, bot, "en")
            self.assertFalse(safety_center.sessions.text_pending(ALICE))
        reports.assert_not_called()
        bot.send_chat_action.assert_not_awaited()
        message.answer.assert_awaited_once()
        self.assertNotIn(secret, message.answer.await_args.args[0])
        self.assertNotIn("124585321", message.answer.await_args.args[0])
        self.assertEqual((await storage.history(ALICE))[0], {})
        self.assertEqual(await storage.used_today(ALICE), 1)


class CampaignAndBrandingIntegration(TemporaryDatabase):
    async def test_news_defaults_off_verified_opt_in_and_owner_only_preview(self):
        import campaigns
        import consent
        await consent.init()
        await consent.record_decision(ALICE, True)
        await campaigns.init()
        await storage.save_user(ALICE, "verified", 1)
        await storage.save_user(ALICE, "lang", "uk")
        self.assertEqual(await campaigns.recipients(), [])
        self.assertFalse(await campaigns.has_news(ALICE))
        await campaigns.set_news(ALICE, True)
        await campaigns.set_news(BOB, True)  # unverified opt-in must not be a recipient
        self.assertEqual(await campaigns.recipients(), [(ALICE, "uk")])
        await campaigns.init()  # persisted consent
        self.assertEqual(await campaigns.recipients(), [(ALICE, "uk")])
        await campaigns.set_news(ALICE, False)
        self.assertEqual(await campaigns.recipients(), [])

        await campaigns.set_news(ALICE, True)

        def callback(user, data):
            msg = SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=user), message_id=77,
                                  answer_photo=AsyncMock(return_value=SimpleNamespace(message_id=77)), answer=AsyncMock())
            return SimpleNamespace(message=msg, from_user=SimpleNamespace(id=user), data=data, answer=AsyncMock())

        campaigns.PENDING.clear()
        self.addCleanup(campaigns.PENDING.clear)
        await admin_roles.grant_role(OWNER, DELEGATE)
        outsider = callback(DELEGATE, "campaigns:preview:daily")
        await campaigns.preview(outsider)
        outsider.message.answer_photo.assert_not_awaited()
        self.assertNotIn(DELEGATE, campaigns.PENDING)
        owner = callback(OWNER, "campaigns:preview:daily")
        await campaigns.preview(owner)
        owner.message.answer_photo.assert_awaited_once()
        bot = SimpleNamespace(send_photo=AsyncMock(), send_message=AsyncMock())
        token = campaigns.PENDING[OWNER][1]
        await campaigns.confirm(callback(DELEGATE, f"campaigns:confirm:{token}"), bot)
        self.assertIn(OWNER, campaigns.PENDING)
        await campaigns.confirm(callback(OWNER, "campaigns:confirm:invalid-token"), bot)
        bot.send_photo.assert_not_awaited()
        bot.send_message.assert_not_awaited()

    async def test_profile_display_name_and_avatar_update_are_local_mocked_and_idempotent(self):
        import branding
        await branding.init()
        bot = SimpleNamespace(id=12345678, set_my_commands=AsyncMock(), set_my_name=AsyncMock(),
                              set_my_description=AsyncMock(), set_my_short_description=AsyncMock(),
                              set_my_profile_photo=AsyncMock(return_value=True),
                              get_user_profile_photos=AsyncMock(return_value=SimpleNamespace(total_count=1)))
        await main.setup_profile(bot)
        self.assertEqual(bot.set_my_name.await_count, len(TEXTS))
        self.assertEqual({call.kwargs["name"] for call in bot.set_my_name.await_args_list}, {"AntiScam"})
        self.assertEqual({call.kwargs.get("language_code") for call in bot.set_my_name.await_args_list}, {None, "ru", "uk", "es"})
        bot.set_my_profile_photo.assert_awaited_once()
        await branding.init()
        await main.setup_profile(bot)
        bot.set_my_profile_photo.assert_awaited_once()  # repeated startup doesn't duplicate the new avatar


class SupportIntegration(TemporaryDatabase):
    async def test_support_draft_consent_and_owner_reply_recipient_isolation(self):
        import support_tickets as support
        await support.init()
        await admin_roles.grant_role(OWNER, DELEGATE)
        bot = SimpleNamespace(send_message=AsyncMock())
        support._drafts.clear()
        self.addCleanup(support._drafts.clear)

        def message(user, text=None):
            return SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=user),
                                   from_user=SimpleNamespace(id=user), text=text, answer=AsyncMock())

        def callback(user, data):
            return SimpleNamespace(message=message(user), from_user=SimpleNamespace(id=user),
                                   data=data, answer=AsyncMock(), bot=bot)

        async def submit_preview(user, text):
            draft = message(user, text)
            self.assertTrue(await support.handle_input(draft, "en"))
            markup = draft.answer.await_args.kwargs["reply_markup"]
            return next(data for data in callbacks(markup) if data.startswith("support:confirm:"))

        await support.on_callback(callback(ALICE, "support:new"), "en")
        user_text = "Test support issue <not HTML>"
        token = await submit_preview(ALICE, user_text)
        self.assertEqual(await support._list_for(ALICE, 0), ([], False))
        bot.send_message.assert_not_awaited()
        await support.on_callback(callback(BOB, token), "en")
        self.assertEqual(await support._list_for(ALICE, 0), ([], False))
        bot.send_message.assert_not_awaited()
        await support.on_callback(callback(ALICE, token), "en")
        await support.on_callback(callback(ALICE, token), "en")  # stale confirmation cannot duplicate
        entries, _ = await support._list_for(ALICE, 0)
        self.assertEqual(len(entries), 1)
        ticket_id = entries[0][0]
        bot.send_message.assert_awaited_once()
        self.assertEqual(bot.send_message.await_args.args[0], OWNER)
        self.assertNotIn(user_text, bot.send_message.await_args.args[1])
        self.assertEqual((await support.ticket_for(ALICE, ticket_id)).body, user_text)
        self.assertIsNone(await support.ticket_for(BOB, ticket_id))
        self.assertIsNone(await support.ticket_for(DELEGATE, ticket_id, owner=True))
        self.assertEqual((await support.ticket_for(OWNER, ticket_id, owner=True)).body, user_text)
        await support.on_callback(callback(DELEGATE, f"support:owner_reply:{ticket_id}"), "en")
        self.assertNotIn(DELEGATE, support._drafts)
        await support.on_callback(callback(OWNER, f"support:owner_reply:{ticket_id}"), "en")
        reply = "Synthetic answer <escaped>"
        owner_confirm = await submit_preview(OWNER, reply)
        bot.send_message.assert_awaited_once()
        await support.on_callback(callback(OWNER, owner_confirm), "en")
        self.assertEqual(bot.send_message.await_count, 2)
        self.assertEqual(bot.send_message.await_args.args[0], ALICE)
        self.assertIn("&lt;escaped&gt;", bot.send_message.await_args.args[1])
        self.assertEqual((await support.ticket_for(ALICE, ticket_id)).latest_reply, reply)


class VerifiedPurchaseReviewsIntegration(TemporaryDatabase):
    async def test_real_receipt_gate_consent_anonymous_review_and_refund_badge(self):
        import reviews
        await reviews.init()
        await admin_roles.grant_role(OWNER, DELEGATE)
        await admin_roles.grant_premium(OWNER, ALICE, 3, "months")
        self.assertFalse(await reviews.has_paid(ALICE))
        quote = await payment_store.create_invoice(BOB, 1, 100)
        self.assertFalse(await reviews.has_paid(BOB))
        self.assertTrue(await payment_store.approve_prepaid(quote, BOB, 100))
        self.assertIsNotNone(await payment_store.accept_prepaid(quote, BOB, 100, "test-confirmed-receipt"))
        self.assertTrue(await reviews.has_paid(BOB))

        def callback(user, data, message_id, sent_id):
            msg = SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=user), message_id=message_id,
                                  answer=AsyncMock(return_value=SimpleNamespace(message_id=sent_id)))
            return SimpleNamespace(message=msg, from_user=SimpleNamespace(id=user, is_bot=False),
                                   data=data, answer=AsyncMock())

        def button_from(call, match):
            markup = call.message.answer.await_args.kwargs["reply_markup"]
            return next(data for data in callbacks(markup) if match(data))

        with patch.object(reviews, "sessions", reviews.Sessions()):
            free = callback(ALICE, "reviews:write", 1, 2)
            await reviews.on_callback(free, "en")
            self.assertIsNone(reviews.sessions.get(ALICE, "rate"))
            write = callback(BOB, "reviews:write", 10, 11)
            await reviews.on_callback(write, "en")
            rate = button_from(write, lambda action: action.startswith("reviews:rate:") and action.endswith(":1"))
            scored = callback(BOB, rate, 11, 12)
            await reviews.on_callback(scored, "en")
            text = "Synthetic feedback about the paid plan"
            msg = SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=BOB),
                                  from_user=SimpleNamespace(id=BOB, is_bot=False), message_id=13, text=text,
                                  answer=AsyncMock(return_value=SimpleNamespace(message_id=14)))
            self.assertTrue(await reviews.handle_input(msg, "en"))
            token = next(action for action in callbacks(msg.answer.await_args.kwargs["reply_markup"])
                         if action.startswith("reviews:publish:"))
            self.assertIsNone(await reviews.own_review(BOB))
            await reviews.on_callback(callback(ALICE, token, 14, 15), "en")
            self.assertEqual((await reviews.public_page())[1], 0)
            await reviews.on_callback(callback(BOB, token, 14, 15), "en")
            await reviews.on_callback(callback(BOB, token, 14, 15), "en")
            counts, total, items = await reviews.public_page()
            self.assertEqual((counts, total), ({1: 1}, 1))
            self.assertEqual((items[0].rating, items[0].text, items[0].paid), (1, "", True))
            self.assertEqual(set(vars(items[0])), {"rating", "text", "paid"})

        review_id = (await storage._rows("SELECT id FROM premium_reviews WHERE user_id = ?", BOB))[0][0]
        revision = (await reviews.own_review(BOB))[3]
        self.assertFalse(await reviews._moderate(DELEGATE, review_id, revision, "show"))
        self.assertTrue(await reviews._moderate(OWNER, review_id, revision, "show"))
        self.assertEqual((await reviews.public_page())[2][0].text, text)
        revision = (await reviews.own_review(BOB))[3]
        self.assertTrue(await reviews._moderate(OWNER, review_id, revision, "hide"))
        counts, total, items = await reviews.public_page()
        self.assertEqual((counts, total, items[0].text), ({1: 1}, 1, ""))
        rowid = (await storage.recent_payments())[0][0]
        await payment_store.refund_entitlement(rowid)
        self.assertFalse(await reviews.has_paid(BOB))
        counts, total, items = await reviews.public_page()
        self.assertEqual((counts, total, items[0].paid), ({1: 1}, 1, False))


class LocalizedMediaIntegration(unittest.TestCase):
    def test_safety_and_branding_screens_have_real_media_and_valid_telegram_bounds(self):
        asset_names = ("menu", "safety", "settings", "scam", "privacy", "credits")
        for lang in TEXTS:
            for name in asset_names:
                with self.subTest(lang=lang, screen=name):
                    picture, caption, markup = main.screen(name, lang)
                    path = main.ASSETS / lang / f"{picture}.jpg"
                    self.assertTrue(path.is_file(), path)
                    with Image.open(path) as image:
                        image.verify()
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertTrue(markup.inline_keyboard)
                    for row in markup.inline_keyboard:
                        for button in row:
                            self.assertTrue(button.text)
                            if button.callback_data is not None:
                                self.assertLessEqual(len(button.callback_data.encode("utf-8")), 64)
                    if name == "menu":
                        self.assertIn("AntiScam", caption)
                    if name == "credits":
                        self.assertIn("https://t.me/wodazu", caption)
                        self.assertIn("https://t.me/vkshu", caption)

    def test_all_incident_checklist_states_have_localized_assets_and_callback_bounds(self):
        import safety_center
        for lang in TEXTS:
            for topic in safety_center.TOPICS:
                count = len(safety_center.COPY[lang]["topics"][topic]["steps"])
                for mask in range(1 << count):
                    with self.subTest(lang=lang, topic=topic, mask=mask):
                        picture, caption, rows = safety_center.incident(lang, topic, mask)
                        self.assertTrue((main.ASSETS / lang / f"{picture}.jpg").is_file())
                        self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                        self.assertEqual(len([row for row in rows if row and row[0][1].startswith("safety:incident:")]), count + bool(mask))
                        for row in rows:
                            for text, action in row:
                                self.assertTrue(text)
                                self.assertLessEqual(len(action.encode("utf-8")), 64)

    def test_campaign_catalog_illustrations_and_localized_captions_cover_all_languages(self):
        import campaigns
        self.assertGreaterEqual(len(campaigns.TEMPLATES), 12)
        for key in campaigns.TEMPLATES:
            texts = set()
            for lang in TEXTS:
                with self.subTest(template=key, lang=lang):
                    picture, caption = campaigns.render(key, lang)
                    self.assertTrue(picture.is_file(), picture)
                    self.assertEqual(picture.parent.name, lang)
                    with Image.open(picture) as image:
                        image.verify()
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertNotIn("Link Guard", caption)
                    texts.add(caption)
            self.assertEqual(len(texts), len(TEXTS), key)


class SafeCheckerIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_submitted_sensitive_url_is_not_opened_or_forwarded_in_full(self):
        url = "https://sub.example.com/offline-path-marker?token=offline-regression-secret"
        visited = []

        async def offline_send(request):
            visited.append((str(request.url), request.content))
            return httpx.Response(404, request=request)

        # MockTransport cannot open sockets. Ignore host proxy configuration only for this mock.
        original_client = httpx.AsyncClient
        def offline_client(*args, **kwargs):
            return original_client(*args, transport=httpx.MockTransport(offline_send), trust_env=False, **kwargs)

        with patch.object(checker, "_cache", {}), \
             patch.object(checker.httpx, "AsyncClient", side_effect=offline_client), \
             patch.object(httpx.Client, "send", side_effect=AssertionError("sync HTTP disabled")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("DNS disabled")) as dns, \
             patch("socket.create_connection", side_effect=AssertionError("direct network disabled")) as connect:
            result = await checker.analyze_url(url, "fake-sb-key", "fake-vt-key")
            self.assertEqual(visited, [], "sensitive query skips even passive lookups")
            ordinary = await checker.analyze_url("https://sub.example.com/offline-path-marker", "fake-sb-key", "fake-vt-key")
        dns.assert_not_called()
        connect.assert_not_called()
        self.assertTrue(visited, "normal public domains may use passive reputation providers")
        for request_url, body in visited:
            self.assertNotIn(httpx.URL(request_url).host, {"example.com", "sub.example.com"})
            for private_value in ("sub.example.com", "offline-path-marker", "offline-regression-secret"):
                self.assertNotIn(private_value, request_url)
                self.assertNotIn(private_value.encode(), body)
        for checked in (result, ordinary):
            self.assertTrue(any(flag.level in ("warning", "critical") for flag in checked.flags))

    async def test_no_key_file_analysis_is_metadata_only_and_unknown_is_not_safe(self):
        bot = SimpleNamespace(download=AsyncMock(), get_file=AsyncMock())
        message = SimpleNamespace(document=SimpleNamespace(file_name="invoice.pdf.exe", file_size=500,
                                                          mime_type="application/pdf", file_id="fake-id"),
                                  video=None, audio=None, voice=None, animation=None)
        with patch.object(httpx.AsyncClient, "send", side_effect=AssertionError("HTTP disabled")) as send:
            result = await checker.check_file(bot, message, "")
            message.document.file_name = "picture.jpg"
            message.document.mime_type = "image/jpeg"
            unknown = await checker.check_file(bot, message, "")
        bot.download.assert_not_awaited()
        bot.get_file.assert_not_awaited()
        send.assert_not_awaited()
        self.assertFalse(result.downloaded)
        self.assertTrue(any(level == "critical" for level, _, _ in result.flags))
        self.assertFalse(unknown.downloaded)
        self.assertIn(("warning", "file_unverified"), [(flag[0], flag[1]) for flag in unknown.flags])


    async def test_configured_file_reputation_forwards_only_hash(self):
        data = b"synthetic-private-file-bytes-for-regression"
        expected = hashlib.sha256(data).hexdigest()
        doc = SimpleNamespace(file_name="example.txt", file_size=len(data), mime_type="text/plain", file_id="fake-id")
        message = SimpleNamespace(document=doc, video=None, audio=None, voice=None, animation=None)
        async def download(file_id, *, destination):
            self.assertEqual(file_id, "fake-id")
            destination.write(data)
        bot = SimpleNamespace(download=AsyncMock(side_effect=download))
        visited = []
        async def offline_send(request):
            visited.append((request.method, str(request.url), request.content))
            return httpx.Response(200, json={"data":{"attributes":{"last_analysis_stats":{
                "harmless": 1, "malicious": 0, "suspicious": 0, "undetected": 1}}}}, request=request)
        original_client = httpx.AsyncClient
        def offline_client(*args, **kwargs):
            return original_client(*args, transport=httpx.MockTransport(offline_send), trust_env=False, **kwargs)
        with patch.object(checker.httpx, "AsyncClient", side_effect=offline_client):
            result = await checker.check_file(bot, message, "fake-vt-key")
        bot.download.assert_awaited_once()
        self.assertTrue(result.downloaded)
        self.assertEqual(result.sha256, expected)
        self.assertEqual(visited, [("GET", f"https://www.virustotal.com/api/v3/files/{expected}", b"")])
        self.assertIn("file_unverified", [flag[1] for flag in result.flags])
