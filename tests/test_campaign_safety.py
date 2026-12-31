"""Offline owner campaign preview/consent boundary regression tests."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType

import billing
import campaigns
import consent
import storage


class CampaignSafety(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = patch.object(storage, 'DB_PATH', Path(self.tmp.name)/'test.sqlite')
        self.db.start(); self.addCleanup(self.db.stop)
        self.owner = patch.object(billing, 'ADMIN_ID', 99)
        self.owner.start(); self.addCleanup(self.owner.stop)
        campaigns.PENDING.clear(); self.addCleanup(campaigns.PENDING.clear)
        campaigns.ACTIVE=False
        await storage.init(); await consent.init(); await campaigns.init()

    def callback(self,data,uid=99,msg_id=10):
        msg=SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE,id=uid),message_id=msg_id,
                            answer_photo=AsyncMock(return_value=SimpleNamespace(message_id=20)), answer=AsyncMock())
        return SimpleNamespace(from_user=SimpleNamespace(id=uid),message=msg,data=data,answer=AsyncMock())

    async def verify_and_opt(self,uid):
        await storage.save_user(uid,'verified',1)
        await storage.save_user(uid,'lang','en')
        await consent.record_decision(uid, True)
        await campaigns.set_news(uid,True)

    async def test_empty_audience_cannot_be_confirmed(self):
        call=self.callback('campaigns:preview:daily')
        await campaigns.preview(call)
        self.assertNotIn(99,campaigns.PENDING)
        markup=call.message.answer_photo.await_args.kwargs['reply_markup']
        self.assertFalse(any(b.callback_data.startswith('campaigns:confirm:') for row in markup.inline_keyboard for b in row))

    async def test_preview_freezes_audience_and_binds_message_and_token(self):
        await self.verify_and_opt(11)
        await campaigns.preview(self.callback('campaigns:preview:daily'))
        token=campaigns.PENDING[99][1]
        bot=SimpleNamespace(send_photo=AsyncMock(),send_message=AsyncMock())
        await self.verify_and_opt(22)  # subscribed only after the preview, not part of confirmation
        await campaigns.confirm(self.callback(f'campaigns:confirm:{token}',msg_id=19),bot)
        self.assertIn(99,campaigns.PENDING)
        await campaigns.confirm(self.callback('campaigns:confirm:old',msg_id=20),bot)
        self.assertIn(99,campaigns.PENDING)
        await campaigns.confirm(self.callback(f'campaigns:confirm:{token}',uid=55,msg_id=20),bot)
        self.assertIn(99,campaigns.PENDING)
        await campaigns.confirm(self.callback(f'campaigns:confirm:{token}',msg_id=20),bot)
        await asyncio.gather(*list(campaigns.TASKS))
        self.assertEqual([args.args[0] for args in bot.send_photo.await_args_list],[11])
        await campaigns.confirm(self.callback(f'campaigns:confirm:{token}',msg_id=20),bot)
        self.assertEqual(bot.send_photo.await_count,1)

    async def test_opt_out_after_preview_is_respected_and_cta_is_direct(self):
        await self.verify_and_opt(11); await self.verify_and_opt(22)
        await campaigns.preview(self.callback('campaigns:preview:referral'))
        token=campaigns.PENDING[99][1]
        await campaigns.set_news(11,False)
        bot=SimpleNamespace(send_photo=AsyncMock(),send_message=AsyncMock())
        await campaigns.confirm(self.callback(f'campaigns:confirm:{token}',msg_id=20),bot)
        await asyncio.gather(*list(campaigns.TASKS))
        self.assertEqual([args.args[0] for args in bot.send_photo.await_args_list],[22])
        markup=bot.send_photo.await_args.kwargs['reply_markup']
        self.assertEqual(markup.inline_keyboard[0][0].callback_data,'invite')
        self.assertEqual(markup.inline_keyboard[1][0].callback_data,'campaigns:off')
