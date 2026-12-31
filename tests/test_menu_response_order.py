"""Rapid navigation uses the newest accepted private menu, never deletes reports."""
from collections import OrderedDict
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiogram.types import Chat, Message, User

import menu_ui


class MenuResponseOrder(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = SimpleNamespace(id=7654321, delete_message=AsyncMock())
        self.uid = 111222333
        self.state = patch.object(menu_ui, "screens", OrderedDict())
        self.state.start()
        self.addCleanup(self.state.stop)

    def message(self, mid, *, owner=None, bot_sender=True):
        chat = Chat(id=self.uid if owner is None else owner, type="private")
        sender = User(id=self.bot.id if bot_sender else chat.id, is_bot=bot_sender, first_name="Fixture")
        return Message(message_id=mid, date=datetime.now(timezone.utc), chat=chat, from_user=sender,
                       text="Offline fixture").as_(self.bot)

    async def test_stale_menu_does_not_remove_newest_accepted_card(self):
        root = self.message(1, bot_sender=False)
        await menu_ui.displayed(root, self.message(20))
        await menu_ui.displayed(root, self.message(22))
        await menu_ui.displayed(root, self.message(21))
        self.assertEqual(menu_ui.screens[(self.bot.id, self.uid)], 22)
        self.assertEqual([x.args for x in self.bot.delete_message.await_args_list],
                         [(self.uid,20),(self.uid,21)])
        self.assertTrue(menu_ui.is_older_screen(self.message(21)))
        self.assertFalse(menu_ui.is_older_screen(self.message(22)))
        self.assertFalse(menu_ui.is_older_screen(root))

    async def test_late_durable_document_neither_deleted_nor_retires_newer_menu(self):
        root = self.message(1, bot_sender=False)
        await menu_ui.displayed(root, self.message(22))
        await menu_ui.displayed(root, self.message(21), disposable=False)
        self.bot.delete_message.assert_not_awaited()
        self.assertEqual(menu_ui.screens[(self.bot.id, self.uid)],22)
        await menu_ui.displayed(root, self.message(23), disposable=False)
        self.assertNotIn((self.bot.id,self.uid), menu_ui.screens)
        self.bot.delete_message.assert_awaited_once_with(self.uid,22)

    async def test_other_private_chat_is_not_tracked_or_deleted(self):
        root = self.message(1, bot_sender=False)
        await menu_ui.displayed(root, self.message(30, owner=self.uid+1))
        self.assertEqual(dict(menu_ui.screens),{})
        self.bot.delete_message.assert_not_awaited()
