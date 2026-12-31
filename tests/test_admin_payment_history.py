"""Owner-only payment history, real isolated SQLite and offline Telegram dispatcher."""
from datetime import datetime, timezone
from unittest.mock import patch

import admin
import admin_overview
import storage
from test_night_routing import ALICE, BOB, DELEGATE, GROUP, OWNER, DispatcherFixture, actions

NOW = datetime(2026, 12, 31, 8, 15, 20, tzinfo=timezone.utc).timestamp()


class PaymentHistoryTests(DispatcherFixture):
    @staticmethod
    def screen(calls):
        return next(method for method in calls if method.__api_method__ == "sendMessage")

    async def insert_receipts(self):
        async with storage._db() as db:
            # Several receipts share a timestamp; page order is the stable record ID.
            await db.executemany("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind,credit_start,credit_end) "
                                 "VALUES(?,?,?,?,?,?,?,?,?)", [
                (i, f"SECRET-CHARGE-{i}", ALICE if i%2 else BOB, 100+i,
                 NOW if i%2 else NOW-60, int(i in (2, 8)), "legacy" if i%2 else "prepaid",
                 None if i%2 else NOW, None if i%2 else NOW+86400)
                for i in range(1, 13)
            ])
            await db.execute("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind) "
                             "VALUES(13,'SECRET-UNKNOWN',?,0,NULL,0,'manual')", (ALICE,))
            await db.executemany("INSERT INTO premium_unverified_payments "
                                 "(rowid,charge_id,user_id,currency,stars,payload,created) VALUES(?,?,?,?,?,?,?)", [
                (1, "SECRET-UNMATCHED-XTR", BOB, "XTR", 887, "SECRET-PAYLOAD", NOW),
                (2, "SECRET-UNMATCHED-USD", ALICE, "USD", 992, "SECRET-PAYLOAD", NOW-60),
            ])

    async def test_keysets_are_bounded_and_stable_with_newer_receipts(self):
        await self.insert_receipts()
        first = await admin_overview.payment_history(OWNER)
        ids = lambda page: [entry.record_id for entry in page.entries]
        self.assertEqual(ids(first), [13, 12, 11, 10, 9, 8])
        self.assertIsNone(first.newer)
        self.assertEqual(first.older, 8)
        # Simulate another recorded receipt, not a financial action.
        async with storage._db() as db:
            await db.execute("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind) "
                             "VALUES(14,'SECRET-LATER',?,42,?,0,'prepaid')", (ALICE, NOW))
        second = await admin_overview.payment_history(OWNER, "a", "o", first.older)
        self.assertEqual(ids(second), [7, 6, 5, 4, 3, 2])
        self.assertEqual(second.newer, 7)
        self.assertEqual(second.older, 2)
        third = await admin_overview.payment_history(OWNER, "a", "o", second.older)
        self.assertEqual(ids(third), [1])
        self.assertIsNone(third.older)
        reversed_page = await admin_overview.payment_history(OWNER, "a", "n", third.newer)
        self.assertEqual(ids(reversed_page), ids(second))
        first_again = await admin_overview.payment_history(OWNER, "a", "n", second.newer)
        self.assertEqual(ids(first_again), ids(first))
        self.assertEqual(first_again.newer, 13)
        self.assertEqual(ids(await admin_overview.payment_history(OWNER, "a", "n", 13)), [14])

    async def test_filters_truthful_currencies_and_no_sensitive_list_identifiers(self):
        await self.insert_receipts()
        all_rows = await admin_overview.payment_history(OWNER, "a")
        self.assertEqual(all_rows.entries[0].state, "unknown")
        self.assertEqual(all_rows.entries[-1].state, "refunded")
        all_text = admin_overview.format_payment_history(all_rows)
        self.assertIn("31.12.2026 08:15:20 UTC", all_text)
        self.assertIn("Дата неизвестна", all_text)
        self.assertIn("Неясная запись", all_text)
        confirmed = await admin_overview.payment_history(OWNER, "c")
        self.assertTrue(all(row.state == "confirmed" for row in confirmed.entries))
        self.assertEqual([row.record_id for row in confirmed.entries], [12, 11, 10, 9, 7, 6])
        refunds = await admin_overview.payment_history(OWNER, "r")
        self.assertEqual([row.record_id for row in refunds.entries], [8, 2])
        self.assertTrue(all(row.state == "refunded" for row in refunds.entries))
        unmatched = await admin_overview.payment_history(OWNER, "u")
        self.assertEqual([entry.state for entry in unmatched.entries], ["unmatched", "unmatched"])
        self.assertEqual([entry.stars for entry in unmatched.entries], [None, 887])
        text = admin_overview.format_payment_history(unmatched)
        self.assertIn("887 ⭐", text)
        self.assertIn("Не XTR", text)
        self.assertNotIn("992", text)
        self.assertIn("Не входят в учтённую выручку", text)
        for page in (all_rows, confirmed, refunds, unmatched):
            for value in (str(ALICE), str(BOB), "SECRET-CHARGE", "SECRET-PAYLOAD"):
                self.assertNotIn(value, admin_overview.format_payment_history(page))
                self.assertNotIn(value, repr(page))

    async def test_real_navigation_detail_and_original_confirmation(self):
        await self.insert_receipts()
        prefix = "admin:paydetail:"
        first = self.screen(await self.feed_callback(OWNER, "admin:payments"))
        self.assertIn("admin:payments:u:f:0", actions(first))
        self.assertIn("admin:payments:a:o:8", actions(first))
        for action in actions(first):
            self.assertLessEqual(len(action.encode("utf-8")), 64)
        self.assertNotIn(str(ALICE), first.text)
        self.assertFalse(any(action.startswith("admin:refund") for action in actions(first)))
        page_calls = await self.feed_callback(OWNER, "admin:payments:c:f:0")
        self.assert_one_ack(page_calls)
        confirmed = self.screen(page_calls)
        self.assertIn(prefix+"12:c:f:0", actions(confirmed))
        detail = self.screen(await self.feed_callback(OWNER, prefix+"12:c:f:0"))
        self.assertIn(str(BOB), detail.text)  # legacy owner-visible account ID in explicit detail
        self.assertNotIn("SECRET-CHARGE", detail.text)
        self.assertIn("admin:refund:12", actions(detail))
        self.assertIn("admin:payments:c:f:0", actions(detail))
        self.assertFalse(any(action.startswith("admin:refundok:") for action in actions(detail)))
        # Only enter the existing confirmation screen in the offline session;
        # never invoke refundok or a financial API method.
        confirm_calls = await self.feed_callback(OWNER, "admin:refund:12")
        self.assert_one_ack(confirm_calls)
        self.assertIn("admin:refundok:12", actions(self.screen(confirm_calls)))
        self.assertFalse(any(method.__api_method__ == "refundStarPayment" for method in confirm_calls))
        refunded = self.screen(await self.feed_callback(OWNER, prefix+"8:r:f:0"))
        self.assertIn("Возврат записан", refunded.text)
        self.assertFalse(any(action.startswith("admin:refund") for action in actions(refunded)))
        unmatched = self.screen(await self.feed_callback(OWNER, "admin:payments:u:f:0"))
        self.assertIn("#Н2", unmatched.text)
        self.assertFalse(any(action.startswith(("admin:refund", prefix)) for action in actions(unmatched)))
        self.assertEqual(len(await storage.recent_payments()), 8)  # original read API unchanged

    async def test_permission_and_cursor_bounds(self):
        with patch.object(storage, "_db", side_effect=AssertionError("non-owner payment query")):
            for uid in (DELEGATE, ALICE):
                with self.assertRaises(PermissionError):
                    await admin_overview.payment_history(uid)
                with self.assertRaises(PermissionError):
                    await admin_overview.payment_detail(uid, 1)
        for cursor in (-(2**63), 0, 2**63, 1.0, False):
            with self.assertRaises(ValueError):
                await admin_overview.payment_history(OWNER, "c", "o", cursor)
        for uid, chat in ((ALICE, ALICE), (DELEGATE, DELEGATE), (OWNER, GROUP), (OWNER, ALICE)):
            for route in ("admin:payments", "admin:payments:u:f:0", "admin:paydetail:1:a:f:0"):
                calls = await self.feed_callback(uid, route, chat_id=chat)
                self.assertFalse(any("История оплат" in (getattr(method, "text", "") or "")
                                     or "Telegram ID" in (getattr(method, "text", "") or "") for method in calls))
        owner_calls = await self.feed_callback(OWNER, "admin:payments:c:o:9223372036854775808")
        self.assert_one_ack(owner_calls)
        self.assertFalse(any(method.__api_method__ == "sendMessage" for method in owner_calls))

    async def test_budget_exhaustion_no_partial_counts_and_refresh(self):
        await self.insert_receipts()
        with patch.object(admin_overview, "_PAYMENT_QUERY_STEP", 1), patch.object(admin_overview, "_PAYMENT_QUERY_BUDGET", 1):
            limited = await admin_overview.payment_history(OWNER, "c")
        self.assertFalse(limited.complete)
        self.assertEqual(limited.entries, ())
        self.assertIn("Не удалось получить полный срез", admin_overview.format_payment_history(limited))
        self.assertTrue((await admin_overview.payment_history(OWNER, "c")).complete)
