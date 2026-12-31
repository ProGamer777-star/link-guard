"""Localized announcement content, owner preview and opted-in recipient CTA navigation.

No campaign is dispatched by these tests; the Telegram dispatcher is offline.
"""
import unittest
from collections import Counter, OrderedDict
from unittest.mock import patch

from PIL import Image

import campaigns
import main
import storage
from test_night_routing import ALICE, OWNER, DispatcherFixture, actions

NEW = {
    "activity": "history:activity:7",
    "counts_report": "history:summary",
    "support_thread": "support:mine:0",
    "checkup": "safety:checkup:telegram:0",
    "practice": "practice:start",
    "languages": "screen:lang",
    "navigation": "menu_new",
    "zip_catalog": "screen:file",
    "verdict": "screen:report_key",
}


class TemplateLibraryTests(unittest.TestCase):
    def test_every_template_registered_once_and_existing_routes_preserved(self):
        keys = [key for _, group in campaigns.CATEGORIES.values() for key in group]
        self.assertEqual(Counter(keys), Counter({key: 1 for key in campaigns.TEMPLATES}))
        self.assertEqual(set(campaigns.CTA), set(campaigns.TEMPLATES))
        self.assertTrue({"checks", "safety", "plans", "news"} <= campaigns.CATEGORIES.keys())
        self.assertTrue(all(campaigns.CTA[key] == action for key, action in NEW.items()))
        self.assertTrue(all(len(action.encode("utf-8")) <= 64 for action in campaigns.CTA.values()))
        self.assertTrue(all(len(group) <= 6 for _, group in campaigns.CATEGORIES.values()))

    def test_new_copy_and_all_localized_asset_paths(self):
        self.assertEqual(set(campaigns.LANGS), {"ru", "en", "uk", "es"})
        for key in NEW:
            captions = set()
            for lang in campaigns.LANGS:
                with self.subTest(template=key, locale=lang):
                    picture, caption = campaigns.render(key, lang)
                    self.assertTrue(picture.is_file())
                    self.assertEqual(picture.parent.name, lang)
                    with Image.open(picture) as asset:
                        asset.verify()
                    preview = "<b>ПРЕДПРОСМОТР</b> · получателей: 999999\n\n" + caption
                    self.assertLessEqual(len(preview.encode("utf-16-le")) // 2, 1024)
                    captions.add(caption)
            self.assertEqual(len(captions), 4, key)
        self.assertIn("не проверка содержимого", campaigns.render("zip_catalog", "ru")[1])
        self.assertIn("только сохранённые", campaigns.render("activity", "ru")[1])
        self.assertIn("бот не читает", campaigns.render("checkup", "ru")[1].lower())
        self.assertIn("без имён файлов, адресов, дат и ID", campaigns.render("counts_report", "ru")[1])


class TemplateRoutingTests(DispatcherFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        change = patch.object(main, "practice_runs", OrderedDict())
        change.start()
        self.addCleanup(change.stop)

    async def test_owner_preview_only_new_library_has_no_dispatch(self):
        await campaigns.set_news(ALICE, True)
        for key in NEW:
            calls = await self.feed_callback(OWNER, f"campaigns:preview:{key}")
            self.assert_one_ack(calls)
            photos = [method for method in calls if method.__api_method__ == "sendPhoto"]
            self.assertEqual(len(photos), 1)
            self.assertEqual(int(photos[0].chat_id), OWNER)
            self.assertIn("ПРЕДПРОСМОТР", photos[0].caption)
            self.assertIn(campaigns.TEMPLATES[key][1][0], photos[0].caption)
            self.assertTrue(any(action.startswith("campaigns:confirm:") for action in actions(photos[0])))
            self.assertEqual(campaigns.PENDING[OWNER][0], key)
            self.assertEqual(campaigns.PENDING[OWNER][4], (ALICE,))
            self.assertFalse(campaigns.ACTIVE)
            self.assertEqual(campaigns.TASKS, set())
        # Leaving the preview cancels it, rather than starting any campaign.
        await self.feed_callback(OWNER, "campaigns:home")
        self.assertNotIn(OWNER, campaigns.PENDING)
        self.assertEqual(campaigns.TASKS, set())

    async def test_new_recipient_cta_routes_reach_real_private_handlers_offline(self):
        await campaigns.set_news(ALICE, True)
        sent_methods = {"sendMessage", "sendPhoto", "sendDocument", "editMessageText",
                        "editMessageMedia", "editMessageCaption"}
        for template, action in NEW.items():
            with self.subTest(template=template, action=action):
                lang = "en"
                labels = campaigns.LABELS[lang]
                markup = campaigns._kb([(labels[0], action)], [(labels[1], "campaigns:off")])
                self.assertIn("campaigns:off", {button.callback_data for row in markup.inline_keyboard for button in row})
                calls = await self.feed_callback(ALICE, action, markup=markup)
                self.assert_one_ack(calls)
                screens = [method for method in calls if method.__api_method__ in sent_methods]
                self.assertTrue(screens, action)
                self.assertTrue(all(int(method.chat_id) == ALICE for method in screens))
                self.assertFalse(campaigns.ACTIVE)
                self.assertEqual(campaigns.TASKS, set())
        self.assertEqual(await storage.used_today(ALICE), 0)
        self.assertTrue(await campaigns.has_news(ALICE))
