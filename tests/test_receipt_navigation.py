"""Personal receipt routes are reachable but remain private and fully onboarded."""
from unittest.mock import patch

import billing
import consent
import main
import menu_ui
import purchase_receipts
import storage
from test_night_routing import ALICE,BOB,BOT_ID,GROUP,DispatcherFixture,actions

ROUTE="receipts:home"


def buttons(calls):
    return [b for m in calls for row in getattr(getattr(m,"reply_markup",None),"inline_keyboard",[]) for b in row]


class ReceiptNavigation(DispatcherFixture):
    async def open_account(self,uid=ALICE):
        await self.feed_message(uid,"/start")
        await self.feed_callback(uid,"screen:account_hub",message_id=menu_ui.screens[(BOT_ID,uid)])

    async def test_premium_and_personal_data_both_link_to_receipts(self):
        for lang,t in main.TEXTS.items():
            markup=main.screen("privacy",lang)[2]
            receipt,=[b for row in markup.inline_keyboard for b in row if b.callback_data==ROUTE]
            self.assertEqual(receipt.text,purchase_receipts.receipt_button(lang))
            self.assertIsNone(receipt.style)
        await self.open_account()
        calls=await self.feed_callback(ALICE,"premium",message_id=menu_ui.screens[(BOT_ID,ALICE)])
        receipt,=[b for b in buttons(calls) if b.callback_data==ROUTE]
        self.assertEqual(receipt.text,purchase_receipts.receipt_button("en"))
        self.assertIsNone(receipt.style)
        calls=await self.feed_callback(ALICE,ROUTE,message_id=menu_ui.screens[(BOT_ID,ALICE)])
        self.assert_one_ack(calls)
        self.assertNotEqual(len(calls),1,"A valid receipt route should render a screen")
        self.assertIn("premium",set().union(*(actions(m) for m in calls)))

    async def test_receipts_remain_in_data_navigation_when_premium_sales_disabled(self):
        with patch.object(billing,"PRICE",0):
            await self.open_account()
            calls=await self.feed_callback(ALICE,"screen:privacy",message_id=menu_ui.screens[(BOT_ID,ALICE)])
            self.assertIn(ROUTE,set().union(*(actions(m) for m in calls)))
            calls=await self.feed_callback(ALICE,ROUTE,message_id=menu_ui.screens[(BOT_ID,ALICE)])
            self.assertIn("premium",set().union(*(actions(m) for m in calls)))
            # An old Premium link should provide useful read-only access even if all sales are off.
            calls=await self.feed_callback(ALICE,"premium",message_id=menu_ui.screens[(BOT_ID,ALICE)])
            emitted=set().union(*(actions(m) for m in calls))
            self.assertIn(ROUTE,emitted)
            self.assertFalse(any(action.startswith("premium_buy:") for action in emitted))

    async def test_receipt_routes_do_not_bypass_current_consent_or_captcha(self):
        receipt_routes=(ROUTE,"receipts:unmatched","receipts:p:"+"A"*27,"receipts:u:"+"B"*27)
        for route in receipt_routes:
            self.assertFalse(main._rights_callback(route,ALICE))
            calls=await self.feed_callback(ALICE,route,chat_id=GROUP)
            self.assert_one_ack(calls,only=True)
            self.assertTrue(calls[0].show_alert)
            calls=await self.feed_callback(ALICE,route,chat_id=BOB)
            self.assert_one_ack(calls,only=True)
            self.assertTrue(calls[0].show_alert)

        await consent.record_decision(ALICE,False)
        calls=await self.feed_callback(ALICE,ROUTE)
        self.assertTrue(any(action.startswith("legal:") for m in calls for action in actions(m)))
        self.assertNotIn(ROUTE,set().union(*(actions(m) for m in calls)))

        await storage.save_user(BOB,"verified",0)
        calls=await self.feed_callback(BOB,ROUTE)
        self.assertTrue(any(m.__api_method__=="sendPhoto" for m in calls))
        self.assertNotIn(ROUTE,set().union(*(actions(m) for m in calls)))

    async def test_miniapp_deep_link_opens_own_receipt_page_only_after_existing_gates(self):
        calls=await self.feed_message(ALICE,"/start web_receipts")
        emitted=set().union(*(actions(m) for m in calls))
        self.assertIn(ROUTE,emitted)
        self.assertIn("premium",emitted)
        self.assertNotIn("screen:checks",emitted)
        for chat in (GROUP,BOB):
            self.assertEqual(await self.feed_message(ALICE,"/start web_receipts",chat_id=chat),[])
        await consent.record_decision(BOB,False)
        calls=await self.feed_message(BOB,"/start web_receipts")
        self.assertTrue(any(action.startswith("legal:") for m in calls for action in actions(m)))
        self.assertNotIn(ROUTE,set().union(*(actions(m) for m in calls)))
        self.assertEqual(await storage.used_today(ALICE),0)

    async def test_preonboarding_payment_support_buttons_do_not_open_new_receipt_rights(self):
        await consent.record_decision(ALICE,False)
        await storage.save_user(ALICE,"verified",0)
        calls=await self.feed_message(ALICE,"/paysupport")
        emitted=set().union(*(actions(m) for m in calls))
        self.assertIn("support:home",emitted)
        self.assertNotIn(ROUTE,emitted)
        self.assertEqual(await storage.used_today(ALICE),0)
