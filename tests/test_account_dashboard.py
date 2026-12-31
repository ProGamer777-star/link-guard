"""Private personal account dashboard, real database and offline Telegram dispatcher."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import billing
import consent
import main
import menu_ui
import payment_store
import storage
from test_night_routing import ALICE, BOB, BOT_ID, DELEGATE, GROUP, OWNER, DispatcherFixture, actions

NOW = datetime(2032, 12, 31, 23, 58, tzinfo=timezone.utc).timestamp()
EXPIRES = datetime(2034, 2, 17, 18, 30, tzinfo=timezone.utc).timestamp()


def card(calls):
    views = [m for m in calls if m.__api_method__ in {"sendPhoto", "editMessageMedia"}]
    if len(views) != 1:
        raise AssertionError(f"Expected one UI card; found {len(views)}")
    view = views[0]
    caption = getattr(view, "caption", None) or view.media.caption
    return caption, {b.callback_data: b for row in view.reply_markup.inline_keyboard for b in row
                     if b.callback_data}, view


class AccountDashboard(DispatcherFixture):
    async def open_account(self, uid=ALICE):
        await self.feed_message(uid, "/start")
        screen_id = menu_ui.screens[(BOT_ID, uid)]
        calls = await self.feed_callback(uid, "screen:account_hub", message_id=screen_id)
        self.assert_one_ack(calls)
        self.assertEqual(menu_ui.screens[(BOT_ID, uid)], screen_id)
        return card(calls)

    async def callback(self, uid, name):
        return card(await self.feed_callback(uid, name, message_id=menu_ui.screens[(BOT_ID, uid)]))

    async def test_free_uses_exact_utc_quota_and_other_users_not_included(self):
        with patch.object(storage.time, "time", return_value=NOW):
            for _ in range(3):
                self.assertTrue(await billing.take_check(ALICE))
            for _ in range(7):
                self.assertTrue(await billing.take_check(BOB))
            await storage.save_user(ALICE, "premium_until", NOW - 86400)
            await storage.save_user(BOB, "premium_until", EXPIRES)
            with patch.object(billing, "take_check", AsyncMock()) as quota:
                caption, buttons, _ = await self.open_account()
                self.assertIn("Plan: <b>Free</b>", caption)
                self.assertIn("<b>3</b> used · <b>27 of 30</b> left", caption)
                self.assertIn("01.01.2033 00:00 UTC", caption)
                self.assertIn("30.12.2032 23:58 UTC", caption)
                self.assertNotIn("2034", caption)
                self.assertEqual(buttons["premium"].text, "Get Premium")
                self.assertTrue({"reviews:home", "invite", "screen:privacy", "screen:menu"} <= set(buttons))
                quota.assert_not_awaited()
            self.assertEqual((await billing.account_status(ALICE)).used_today, 3)

    async def test_active_premium_management_and_all_existing_invoice_routes(self):
        with patch.object(storage.time, "time", return_value=NOW):
            await storage.save_user(ALICE, "premium_until", EXPIRES)
            for _ in range(4):
                await billing.take_check(ALICE)
            caption, buttons, _ = await self.open_account()
            self.assertIn("Plan: <b>Premium</b>", caption)
            self.assertIn("17.02.2034 18:30 UTC", caption)
            self.assertIn("<b>4</b> checks today. No daily limit.", caption)
            self.assertNotIn("quota resets", caption)
            self.assertEqual(buttons["premium"].text, "Manage Premium")
            caption, buttons, _ = await self.callback(ALICE, "premium")
            self.assertTrue(caption.startswith("<b>Manage Premium</b>"))
            self.assertIn("17.02.2034 18:30 UTC", caption)
            self.assertTrue({f"premium_buy:{m}:{billing.plan_price(m)}" for m in billing.TERMS}
                            <= set(buttons))
            self.assertTrue({"terms", "screen:account_hub", "screen:menu", "invite", "reviews:home"} <= set(buttons))
            self.assertNotIn("cancel_sub", buttons)
            self.assertEqual((await billing.account_status(ALICE)).used_today, 4)

    async def test_unlimited_installation_and_owner_are_not_mislabeled_paid(self):
        with patch.object(storage.time, "time", return_value=NOW):
            caption, buttons, _ = await self.open_account(OWNER)
            self.assertIn("Plan: <b>Unlimited access</b>", caption)
            self.assertEqual(buttons["premium"].text, "Premium plans")
            with patch.object(billing, "PRICE", 0):
                caption, buttons, _ = await self.open_account()
                self.assertIn("Plan: <b>Unlimited access</b>", caption)
                self.assertIn("No daily limit", caption)
                self.assertNotIn("premium", buttons)
                await storage.save_user(ALICE, "premium_until", EXPIRES)
                caption, buttons, _ = await self.open_account()
                self.assertIn("Plan: <b>Premium</b>", caption)
                self.assertEqual(buttons["premium"].text, "Manage Premium")
                caption, buttons, _ = await self.callback(ALICE, "premium")
                self.assertIn("17.02.2034 18:30 UTC", caption)
                self.assertIn("New Premium purchases are disabled", caption)
                self.assertFalse(any(action.startswith("premium_buy:") for action in buttons))

    async def test_active_legacy_cancellation_remains_reachable_with_sales_off(self):
        with patch.object(storage.time, "time", return_value=NOW):
            self.assertTrue(await payment_store.approve_legacy(ALICE, 100, 100))
            await payment_store.accept_legacy(ALICE, 100, "dashboard-legacy",
                                              int(EXPIRES), True, 100)
            with patch.object(billing, "PRICE", 0):
                _, buttons, _ = await self.open_account()
                self.assertEqual(buttons["premium"].text, "Manage Premium")
                caption, buttons, _ = await self.callback(ALICE, "premium")
                self.assertIn("cancel_sub", buttons)
                self.assertIn("Old 30-day subscriptions", caption)
                self.assertFalse(any(action.startswith("premium_buy:") for action in buttons))

    async def test_referrals_real_confirmed_reward_progress_historical_and_own_link(self):
        with patch.object(storage.time, "time", return_value=NOW):
            await storage.save_user(ALICE, "ref_count", 8)
            for uid in range(3000, 3000 + billing.REFERRAL_GOAL + 1):
                self.assertTrue(await storage.capture_referral(uid, ALICE))
                await storage.confirm_user_with_referral(uid)
            progress = await storage.referral_progress(ALICE)
            self.assertEqual(progress.progress, 1)
            self.assertEqual(progress.earned_months, 1)
            self.assertEqual(progress.historical, 8)
            caption, _, _ = await self.open_account()
            self.assertIn(f"Confirmed friends: {billing.REFERRAL_GOAL + 1}", caption)
            self.assertIn(f"Next reward: <b>1/{billing.REFERRAL_GOAL}</b> · {billing.REFERRAL_GOAL-1} more", caption)
            self.assertIn("Premium months awarded: 1", caption)
            self.assertIn("Historical invitations outside the current program: 8", caption)
            self.assertNotIn("awaiting credit", caption)
            caption, buttons, view = await self.callback(ALICE, "invite")
            self.assertIn("Confirmed friends:", caption)
            link = f"https://t.me/{main.bot_username}?start=ref_{ALICE}"
            self.assertIn(link, caption)
            self.assertNotIn(f"ref_{BOB}", caption)
            copy, = [b for row in view.reply_markup.inline_keyboard for b in row if b.copy_text]
            self.assertEqual(copy.copy_text.text, link)
            self.assertIn("screen:account_hub", buttons)
            bob, _, _ = await self.open_account(BOB)
            self.assertIn("Confirmed friends: 0", bob)
            self.assertNotIn("Historical invitations outside", bob)

    async def test_pending_referral_reward_is_not_displayed_as_already_awarded(self):
        with patch.object(storage.time, "time", return_value=NOW):
            maximum = datetime(9999, 12, 31, 23, 57, tzinfo=timezone.utc).timestamp()
            await storage.save_user(ALICE, "premium_until", maximum)
            for uid in range(4000, 4000 + billing.REFERRAL_GOAL):
                self.assertTrue(await storage.capture_referral(uid, ALICE))
                await storage.confirm_user_with_referral(uid)
            progress = await storage.referral_progress(ALICE)
            self.assertEqual(progress.earned_months, 0)
            self.assertEqual(progress.pending_months, 1)
            caption, _, _ = await self.open_account()
            self.assertIn("31.12.9999 23:57 UTC", caption)
            self.assertIn("Premium months awarded: 0", caption)
            self.assertIn("Premium months awaiting credit: 1", caption)

    async def test_over_limit_usage_after_expired_premium_is_not_understated(self):
        with patch.object(storage.time, "time", return_value=NOW):
            await storage.save_user(ALICE, "premium_until", NOW + 60)
            for _ in range(billing.FREE_DAILY + 2):
                await billing.take_check(ALICE)
            await storage.save_user(ALICE, "premium_until", NOW - 10)
            caption, _, _ = await self.open_account()
            self.assertIn(f"<b>{billing.FREE_DAILY + 2}</b> used", caption)
            self.assertIn(f"<b>0 of {billing.FREE_DAILY}</b> left", caption)

    async def test_unauthorized_callback_does_not_read_account_or_referrals(self):
        with patch.object(billing, "account_status", AsyncMock()) as status, \
             patch.object(storage, "referral_progress", AsyncMock()) as referral:
            for uid, chat in ((ALICE, GROUP), (ALICE, BOB), (DELEGATE, OWNER)):
                for route in ("screen:account_hub", "premium", "invite"):
                    calls = await self.feed_callback(uid, route, chat_id=chat)
                    self.assert_one_ack(calls, only=True)
                    self.assertTrue(calls[0].show_alert)
            await storage.save_user(ALICE, "verified", 0)
            await self.feed_callback(ALICE, "screen:account_hub")
            await consent.record_decision(BOB, False)
            await self.feed_callback(BOB, "screen:account_hub")
            status.assert_not_awaited()
            referral.assert_not_awaited()

    async def test_all_locales_have_compact_visible_account_and_storefront(self):
        with patch.object(storage.time, "time", return_value=NOW):
            for lang,t in main.TEXTS.items():
                await storage.save_user(ALICE, "lang", lang)
                await storage.save_user(ALICE, "premium_until", EXPIRES)
                caption, buttons, _ = await self.open_account()
                self.assertIn(t["account"]["title"], caption)
                self.assertIn(t["account"]["plan_premium"], caption)
                self.assertIn("17.02.2034 18:30 UTC", caption)
                self.assertEqual(buttons["premium"].text, t["account"]["manage"])
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                caption, _, _ = await self.callback(ALICE, "premium")
                self.assertIn(t["account"]["manage_title"], caption)
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
