"""Owner dashboard counts and role boundaries, using temporary SQLite only."""
import tempfile
import unittest
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType

import admin
import admin_overview
import admin_roles
import billing
import campaigns
import consent
import payment_store
import reviews
import storage
import support_tickets


ADMIN_ID = 12345678
USER_ID = 87654321
DAY = 86400
NOW = datetime(2026, 1, 31, 10, tzinfo=timezone.utc).timestamp()


def buttons(markup):
    return [button for row in markup.inline_keyboard for button in row]


def call(actor, data):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=actor), data=data, answer=AsyncMock(),
        message=SimpleNamespace(chat=SimpleNamespace(id=actor, type=ChatType.PRIVATE),
                                from_user=SimpleNamespace(id=actor), answer=AsyncMock()),
    )


class TemporaryDatabaseTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(prefix="antiscam-overview-")
        self.addCleanup(temp.cleanup)
        for setting in (patch.object(storage, "DB_PATH", Path(temp.name) / "test.db"),
                        patch.object(billing, "ADMIN_ID", ADMIN_ID)):
            setting.start()
            self.addCleanup(setting.stop)
        admin.state.clear()
        self.addCleanup(admin.state.clear)
        await storage.init()
        await admin_roles.init()


DELEGATE = USER_ID
INVITER = USER_ID + 10
EXPIRED = USER_ID + 11
OPTED_OUT = USER_ID + 12
PENDING_INVITER = USER_ID + 13
UNVERIFIED = USER_ID + 14


