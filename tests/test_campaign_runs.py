"""Offline persistence and stale confirmation checks for broadcast delivery."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendPhoto

import admin
import billing
import campaign_runs
import campaigns
import consent
import storage


class CampaignRunTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj, field, value in ((storage, 'DB_PATH', Path(tmp.name)/'db.sqlite'),
                                  (billing, 'ADMIN_ID', 99),
                                  (campaigns, 'ACTIVE', False),
                                  (campaigns, 'TASKS', set()),
                                  (campaigns, 'PENDING', {}),
                                  (admin, 'state', {})):
            p = patch.object(obj, field, value); p.start(); self.addCleanup(p.stop)
        await storage.init(); await consent.init(); await campaigns.init()

    async def opt_in(self, uid):
        await storage.save_user(uid,'verified',1)
        await storage.save_user(uid,'lang','en')
        await consent.record_decision(uid,True)
        await campaigns.set_news(uid,True)

    def call(self, data, mid=10, uid=99):
        msg=SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE,id=uid),message_id=mid,
                            answer=AsyncMock(),answer_photo=AsyncMock())
        return SimpleNamespace(from_user=SimpleNamespace(id=uid), message=msg, data=data,answer=AsyncMock())

    async def test_restart_marks_only_started_outcomes_uncertain_and_never_resumes(self):
        rid=await campaign_runs.begin(99,'daily',4)
        await campaign_runs.started(rid); await campaign_runs.result(rid,'sent')
        await campaign_runs.started(rid); await campaign_runs.result(rid,'skipped')
        await campaign_runs.started(rid)
        self.assertIsNone(await campaign_runs.begin(99,'manual',1))
        await campaigns.init()
        row=(await campaign_runs.recent(99))[0]
        self.assertEqual(row[3:],('interrupted',4,3,1,1,1))
        self.assertFalse(campaigns.TASKS)
        self.assertIsNotNone(await campaign_runs.begin(99,'manual',1))
        with self.assertRaises(PermissionError):
            await campaign_runs.recent(11)
        with self.assertRaises(PermissionError):
            await campaign_runs.begin(11,'manual',1)

    async def test_uncertain_api_outcome_not_retried_and_history_persisted(self):
        await self.opt_in(11); await self.opt_in(22)
        rid=await campaigns.reserve(99,'daily',(11,22))
        self.assertIsNone(await campaigns.reserve(99,'manual',(11,)))
        send=AsyncMock(side_effect=[TelegramNetworkError(method=SendPhoto(chat_id=11,photo='id'),message='timeout'),None])
        bot=SimpleNamespace(send_message=AsyncMock())
        await campaigns.run_delivery(bot,99,rid,(11,22),send)
        self.assertEqual([x.args[0] for x in send.await_args_list],[11,22])
        row=(await campaign_runs.recent(99))[0]
        self.assertEqual(row[3:],('completed',2,2,1,0,1))
        self.assertFalse(campaigns.ACTIVE)
        self.assertIn('Неясно: 1',bot.send_message.await_args.args[1])
        await campaigns.init()
        self.assertEqual((await campaign_runs.recent(99))[0],row)

    async def test_manual_snapshot_token_and_message_binding(self):
        await self.opt_in(11); await self.opt_in(22)
        admin.state[99]={'step':'broadcast','generation':'owner:99'}
        message=SimpleNamespace(from_user=SimpleNamespace(id=99),chat=SimpleNamespace(type=ChatType.PRIVATE,id=99),
                                message_id=40,answer=AsyncMock(return_value=SimpleNamespace(message_id=41)))
        self.assertTrue(await admin.handle_input(message))
        flow=admin.state[99]
        action='admin:send:'+flow['token']
        self.assertEqual(flow['planned'],(11,22))
        bot=SimpleNamespace(copy_message=AsyncMock(),send_message=AsyncMock())
        await self.opt_in(33); await campaigns.set_news(22,False)
        for bad in (self.call('admin:send',mid=41),self.call(action,mid=42),self.call('admin:send:other',mid=41)):
            await admin.send(bad,bot)
            self.assertIn(99,admin.state)
        self.assertEqual(bot.copy_message.await_count,0)
        await admin.send(self.call(action,mid=41),bot)
        if campaigns.TASKS:
            await asyncio.gather(*tuple(campaigns.TASKS))
        self.assertEqual([x.args for x in bot.copy_message.await_args_list],[(11,99,40)])
        self.assertEqual(bot.copy_message.await_args.kwargs['reply_markup'].inline_keyboard[0][0].callback_data,'campaigns:off')
        await admin.send(self.call(action,mid=41),bot)
        self.assertEqual(bot.copy_message.await_count,1)
        self.assertEqual((await campaign_runs.recent(99))[0][3:],('completed',2,2,1,1,0))

    async def test_history_is_owner_only(self):
        call=self.call('campaigns:history',uid=11)
        await campaigns.history(call)
        call.message.answer.assert_not_awaited()
        call=self.call('campaigns:history')
        await campaigns.history(call)
        self.assertIn("Пока нет запусков",call.message.answer.await_args.args[0])
