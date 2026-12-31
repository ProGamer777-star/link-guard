"""Durable quota, referral and invoice retention tests; all against temporary local files."""
import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import billing
import payment_store
import storage


DAY = 86400
BASE = datetime(2026, 1, 31, 12, tzinfo=timezone.utc).timestamp()


class ReliabilityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db = patch.object(storage, "DB_PATH", Path(self.tmp.name) / "test.db")
        db.start()
        self.addCleanup(db.stop)
        await storage.init()
        await payment_store.init()

    async def test_daily_quota_concurrency_and_restart(self):
        user = 101
        with patch.object(billing, "PRICE", 100), patch.object(billing, "FREE_DAILY", 30), patch.object(billing, "ADMIN_ID", 999):
            results = await asyncio.gather(*(billing.take_check(user) for _ in range(60)))
            self.assertEqual(sum(results), 30)
            self.assertEqual(await storage.used_today(user), 30)
            self.assertEqual((await billing.account_status(user)).remaining, 0)
            await storage.init()
            self.assertFalse(await billing.take_check(user))
            await storage.grant_premium(user, 1, "days")
            self.assertTrue(await billing.take_check(user))
            self.assertTrue((await billing.account_status(user)).premium)
            self.assertIsNone((await billing.account_status(user)).remaining)
            self.assertEqual(await storage.used_today(user), 31)
            self.assertTrue(all(await asyncio.gather(*(billing.take_check(999) for _ in range(35)))))
        with patch.object(billing, "PRICE", 0), patch.object(billing, "ADMIN_ID", 0):
            self.assertTrue(await billing.take_check(user))

    async def test_utc_day_reset_uses_one_instant_and_expiry_is_checked(self):
        user = 102
        midnight = datetime(2026, 2, 1, tzinfo=timezone.utc).timestamp()
        with patch.object(billing, "PRICE", 100), patch.object(billing, "FREE_DAILY", 30):
            with patch.object(storage.time, "time", return_value=midnight - 1):
                await storage.save_user(user, "premium_until", midnight)
                self.assertTrue((await billing.account_status(user)).premium)
                self.assertTrue(await billing.take_check(user))
                self.assertEqual((await billing.account_status(user)).reset_at, midnight)
            with patch.object(storage.time, "time", return_value=midnight):
                self.assertFalse((await billing.account_status(user)).premium)
                self.assertEqual((await billing.account_status(user)).remaining, 30)
                self.assertTrue(await billing.take_check(user))
                status = await billing.account_status(user)
                self.assertEqual((status.used_today, status.remaining, status.reset_at), (1, 29, midnight + DAY))

    async def test_verified_referral_milestones_no_retroactive_credit_and_restart(self):
        inviter, other = 200, 201
        await storage.save_user(inviter, "verified", 1)
        await storage.save_user(other, "verified", 1)
        await storage.save_user(inviter, "ref_count", 9)
        with patch.object(storage.time, "time", return_value=BASE):
            expiry = storage.premium_expiry(BASE, 2, "days")
            await storage.save_user(inviter, "premium_until", expiry)
            self.assertFalse(await storage.capture_referral(inviter, inviter))
            self.assertFalse(await storage.capture_referral(other, inviter))
            self.assertFalse(await storage.capture_referral(300, 99999))
            for i in range(300, 310):
                self.assertTrue(await storage.capture_referral(i, inviter))
                self.assertFalse(await storage.capture_referral(i, other))
            await storage.init()  # captured pending edges survive a restart and additive schema init
            results = await asyncio.gather(*(storage.confirm_user_with_referral(i) for i in range(300, 310)),
                                           *(storage.confirm_user_with_referral(i) for i in range(300, 310)))
            valid = [r for r in results if r is not None]
            self.assertEqual(len(valid), 10)
            self.assertEqual(sorted(r.confirmed for r in valid), list(range(1, 11)))
            self.assertEqual([r.confirmed for r in sorted(valid, key=lambda r: r.confirmed) if r.awarded_until], [5, 10])
            expected = storage.premium_expiry(storage.premium_expiry(expiry, 1, "months"), 1, "months")
            self.assertEqual(await storage.premium_until(inviter), expected)
            progress = await storage.referral_progress(inviter)
            self.assertEqual((progress.historical, progress.confirmed, progress.total, progress.progress,
                              progress.until_next, progress.earned_months), (9, 10, 19, 0, 5, 2))
            self.assertEqual((await storage.referral_progress(other)).confirmed, 0)
            await storage.init()
            self.assertIsNone(await storage.confirm_user_with_referral(300))
            self.assertEqual(await storage.premium_until(inviter), expected)
            self.assertEqual(await storage.referral_progress(inviter), progress)
            self.assertFalse(await storage.capture_referral(300, other))

    async def test_new_user_without_referral_verified_once(self):
        self.assertIsNone(await storage.confirm_user_with_referral(400))
        self.assertTrue((await storage.get_user(400))[0])
        await storage.save_user(401, "verified", 1)
        self.assertFalse(await storage.capture_referral(400, 401))
        self.assertIsNone(await storage.confirm_user_with_referral(400))
        self.assertEqual((await storage.referral_progress(401)).confirmed, 0)

    async def test_quote_retention_keeps_approved_paid_legacy_and_unverified(self):
        user = 500
        with patch.object(storage.time, "time", return_value=BASE):
            stale = await payment_store.create_invoice(user, 1, 100)
            approved = await payment_store.create_invoice(user, 3, 300)
            paid = await payment_store.create_invoice(user, 1, 100)
            unmatched = await payment_store.create_invoice(user, 1, 100)
            self.assertTrue(await payment_store.approve_prepaid(approved, user, 300))
            self.assertIsNotNone(await payment_store.accept_prepaid(paid, user, 100, "paid-charge"))
            await payment_store.record_unverified("unmatched-charge", user, "XTR", 99, unmatched)
            async with storage._db() as db:
                await db.execute("INSERT INTO premium_invoices (payload,user_id,months,stars,created) VALUES (?,?,?,?,?)",
                                 ("p1:old-format", user, 1, 100, BASE))
        with patch.object(storage.time, "time", return_value=BASE + payment_store.QUOTE_TTL + 1):
            self.assertFalse(await payment_store.approve_prepaid(stale, user, 100))
            self.assertEqual(await payment_store.cleanup_stale_quotes(), 1)
            self.assertIsNone(await payment_store.invoice(stale))
            for retained in (approved, paid, unmatched, "p1:old-format"):
                self.assertIsNotNone(await payment_store.invoice(retained))
            self.assertIsNone(await payment_store.invoice(approved, unpaid_only=True))
            self.assertIsNone(await payment_store.invoice(paid, unpaid_only=True))
            self.assertIsNotNone(await payment_store.accept_prepaid(approved, user, 300, "late-paid-charge"))
            await storage.init()
            await payment_store.init()
            self.assertEqual(await payment_store.cleanup_stale_quotes(), 0)
            self.assertEqual(len(await storage.recent_payments()), 2)

    async def test_concurrent_startup_migrations_on_new_file(self):
        fresh = Path(self.tmp.name) / "fresh.db"
        async def start():
            await storage.init()
            await payment_store.init()
        with patch.object(storage, "DB_PATH", fresh):
            await asyncio.gather(*(start() for _ in range(8)))
            await storage.save_user(601, "verified", 1)
            await asyncio.gather(*(start() for _ in range(8)))
            self.assertTrue((await storage.get_user(601))[0])

    async def test_transaction_rolls_back_on_error_and_wal_survives_init(self):
        async with storage._db() as db:
            async with db.execute("PRAGMA journal_mode") as cur:
                self.assertEqual((await cur.fetchone())[0].lower(), "wal")
        with self.assertRaises(RuntimeError):
            async with storage._db() as db:
                await db.execute("INSERT INTO users (id, verified) VALUES (600,1)")
                raise RuntimeError("test rollback")
        self.assertFalse((await storage.get_user(600))[0])
        await storage.init()
        self.assertFalse((await storage.get_user(600))[0])