class OverviewTests(TemporaryDatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await payment_store.init()
        await consent.init()
        await campaigns.init()
        await support_tickets.init()
        await reviews.init()

    async def test_empty_snapshot_and_owner_menu(self):
        with patch.object(admin_overview.time, "time", return_value=NOW):
            snapshot = await admin_overview.owner(ADMIN_ID)
            self.assertEqual(snapshot.basic, admin_overview.BasicOverview("2026-01-31", 0, 0, 0, 0))
            self.assertEqual(snapshot.captured_at, NOW)
            for field in fields(snapshot):
                if field.name not in {"basic", "captured_at", "reviews_verified_average"}:
                    self.assertEqual(getattr(snapshot, field.name), 0, field.name)
            self.assertIsNone(snapshot.reviews_verified_average)

            event = call(ADMIN_ID, "admin:stats")
            await admin.stats(event)
            event.answer.assert_awaited_once()
            event.message.answer.assert_awaited_once()
            text = event.message.answer.await_args.args[0]
            self.assertIn("Операционный обзор AntiScam", text)
            self.assertIn("Средняя подтверждённая оценка: <b>—</b>", text)
            self.assertIn("Срез: 31.01.2026 10:00 UTC", text)
            markup = event.message.answer.await_args.kwargs["reply_markup"]
            self.assertEqual({button.callback_data for button in buttons(markup)},
                             {"admin:stats", "support:owner", "reviews:owner", "admin:roles",
                              "campaigns:home", "admin:payments", "admin"})

    async def test_real_aggregates_exclude_legacy_refs_refunds_and_unverified_optins(self):
        with patch.object(admin_overview.time, "time", return_value=NOW):
            for user in (INVITER, DELEGATE, EXPIRED, OPTED_OUT, PENDING_INVITER):
                await storage.save_user(user, "verified", 1)
                await consent.record_decision(user, True)
            await storage.save_user(EXPIRED, "premium_until", NOW - DAY)
            await storage.save_user(EXPIRED, "ref_count", 700)  # legacy counter is not a confirmed new invitation
            await storage.save_user(PENDING_INVITER, "premium_until",
                                    datetime(9999, 12, 1, tzinfo=timezone.utc).timestamp())
            await storage.save_user(UNVERIFIED, "premium_until", NOW + DAY)

            for inviter, base in ((INVITER, USER_ID + 100), (PENDING_INVITER, USER_ID + 200)):
                for user in range(base, base + 5):
                    self.assertTrue(await storage.capture_referral(user, inviter))
                    self.assertIsNotNone(await storage.confirm_user_with_referral(user))
                self.assertTrue(await storage.capture_referral(base + 5, inviter))  # not yet confirmed

            await storage.count_usage(INVITER)
            await storage.count_usage(INVITER)
            await storage.count_usage(DELEGATE)
            async with storage._db() as db:
                await db.execute("INSERT INTO usage (user_id,day,n) VALUES (?,?,?)",
                                 (EXPIRED, "2026-01-30", 99))

            await admin_roles.grant_role(ADMIN_ID, DELEGATE)
            await admin_roles.grant_role(ADMIN_ID, EXPIRED)
            await admin_roles.revoke_role(ADMIN_ID, EXPIRED)
            with patch.object(billing, "ADMIN_ID", OPTED_OUT):
                await admin_roles.grant_role(OPTED_OUT, EXPIRED)  # inactive under original owner's ID

            await campaigns.set_news(INVITER, True)
            await campaigns.set_news(EXPIRED, True)
            await campaigns.set_news(OPTED_OUT, True)
            await campaigns.set_news(OPTED_OUT, False)
            await campaigns.set_news(UNVERIFIED, True)

            await support_tickets.submit_ticket(INVITER, "en", "PRIVATE SUPPORT TEXT", "open-1")
            await support_tickets.submit_ticket(DELEGATE, "en", "Another open ticket", "open-2")
            closed, _ = await support_tickets.submit_ticket(EXPIRED, "en", "Closed ticket", "closed")
            await support_tickets.close_ticket(ADMIN_ID, closed)

            await storage.add_payment("receipt-1", INVITER, 100)
            await storage.add_payment("receipt-2", INVITER, 50)
            self.assertTrue(await reviews._save_confirmed(INVITER, 5, "PRIVATE REVIEW TEXT", NOW))
            await storage.add_payment("refunded", DELEGATE, 40)
            self.assertTrue(await reviews._save_confirmed(DELEGATE, 1, "Poor experience", NOW))
            rowid = (await storage._rows("SELECT rowid FROM payments WHERE charge_id = ?", "refunded"))[0][0]
            await storage.mark_refunded(rowid)
            with patch.object(storage.time, "time", return_value=NOW - 31 * DAY):
                await storage.add_payment("old-receipt", EXPIRED, 200)
            self.assertTrue(await reviews._save_confirmed(EXPIRED, 3, "", NOW))

            snapshot = await admin_overview.owner(ADMIN_ID)
            self.assertEqual(snapshot.basic, admin_overview.BasicOverview("2026-01-31", 15, 3, 3, 2))
            self.assertEqual(snapshot.confirmed_referrals, 10)
            self.assertEqual(snapshot.awarded_rewards, 1)
            self.assertEqual(snapshot.awarded_months, 1)
            self.assertEqual(snapshot.pending_rewards, 1)
            self.assertEqual(snapshot.active_delegates, 1)
            self.assertEqual(snapshot.open_support_tickets, 2)
            self.assertEqual(snapshot.campaign_recipients, 2)
            self.assertEqual(snapshot.reviews_total, 3)
            self.assertEqual(snapshot.reviews_verified, 2)
            self.assertEqual(snapshot.reviews_verified_average, 4)
            self.assertEqual(snapshot.review_texts_pending, 2)
            self.assertEqual(snapshot.stars_month, 150)
            self.assertEqual(snapshot.stars_total, 350)

            text = admin_overview.format_owner(snapshot)
            self.assertIn("4,00/5", text)
            for private_value in ("PRIVATE SUPPORT TEXT", "PRIVATE REVIEW TEXT", "receipt-1", str(INVITER)):
                self.assertNotIn(private_value, text)
            self.assertEqual(snapshot, await admin_overview.owner(ADMIN_ID))

            event = call(DELEGATE, "admin:stats")
            await admin.stats(event)
            delegate_text = event.message.answer.await_args.args[0]
            self.assertIn("Проверок сегодня: <b>3</b> от 2 чел.", delegate_text)
            for forbidden in ("Звёзд", "обращения", "рефералы", "Подписчики", "отзывов", "350", "150"):
                self.assertNotIn(forbidden, delegate_text)
            self.assertEqual({b.callback_data for b in buttons(event.message.answer.await_args.kwargs["reply_markup"])},
                             {"admin"})
            self.assertEqual(await admin_overview.basic(DELEGATE), snapshot.basic)

    async def test_owner_permission_is_checked_before_query_and_revoked_delegate_denied(self):
        await admin_roles.grant_role(ADMIN_ID, DELEGATE)
        with patch.object(storage, "_db", side_effect=AssertionError("owner data must not be queried")):
            with self.assertRaises(PermissionError):
                await admin_overview.owner(DELEGATE)
            with self.assertRaises(PermissionError):
                await admin_overview.owner(UNVERIFIED)
        await admin_roles.revoke_role(ADMIN_ID, DELEGATE)
        with self.assertRaises(PermissionError):
            await admin_overview.basic(DELEGATE)
        event = call(DELEGATE, "admin:stats")
        await admin.stats(event)
        event.answer.assert_awaited_once_with("Недостаточно прав.", show_alert=True)
        event.message.answer.assert_not_awaited()


class BasicOverviewIsolationTests(TemporaryDatabaseTest):
    # This fixture deliberately does not install payment/review/campaign/support migrations.
    async def test_delegate_only_uses_basic_schema_and_owner_data_stays_unread(self):
        await admin_roles.grant_role(ADMIN_ID, DELEGATE)
        await storage.save_user(DELEGATE, "verified", 1)
        with patch.object(admin_overview.time, "time", return_value=NOW):
            self.assertEqual(await admin_overview.basic(DELEGATE),
                             admin_overview.BasicOverview("2026-01-31", 1, 0, 0, 0))
            event = call(DELEGATE, "admin:stats")
            await admin.stats(event)
            event.message.answer.assert_awaited_once()
