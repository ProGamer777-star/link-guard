"""Per-run localized asset reuse using synthetic Telegram responses.

No recipient discovery, campaign reservation, dispatch or real Telegram request.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendPhoto
from aiogram.types import FSInputFile, PhotoSize

import campaigns


def uploaded(*ids):
    return SimpleNamespace(photo=[PhotoSize(file_id=value, file_unique_id=f"unique-{i}", width=100*(i+1), height=100*(i+1))
                                  for i, value in enumerate(ids)])


class CampaignPhotoCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_locale_cache_and_missing_response_fallback_per_run(self):
        plan = (11, 22, 33, 44, 55)
        bot = SimpleNamespace(send_photo=AsyncMock(side_effect=[
            uploaded("RU_SMALL", "RU_LARGE"), uploaded("RU_LARGE"),
            SimpleNamespace(photo=None), uploaded("EN_VALID"), uploaded("EN_VALID"),
            uploaded("RU_FRESH"),
        ]))

        async def offline_plan(bot_arg, owner, run_id, planned, sender):
            self.assertIs(bot_arg, bot)
            self.assertEqual(planned, plan)
            for uid, lang in zip(planned, ("ru", "ru", "en", "en", "en")):
                await sender(uid, lang)

        with patch.object(campaigns, "run_delivery", offline_plan):
            await campaigns._deliver(bot, 99, "daily", plan, 1)
        calls = bot.send_photo.await_args_list
        self.assertEqual([call.args[0] for call in calls], list(plan))
        self.assertIsInstance(calls[0].args[1], FSInputFile)
        self.assertEqual(calls[1].args[1], "RU_LARGE")
        self.assertIsInstance(calls[2].args[1], FSInputFile)
        self.assertIsInstance(calls[3].args[1], FSInputFile)
        self.assertEqual(calls[4].args[1], "EN_VALID")
        for call in calls:
            actions = {button.callback_data for row in call.kwargs["reply_markup"].inline_keyboard for button in row}
            self.assertEqual(actions, {"screen:link", "campaigns:off"})

        async def another_run(bot_arg, owner, run_id, planned, sender):
            await sender(66, "ru")

        with patch.object(campaigns, "run_delivery", another_run):
            await campaigns._deliver(bot, 99, "daily", (66,), 2)
        self.assertIsInstance(bot.send_photo.await_args_list[-1].args[1], FSInputFile)

    async def test_cached_definitive_rejection_is_not_retried_and_cache_clears(self):
        rejected = TelegramBadRequest(method=SendPhoto(chat_id=22, photo="RU_OLD"), message="invalid file reference")
        bot = SimpleNamespace(send_photo=AsyncMock(side_effect=[uploaded("RU_OLD"), rejected, uploaded("RU_NEW")]))

        async def offline_plan(bot_arg, owner, run_id, planned, sender):
            await sender(11, "ru")
            with self.assertRaises(TelegramBadRequest) as error:
                await sender(22, "ru")
            self.assertIs(error.exception, rejected)
            # The next planned user—not a retry for the failed one—uploads anew.
            await sender(33, "ru")

        with patch.object(campaigns, "run_delivery", offline_plan):
            await campaigns._deliver(bot, 99, "daily", (11,22,33), 1)
        calls = bot.send_photo.await_args_list
        self.assertEqual([call.args[0] for call in calls], [11,22,33])
        self.assertIsInstance(calls[0].args[1], FSInputFile)
        self.assertEqual(calls[1].args[1], "RU_OLD")
        self.assertIsInstance(calls[2].args[1], FSInputFile)

    def test_only_real_nonempty_returned_photo_id_is_reusable(self):
        self.assertIsNone(campaigns._reusable_photo_id(None))
        self.assertIsNone(campaigns._reusable_photo_id(SimpleNamespace(photo=[])))
        self.assertIsNone(campaigns._reusable_photo_id(SimpleNamespace(photo=[SimpleNamespace(file_id=" ")])))
        self.assertEqual(campaigns._reusable_photo_id(uploaded("small","large")), "large")
