"""Exercise plan selection and payment accounting without Telegram or production data."""

import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType

import billing
import consent
import main
import payment_store
import storage
from texts import TEXTS
from test_regressions import DAY, USER_ID, TemporaryDatabaseTest, buttons, mock_message, timestamp


class PaymentTests(TemporaryDatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await payment_store.init()
        await consent.init()
        await consent.record_decision(USER_ID, True)
        p = patch.object(billing, "PRICE", 100)
        p.start()
        self.addCleanup(p.stop)
        p = patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        for months in (3, 12, 24):
            os.environ.pop(f"PREMIUM_PRICE_{months}M_STARS", None)
        self.now = timestamp(2025, 1, 31, 10)
        p = patch.object(storage.time, "time", return_value=self.now)
        p.start()
        self.addCleanup(p.stop)

    def test_plans_and_prices(self):
        self.assertEqual(tuple(billing.TERMS), (1, 3, 12, 24))
        for months in billing.TERMS:
            with self.subTest(months=months):
                self.assertEqual(billing.plan_price(months), 100 * months)
                self.assertTrue(billing.plan_available(months))
        for months in (-1, 0, 2, 6, 25):
            self.assertFalse(billing.plan_available(months))

    async def test_premium_shows_all_duration_options(self):
        for lang in TEXTS:
            with self.subTest(lang=lang):
                bot = SimpleNamespace(create_invoice_link=AsyncMock())
                msg = mock_message(bot=bot)
                with patch.object(main, "show", AsyncMock()) as show:
                    await main.send_premium(msg, USER_ID, lang)
                show.assert_awaited_once()
                markup = show.await_args.args[-1]
                callbacks = {b.callback_data for b in buttons(markup)}
                self.assertTrue({f"premium_buy:{m}:{billing.plan_price(m)}" for m in billing.TERMS} <= callbacks)
                bot.create_invoice_link.assert_not_awaited()

    async def test_selected_3_month_plan_creates_one_time_user_specific_invoice(self):
        bot = SimpleNamespace()
        message = mock_message(bot=bot, answer_invoice=AsyncMock())
        call = SimpleNamespace(
            data="premium_buy:3:300", from_user=SimpleNamespace(id=USER_ID), message=message,
            bot=bot, answer=AsyncMock(),
        )
        with patch.object(main, "show", AsyncMock()):
            await main.on_premium_buy(call, "en")
        message.answer_invoice.assert_awaited_once()
        invoice = message.answer_invoice.await_args.kwargs
        self.assertEqual(invoice["currency"], "XTR")
        self.assertEqual(sum(price.amount for price in invoice["prices"]), 300)
        self.assertFalse(invoice.get("subscription_period"))
        self.assertEqual(await payment_store.invoice(invoice["payload"]), (USER_ID, 3, 300))

    async def test_pre_checkout_checks_amount_currency_payload_and_payer(self):
        await storage.save_user(USER_ID, "verified", 1)
        await storage.save_user(USER_ID + 1, "verified", 1)
        payload = await payment_store.create_invoice(USER_ID, 3, 300)
        for who, pay, currency, amount, expected in (
            (USER_ID, payload, "XTR", 300, True),
            (USER_ID, payload, "USD", 300, False),
            (USER_ID + 1, payload, "XTR", 300, False),
            (USER_ID, payload, "XTR", 299, False),
            (USER_ID, "unrecognized-invoice", "XTR", 300, False),
        ):
            with self.subTest(who=who, pay=pay == payload, currency=currency, amount=amount):
                query = SimpleNamespace(
                    from_user=SimpleNamespace(id=who, language_code="en"), invoice_payload=pay,
                    currency=currency, total_amount=amount, answer=AsyncMock(),
                )
                await main.on_pre_checkout(query)
                query.answer.assert_awaited_once()
                call = query.answer.await_args
                self.assertEqual(call.kwargs.get("ok", call.args[0] if call.args else None), expected)
        self.assertEqual(await storage.premium_until(USER_ID), 0)
        self.assertEqual(await storage.recent_payments(), [])

    async def test_valid_prepaid_payment_extends_active_premium_once(self):
        expiry = timestamp(2025, 2, 28, 10)
        await storage.save_user(USER_ID, "premium_until", expiry)
        payload = await payment_store.create_invoice(USER_ID, 3, 300)
        paid = await payment_store.accept_prepaid(payload, USER_ID, 300, "charge-one")
        expected = storage.premium_expiry(expiry, 3, "months")
        self.assertEqual(paid, expected)
        self.assertEqual(await storage.premium_until(USER_ID), expected)
        self.assertIsNone(await payment_store.accept_prepaid(payload, USER_ID, 300, "charge-one"))
        self.assertEqual(await storage.premium_until(USER_ID), expected)
        self.assertEqual(len(await storage.recent_payments()), 1)

    async def test_duplicate_payment_race_commits_only_one_credit(self):
        payload = await payment_store.create_invoice(USER_ID, 1, 100)
        results = await asyncio.gather(
            payment_store.accept_prepaid(payload, USER_ID, 100, "same-charge"),
            payment_store.accept_prepaid(payload, USER_ID, 100, "same-charge"),
        )
        self.assertEqual(results.count(None), 1)
        self.assertIn(storage.premium_expiry(self.now, 1, "months"), results)
        self.assertEqual(await storage.premium_until(USER_ID), storage.premium_expiry(self.now, 1, "months"))
        self.assertEqual(len(await storage.recent_payments()), 1)

    async def test_payment_storage_rejects_wrong_payer_amount_or_invoice(self):
        payload = await payment_store.create_invoice(USER_ID, 1, 100)
        for params in (
            (payload, USER_ID + 1, 100, "wrong-payer"),
            (payload, USER_ID, 99, "wrong-amount"),
            ("unknown-invoice", USER_ID, 100, "wrong-invoice"),
        ):
            with self.subTest(charge=params[-1]):
                self.assertIsNone(await payment_store.accept_prepaid(*params))
        self.assertEqual(await storage.premium_until(USER_ID), 0)
        self.assertEqual(await storage.premium_until(USER_ID + 1), 0)
        self.assertEqual(await storage.recent_payments(), [])

    async def test_successful_payment_handler_validates_before_accounting(self):
        payload = await payment_store.create_invoice(USER_ID, 1, 100)
        payment = SimpleNamespace(
            currency="XTR", total_amount=100, invoice_payload=payload,
            telegram_payment_charge_id="successful-event", subscription_expiration_date=None,
            is_recurring=False, is_first_recurring=False,
        )
        msg = mock_message(successful_payment=payment)
        with patch.object(main, "send_sticker", AsyncMock()) as sticker:
            payment.currency = "USD"
            await main.on_payment(msg, "en")
            self.assertEqual(await storage.premium_until(USER_ID), 0)
            self.assertEqual(await storage.recent_payments(), [])
            sticker.assert_not_awaited()

            payment.currency = "XTR"
            payment.total_amount = 99
            await main.on_payment(msg, "en")
            self.assertEqual(await storage.premium_until(USER_ID), 0)
            self.assertEqual(await storage.recent_payments(), [])
            sticker.assert_not_awaited()

            payment.total_amount = 100
            await main.on_payment(msg, "en")
            expiry = storage.premium_expiry(self.now, 1, "months")
            self.assertEqual(await storage.premium_until(USER_ID), expiry)
            self.assertEqual(len(await storage.recent_payments()), 1)
            sticker.assert_awaited_once_with(msg, "safe")

            await main.on_payment(msg, "en")
            self.assertEqual(await storage.premium_until(USER_ID), expiry)
            self.assertEqual(len(await storage.recent_payments()), 1)
            sticker.assert_awaited_once_with(msg, "safe")

    async def test_refund_preserves_non_payment_grants(self):
        await storage.grant_premium(USER_ID, 2, "days")
        payload = await payment_store.create_invoice(USER_ID, 1, 100)
        await payment_store.accept_prepaid(payload, USER_ID, 100, "refundable")
        await storage.grant_premium(USER_ID, 3, "days")
        rowid = (await storage.recent_payments())[0][0]
        known, expiry = await payment_store.refund_entitlement(rowid)
        self.assertTrue(known)
        self.assertEqual(expiry, self.now + 5 * DAY)
        self.assertEqual(await storage.premium_until(USER_ID), self.now + 5 * DAY)
        self.assertTrue((await storage.payment(rowid))[3])

    def test_explicit_and_unavailable_plan_prices_are_not_silently_clamped(self):
        with patch.dict(os.environ, {"PREMIUM_PRICE_3M_STARS": "250", "PREMIUM_PRICE_12M_STARS": "0", "PREMIUM_PRICE_24M_STARS": "12000"}):
            self.assertEqual(billing.plan_price(3), 250)
            self.assertTrue(billing.plan_available(3))
            self.assertFalse(billing.plan_available(12))
            self.assertEqual(billing.plan_price(24), 12000)
            self.assertFalse(billing.plan_available(24))

    async def test_stale_price_button_never_creates_invoice_at_changed_price(self):
        bot = SimpleNamespace()
        message = mock_message(bot=bot, answer_invoice=AsyncMock())
        call = SimpleNamespace(
            data="premium_buy:3:299", from_user=SimpleNamespace(id=USER_ID), message=message,
            bot=bot, answer=AsyncMock(),
        )
        with patch.object(main, "show", AsyncMock()):
            await main.on_premium_buy(call, "en")
        message.answer_invoice.assert_not_awaited()
        self.assertEqual(await storage.recent_payments(), [])

    async def test_legacy_price_approval_survives_price_change_and_cancellation_targets_only_legacy(self):
        self.assertFalse(await payment_store.approve_legacy(USER_ID, 99, 100))
        self.assertTrue(await payment_store.approve_legacy(USER_ID, 100, 100))
        first = self.now + 30 * DAY
        self.assertEqual(await payment_store.accept_legacy(USER_ID, 100, "legacy-first", first, True, 120), first)
        renewed = first + 30 * DAY
        self.assertEqual(await payment_store.accept_legacy(USER_ID, 100, "legacy-renewal", renewed, False, 120), renewed)
        self.assertIsNone(await payment_store.accept_legacy(USER_ID, 100, "legacy-renewal", renewed, False, 120))
        payload = await payment_store.create_invoice(USER_ID, 1, 120)
        await payment_store.accept_prepaid(payload, USER_ID, 120, "prepaid")
        self.assertEqual(await payment_store.legacy_cancel_candidates(USER_ID), ["legacy-first"])
        self.assertTrue(await payment_store.is_legacy_charge("legacy-first"))
        self.assertFalse(await payment_store.is_legacy_charge("prepaid"))
        await payment_store.mark_legacy_canceled("legacy-first")
        self.assertEqual(await payment_store.legacy_cancel_candidates(USER_ID), [])

    async def test_migration_of_older_payments_preserves_entitlement_and_unknown_refund_interval(self):
        import sqlite3
        from pathlib import Path
        path = Path(self.temp.name) / "old-payment.db"
        expiry = self.now + 20 * DAY
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0, lang TEXT, premium_until REAL)")
            db.execute("INSERT INTO users VALUES (?, 1, 'en', ?)", (USER_ID, expiry))
            db.execute("CREATE TABLE payments (charge_id TEXT PRIMARY KEY, user_id INTEGER, stars INTEGER, created REAL, refunded INTEGER NOT NULL DEFAULT 0)")
            db.execute("INSERT INTO payments VALUES ('old-charge', ?, 100, ?, 0)", (USER_ID, self.now - DAY))
        with patch.object(storage, "DB_PATH", path):
            await storage.init()
            await payment_store.init()
            await payment_store.init()
            self.assertEqual(await storage.premium_until(USER_ID), expiry)
            self.assertEqual(await payment_store.legacy_cancel_candidates(USER_ID), ["old-charge"])
            rowid = (await storage.recent_payments())[0][0]
            known, new_expiry = await payment_store.refund_entitlement(rowid)
            self.assertFalse(known)
            self.assertEqual(new_expiry, expiry)
            self.assertEqual(await storage.premium_until(USER_ID), expiry)

    def test_premium_localization_plan_terms_and_rendered_conditions(self):
        from premium_texts import COPY
        from string import Formatter
        self.assertEqual(set(COPY), set(TEXTS))
        for lang, copy in COPY.items():
            self.assertEqual(set(copy), set(COPY["en"]))
            self.assertEqual(set(copy["terms"]), set(billing.TERMS))
            for k, english in COPY["en"].items():
                if isinstance(english, str):
                    def names(template):
                        return sorted(field for _, field, _, _ in Formatter().parse(template) if field is not None)
                    self.assertEqual(names(copy[k]), names(english), f"{lang}:{k}")
            with patch.object(billing, "SUPPORT", "test_support"):
                terms = main.terms_text(lang)
            self.assertIn("test_support", terms)
            for months in billing.TERMS:
                self.assertIn(copy["terms"][months], terms)
                self.assertIn(f"{100 * months} ⭐", terms)
            self.assertLessEqual(len(terms), 1024, lang)
