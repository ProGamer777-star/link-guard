"""Private Premium receipt history, isolated SQLite and offline Telegram dispatcher."""
import json
from datetime import datetime, timezone
from unittest.mock import patch

import consent
import purchase_receipts as receipts
import storage
from test_night_routing import ALICE, BOB, GROUP, DispatcherFixture, actions

NOW = datetime(2026, 12, 31, 12, 30, 0, tzinfo=timezone.utc).timestamp()


class PurchaseReceiptsTests(DispatcherFixture):
    @staticmethod
    def screen(calls):
        return next(method for method in calls if method.__api_method__ == "sendMessage")

    async def ledger(self):
        async with storage._db() as db:
            await db.executemany("INSERT INTO premium_invoices(payload,user_id,months,stars,created) VALUES(?,?,?,?,?)", [
                ("p1:PRIVATE-QUOTE-1", ALICE, 3, 300, NOW-100),
                ("p1:PRIVATE-QUOTE-2", ALICE, 12, 1200, NOW-100),
                ("p1:PRIVATE-QUOTE-BOB", BOB, 24, 2400, NOW-100),
                ("p1:PRIVATE-QUOTE-AMOUNT", ALICE, 1, 150, NOW-100),
                ("p1:PRIVATE-QUOTE-ONLY", ALICE, 24, 9999, NOW-100),
            ])
            await db.executemany("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind,invoice_payload) "
                                 "VALUES(?,?,?,?,?,?,?,?)", [
                (1, "PRIVATE-CHARGE-1", ALICE, 100, NOW-10, 0, "legacy", "premium"),
                (2, "PRIVATE-CHARGE-2", ALICE, 200, NOW-9, 0, "legacy", "premium"),
                (3, "PRIVATE-CHARGE-3", ALICE, 2400, NOW-8, 0, "prepaid", "p1:PRIVATE-QUOTE-BOB"),
                (4, "PRIVATE-CHARGE-4", ALICE, 151, NOW-7, 0, "prepaid", "p1:PRIVATE-QUOTE-AMOUNT"),
                (5, "PRIVATE-CHARGE-5", ALICE, 1200, NOW-6, 1, "prepaid", "p1:PRIVATE-QUOTE-2"),
                (6, "PRIVATE-CHARGE-6", ALICE, 500, NOW-5, 0, "legacy", "premium"),
                (7, "PRIVATE-CHARGE-7", ALICE, 300, NOW, 0, "prepaid", "p1:PRIVATE-QUOTE-1"),
                (8, "PRIVATE-CHARGE-BOB", BOB, 9876, NOW, 0, "legacy", "premium"),
            ])
            await db.execute("UPDATE payments SET legacy_expires=?,credit_start=?,credit_end=? WHERE rowid=6",
                             (NOW+30000,NOW-86400,NOW+30000))
            await db.executemany("INSERT INTO premium_unverified_payments(rowid,charge_id,user_id,currency,stars,payload,created) "
                                 "VALUES(?,?,?,?,?,?,?)", [
                (1, "PRIVATE-UNMATCHED-1", ALICE, "XTR", 456, "PRIVATE-PAYLOAD", NOW),
                (2, "PRIVATE-UNMATCHED-2", ALICE, "USD", 777, "PRIVATE-PAYLOAD", NOW-10),
                (3, "PRIVATE-UNMATCHED-BOB", BOB, "XTR", 8888, "PRIVATE-PAYLOAD", NOW),
            ])

    async def test_real_rows_quotes_scope_and_actor_bound_cursor(self):
        await self.ledger()
        page = await receipts.own_receipts(ALICE)
        self.assertEqual(len(page["items"]), receipts.PAGE_SIZE)
        self.assertEqual([row["stars"] for row in page["items"]], [300,500,1200,151,2400,200])
        self.assertEqual([row["term_months"] for row in page["items"]], [3,None,12,None,None,None])
        self.assertEqual(page["items"][2]["status"], "refunded")
        self.assertEqual(page["items"][0]["created_utc"], "2026-12-31T12:30:00Z")
        token = page["next"]
        self.assertIsNotNone(token)
        self.assertEqual(len(token), 27)
        with self.assertRaises(ValueError):
            await receipts.own_receipts(BOB, token)
        with self.assertRaises(ValueError):
            await receipts.own_receipts(ALICE, token, unmatched=True)
        changed = ("A" if token[0] != "A" else "B") + token[1:]
        with self.assertRaises(ValueError):
            await receipts.own_receipts(ALICE, changed)
        async with storage._db() as db:
            await db.execute("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind) "
                             "VALUES(9,'PRIVATE-LATER',?,77,?,0,'legacy')", (ALICE, NOW))
        older = await receipts.own_receipts(ALICE, token)
        self.assertEqual([row["stars"] for row in older["items"]], [100])
        self.assertIsNone(older["next"])
        for value in ("PRIVATE-", str(ALICE), str(BOB), "9999", "9876"):
            self.assertNotIn(value, json.dumps(page["items"], ensure_ascii=False))
        self.assertEqual([row["stars"] for row in (await receipts.own_receipts(BOB))["items"]], [9876])
        self.assertEqual(set(page["items"][0]), {"created_utc", "stars", "is_xtr", "status", "kind", "term_months"})

    async def test_matching_quote_after_payment_is_not_term_evidence(self):
        await self.ledger()
        async with storage._db() as db:
            await db.execute("INSERT INTO premium_invoices(payload,user_id,months,stars,created) VALUES(?,?,?,?,?)",
                             ("p1:PRIVATE-FUTURE", ALICE, 12, 432, NOW+1))
            await db.execute("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind,invoice_payload) "
                             "VALUES(10,'PRIVATE-FUTURE-QUOTE-CHARGE',?,432,?,0,'prepaid','p1:PRIVATE-FUTURE')",
                             (ALICE, NOW))
        entry = (await receipts.own_receipts(ALICE))["items"][0]
        self.assertEqual(entry["stars"], 432)
        self.assertIsNone(entry["term_months"])

    async def test_unmatched_and_refunds_not_mixed(self):
        await self.ledger()
        unmatched = await receipts.own_receipts(ALICE, unmatched=True)
        self.assertEqual([row["status"] for row in unmatched["items"]], ["unmatched", "unmatched"])
        self.assertEqual([row["stars"] for row in unmatched["items"]], [None, 456])
        self.assertTrue(all(row["term_months"] is None for row in unmatched["items"]))
        self.assertEqual(unmatched["view"], "unmatched")
        text = receipts._format(unmatched, "ru")
        self.assertIn("456 ⭐", text)
        self.assertIn("Не Stars", text)
        self.assertIn("не подтверждают выдачу подписки", text)
        self.assertNotIn("777", text)
        self.assertNotIn("8888", text)

    async def test_unclear_main_record_and_already_matched_stale_receipt(self):
        await self.ledger()
        async with storage._db() as db:
            await db.execute("INSERT INTO payments(rowid,charge_id,user_id,stars,created,refunded,kind) "
                             "VALUES(10,'PRIVATE-UNCLEAR',?,0,?,0,'manual')", (ALICE, NOW))
            # The normal application deletes the unmatched row when a payment
            # is applied. A stale copy must not mark the same own receipt unmatched.
            await db.execute("INSERT INTO premium_unverified_payments(rowid,charge_id,user_id,currency,stars,payload,created) "
                             "VALUES(10,'PRIVATE-CHARGE-7',?,'XTR',300,'p1:PRIVATE-QUOTE-1',?)", (ALICE, NOW))
        payment = (await receipts.own_receipts(ALICE))["items"][0]
        self.assertEqual(payment["status"], "unknown")
        self.assertIsNone(payment["kind"])
        self.assertIsNone(payment["term_months"])
        unmatched = await receipts.own_receipts(ALICE, unmatched=True)
        self.assertEqual([row["stars"] for row in unmatched["items"]], [None, 456])

    async def test_own_private_telegram_navigation_and_no_financial_actions(self):
        await self.ledger()
        calls = await self.feed_callback(ALICE, "receipts:home")
        self.assert_one_ack(calls)
        screen = self.screen(calls)
        self.assertIn("My Premium payments", screen.text)
        self.assertIn("2026-12-31 12:30:00 UTC", screen.text)
        self.assertIn("Purchased term: 3 mo.", screen.text)
        self.assertIn("Refund recorded", screen.text)
        self.assertIn("receipts:unmatched", actions(screen))
        self.assertIn("premium", actions(screen))
        cursor_action = next(action for action in actions(screen) if action.startswith("receipts:p:"))
        self.assertLessEqual(len(cursor_action.encode("utf-8")), 64)
        self.assertNotIn("PRIVATE-", screen.text)
        self.assertNotIn(str(ALICE), screen.text)
        self.assertFalse(any(action.startswith(("admin:", "premium_buy:")) for action in actions(screen)))
        foreign = await self.feed_callback(BOB, cursor_action)
        self.assert_one_ack(foreign)
        self.assertFalse(any(method.__api_method__ == "sendMessage" for method in foreign))
        older = self.screen(await self.feed_callback(ALICE, cursor_action))
        self.assertIn("100 ⭐", older.text)
        unmatched = self.screen(await self.feed_callback(ALICE, "receipts:unmatched"))
        self.assertIn("Unmatched receipts", unmatched.text)
        self.assertFalse(any(action.startswith(("admin:", "premium_buy:")) for action in actions(unmatched)))
        for uid, chat in ((ALICE, GROUP), (ALICE, BOB)):
            denied = await self.feed_callback(uid, "receipts:home", chat_id=chat)
            self.assertFalse(any("My Premium payments" in (getattr(method, "text", "") or "") for method in denied))

    async def test_current_consent_and_verification_gates_and_budget(self):
        await self.ledger()
        await consent.record_decision(ALICE, False)
        with self.assertRaises(PermissionError):
            await receipts.own_receipts(ALICE)
        await consent.record_decision(ALICE, True)
        await storage.save_user(ALICE, "verified", 0)
        with self.assertRaises(PermissionError):
            await receipts.own_receipts(ALICE)
        await storage.save_user(ALICE, "verified", 1)
        with patch.object(receipts, "_QUERY_STEP", 1), patch.object(receipts, "_QUERY_BUDGET", 1):
            limited = await receipts.own_receipts(ALICE)
        self.assertFalse(limited["complete"])
        self.assertEqual(limited["items"], [])
        self.assertIsNone(limited["next"])
        self.assertTrue((await receipts.own_receipts(ALICE))["complete"])
        labels = {receipts.receipt_button(lang) for lang in ("ru", "en", "uk", "es")}
        self.assertEqual(len(labels), 4)
        self.assertTrue(all(set(copy) == set(receipts.COPY["en"]) for copy in receipts.COPY.values()))
