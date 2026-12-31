"""Private navigation cleanup through the real dispatcher and mocked Telegram."""
from unittest.mock import patch, AsyncMock
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import DeleteMessage

import main
import menu_ui
from test_night_routing import ALICE, BOB, OWNER, BOT_ID, GROUP, DispatcherFixture


def deletes(calls):
    return [(m.chat_id,m.message_id) for m in calls if m.__api_method__ == "deleteMessage"]


class MenuCleanup(DispatcherFixture):
    async def test_switching_from_photo_to_text_retires_only_old_screen(self):
        await self.feed_message(ALICE, "/start")
        key=(BOT_ID,ALICE)
        original=menu_ui.screens[key]
        edit=await self.feed_callback(ALICE,"screen:helpdesk",message_id=original)
        self.assertEqual(menu_ui.screens[key],original)
        self.assertEqual(deletes(edit),[])
        calls=await self.feed_callback(ALICE,"reviews:home",message_id=original)
        new=menu_ui.screens[key]
        self.assertNotEqual(new,original)
        self.assertEqual(deletes(calls),[(ALICE,original)])
        self.assertLess(next(i for i,m in enumerate(calls) if m.__api_method__=="sendMessage"),
                        next(i for i,m in enumerate(calls) if m.__api_method__=="deleteMessage"))
        calls=await self.feed_callback(ALICE,"menu_new",message_id=new)
        self.assertEqual(deletes(calls),[(ALICE,new)])

    async def test_no_deletion_of_untracked_report_or_other_chat(self):
        await self.feed_message(ALICE,"/start")
        await self.feed_message(BOB,"/start")
        alice=menu_ui.screens[(BOT_ID,ALICE)]
        bob=menu_ui.screens[(BOT_ID,BOB)]
        unknown=self.session.allocate()
        calls=await self.feed_callback(ALICE,"menu_new",message_id=unknown)
        self.assertEqual(deletes(calls),[(ALICE,alice)])
        self.assertEqual(menu_ui.screens[(BOT_ID,BOB)],bob)
        calls=await self.feed_callback(BOB,"screen:settings",chat_id=GROUP)
        self.assertEqual(deletes(calls),[])

    async def test_admin_tabs_are_replaced(self):
        await self.feed_callback(OWNER,"admin")
        old=menu_ui.screens[(BOT_ID,OWNER)]
        calls=await self.feed_callback(OWNER,"admin:stats",message_id=old)
        self.assertEqual(deletes(calls),[(OWNER,old)])
        stats=menu_ui.screens[(BOT_ID,OWNER)]
        calls=await self.feed_callback(OWNER,"campaigns:home",message_id=stats)
        self.assertEqual(deletes(calls),[(OWNER,stats)])

    async def test_refused_deletion_does_not_prevent_new_menu(self):
        await self.feed_message(ALICE,"/start")
        old=menu_ui.screens[(BOT_ID,ALICE)]
        with patch.object(self.bot,"delete_message",AsyncMock(side_effect=TelegramBadRequest(
                method=DeleteMessage(chat_id=ALICE,message_id=old),message="message can't be deleted"))) as delete:
            await self.feed_callback(ALICE,"reviews:home",message_id=old)
        delete.assert_awaited_once_with(ALICE,old)
        self.assertNotEqual(menu_ui.screens[(BOT_ID,ALICE)],old)

    async def test_failed_new_screen_does_not_delete_previous(self):
        await self.feed_message(ALICE,"/start")
        old=menu_ui.screens[(BOT_ID,ALICE)]
        with patch.object(main,"send_picture",AsyncMock(side_effect=RuntimeError("synthetic delivery error"))):
            with self.assertRaises(RuntimeError):
                await self.feed_callback(ALICE,"menu_new",message_id=old)
        self.assertEqual(menu_ui.screens[(BOT_ID,ALICE)],old)

    async def test_campaign_navigation_does_not_edit_or_delete_announcement(self):
        await self.feed_message(ALICE,"/start")
        old=menu_ui.screens[(BOT_ID,ALICE)]
        announcement=self.session.allocate()
        markup=main.keyboard([("Check","screen:link")],[("Unsubscribe","campaigns:off")])
        calls=await self.feed_callback(ALICE,"screen:link",message_id=announcement,markup=markup)
        self.assertEqual(deletes(calls),[(ALICE,old)])
        self.assertFalse(any(m.__api_method__.startswith("editMessage") for m in calls))
        self.assertNotEqual(menu_ui.screens[(BOT_ID,ALICE)],announcement)

    async def test_support_list_navigation_cleans_up_menu_and_preserves_receipt(self):
        await self.feed_message(ALICE,"/start")
        first=menu_ui.screens[(BOT_ID,ALICE)]
        calls=await self.feed_callback(ALICE,"support:home",message_id=first)
        self.assertEqual(deletes(calls),[(ALICE,first)])
        home=menu_ui.screens[(BOT_ID,ALICE)]
        calls=await self.feed_callback(ALICE,"support:mine:0",message_id=home)
        self.assertEqual(deletes(calls),[(ALICE,home)])
