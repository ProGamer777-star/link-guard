"""Actual UTC quota feedback and compact purchase-term cards; offline Telegram only."""
import os
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import billing
import main
import menu_ui
import payment_store
import safety_center
import storage
from test_night_routing import ALICE, BOT_ID, DispatcherFixture, actions

NOW = datetime(2032,12,31,23,59,tzinfo=timezone.utc).timestamp()


def card(calls):
    views = [m for m in calls if m.__api_method__ in {"sendPhoto","editMessageMedia"}]
    if len(views) != 1:
        raise AssertionError(f"Expected exactly one UI card; found {len(views)}")
    view = views[0]
    return getattr(view,"caption",None) or view.media.caption, view


class QuotaStoreUX(DispatcherFixture):
    async def exhaust(self, uid=ALICE):
        for _ in range(billing.FREE_DAILY):
            self.assertTrue(await billing.take_check(uid))

    async def test_real_exhausted_quota_shows_exact_reset_and_does_not_scan(self):
        with patch.object(storage.time,"time",return_value=NOW):
            await self.exhaust()
            await self.feed_message(ALICE,"/start")
            previous = menu_ui.screens[(BOT_ID,ALICE)]
            with patch.object(main,"reports",side_effect=AssertionError("denied checks must never scan")) as scan:
                calls = await self.feed_message(ALICE,"https://synthetic.test/")
                caption, view = card(calls)
                self.assertIn(main.TEXTS["en"]["account"]["limit_title"],caption)
                self.assertIn(f"<b>{billing.FREE_DAILY}</b> used",caption)
                self.assertIn(f"<b>0 of {billing.FREE_DAILY}</b> left",caption)
                self.assertIn("01.01.2033 00:00 UTC",caption)
                self.assertIn("screen:account_hub",actions(view))
                self.assertIn("menu_new",actions(view))
                self.assertIn("premium",actions(view))
                styled = [(b.callback_data,b.style) for row in view.reply_markup.inline_keyboard for b in row if b.style]
                self.assertEqual(styled,[("screen:account_hub","primary")])
                self.assertIn(previous,[m.message_id for m in calls if m.__api_method__=="deleteMessage"])
                first = menu_ui.screens[(BOT_ID,ALICE)]
                self.assertNotEqual(first,previous)
                calls = await self.feed_message(ALICE,"https://synthetic.test/")
                self.assertIn(first,[m.message_id for m in calls if m.__api_method__=="deleteMessage"])
                scan.assert_not_called()
            self.assertEqual(await storage.used_today(ALICE),billing.FREE_DAILY)
            self.assertEqual(await storage.history(ALICE),({},[]))

    async def test_explicit_text_at_limit_is_denied_without_processing_or_echo(self):
        with patch.object(storage.time,"time",return_value=NOW):
            await self.exhaust()
            await self.feed_message(ALICE,"/check text")
            self.assertTrue(safety_center.sessions.text_pending(ALICE))
            with patch.object(main.safety_center,"text_result",side_effect=AssertionError("denied text must not be evaluated")) as evaluate:
                calls = await self.feed_message(ALICE,"Synthetic private input at quota limit.")
                caption, view = card(calls)
                self.assertIn(main.TEXTS["en"]["account"]["limit_title"],caption)
                self.assertIn("screen:account_hub",actions(view))
                self.assertNotIn("Synthetic private input",caption)
                evaluate.assert_not_called()
            self.assertFalse(safety_center.sessions.text_pending(ALICE))
            self.assertEqual(await storage.used_today(ALICE),billing.FREE_DAILY)
            self.assertEqual(await storage.history(ALICE),({},[]))

    async def test_access_change_after_denied_reservation_does_not_claim_limit_exhausted_or_rescan(self):
        async def late_grant(uid):
            await storage.grant_premium(uid,1,"days")
            return False
        with patch.object(storage.time,"time",return_value=NOW), \
             patch.object(billing,"take_check",side_effect=late_grant) as reserve, \
             patch.object(main,"reports",side_effect=AssertionError("must not silently start a second reservation")) as scans:
            caption, view = card(await self.feed_message(ALICE,"https://synthetic.test/"))
            self.assertIn(main.TEXTS["en"]["account"]["access_changed_title"],caption)
            self.assertNotIn(main.TEXTS["en"]["account"]["limit_title"],caption)
            self.assertIn("Plan: <b>Premium</b>",caption)
            self.assertIn("No daily limit",caption)
            self.assertIn("screen:checks",actions(view))
            self.assertNotIn("premium",actions(view))
            reserve.assert_awaited_once_with(ALICE)
            scans.assert_not_called()
        self.assertEqual(await storage.history(ALICE),({},[]))

    async def test_impossible_premium_prices_do_not_offer_an_unavailable_purchase_at_quota(self):
        env={"PREMIUM_PRICE_3M_STARS":"0","PREMIUM_PRICE_12M_STARS":"99999","PREMIUM_PRICE_24M_STARS":"0"}
        with patch.object(storage.time,"time",return_value=NOW), \
             patch.object(billing,"PRICE",billing.MAX_INVOICE_STARS+1), patch.dict(os.environ,env):
            await self.exhaust()
            caption, view = card(await self.feed_message(ALICE,"https://synthetic.test/"))
            self.assertIn(main.TEXTS["en"]["account"]["limit_note_no_sales"],caption)
            self.assertNotIn("premium",actions(view))
            self.assertIn("screen:account_hub",actions(view))

    async def test_all_valid_terms_render_two_by_two_with_exact_same_invoice_callback_and_amount(self):
        prices={1:100,3:255,12:940,24:1600}
        env={f"PREMIUM_PRICE_{months}M_STARS":str(price) for months,price in prices.items() if months != 1}
        with patch.object(billing,"PRICE",100), patch.dict(os.environ,env):
            for lang in main.TEXTS:
                rows = main.premium_plan_rows(lang)
                self.assertEqual([len(row) for row in rows],[2,2])
                self.assertEqual([button[1] for row in rows for button in row],
                                 [f"premium_buy:{months}:{prices[months]}" for months in billing.TERMS])
                for months,(label,_) in zip(billing.TERMS,[button for row in rows for button in row]):
                    self.assertIn(str(prices[months]),label)
            await self.feed_message(ALICE,"/start")
            await self.feed_callback(ALICE,"screen:account_hub",message_id=menu_ui.screens[(BOT_ID,ALICE)])
            calls = await self.feed_callback(ALICE,"premium",message_id=menu_ui.screens[(BOT_ID,ALICE)])
            _,view=card(calls)
            self.assertEqual([len(row) for row in view.reply_markup.inline_keyboard[:2]],[2,2])
            self.assertFalse(any(b.style for row in view.reply_markup.inline_keyboard[:2] for b in row))
            self.assertIn("premium_buy:3:255",actions(view))
            calls = await self.feed_callback(ALICE,"premium_buy:3:255",message_id=menu_ui.screens[(BOT_ID,ALICE)])
            invoice, = [m for m in calls if m.__api_method__=="sendInvoice"]
            self.assertEqual(invoice.currency,"XTR")
            self.assertEqual(sum(price.amount for price in invoice.prices),255)
            row=await payment_store.invoice(invoice.payload,unpaid_only=True)
            self.assertEqual(row,(ALICE,3,255))

    async def test_unavailable_terms_remain_visible_on_separate_rows_and_cannot_turn_into_invoices(self):
        env={"PREMIUM_PRICE_3M_STARS":"0","PREMIUM_PRICE_12M_STARS":"999999","PREMIUM_PRICE_24M_STARS":"1200"}
        with patch.object(billing,"PRICE",100), patch.dict(os.environ,env):
            for lang in main.TEXTS:
                rows = main.premium_plan_rows(lang)
                self.assertEqual([len(row) for row in rows],[1,1,1,1])
                self.assertEqual([row[0][1] for row in rows],
                                 ["premium_buy:1:100","premium_unavailable","premium_unavailable","premium_buy:24:1200"])
            calls=await self.feed_callback(ALICE,"premium_unavailable")
            self.assert_one_ack(calls,only=True)
            calls=await self.feed_callback(ALICE,"premium_buy:3:0")
            self.assert_one_ack(calls,only=True)
            self.assertTrue(calls[0].show_alert)
        with patch.object(billing,"PRICE",0):
            self.assertEqual(main.premium_plan_rows("en"),[])
