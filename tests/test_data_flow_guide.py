"""Operational privacy explanation, separate from the legal documents."""
import unittest

import billing
import main
import safety_center as safety
import storage
from tests import test_night_routing as routing
from tests.test_incident_triage import shown_caption
from texts import TEXTS


class DataFlowPresentation(unittest.TestCase):
    def test_privacy_keeps_history_and_policy_actions_and_adds_one_explanation(self):
        for lang in TEXTS:
            c = safety.COPY[lang]
            with self.subTest(lang=lang):
                _, _, source = safety.screen("privacy", lang)
                actions = {action: label for row in source for label, action in row}
                self.assertEqual(actions["screen:data_flow"], c["btn_data_flow"])
                self.assertTrue({"history", "history:export", "history_clear", "legal:privacy"} <= actions.keys())
                asset, caption, rows = safety.screen("data_flow", lang)
                self.assertEqual(asset, "privacy")
                self.assertTrue((main.ASSETS / lang / f"{asset}.jpg").is_file())
                self.assertEqual(caption, c["data_flow"])
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                self.assertEqual([action for row in rows for _, action in row],
                                 ["legal:privacy", "screen:privacy", "screen:menu"])

    def test_all_locales_explicitly_distinguish_public_root_and_local_zip_hash_modes(self):
        phrases = {
            "ru": ("без поддомена", "не отправляет его базам угроз", "При включённом VirusTotal",
                   "Состав ZIP читается на устройстве", "не удаляет исходные сообщения в Telegram"),
            "en": ("not subdomains", "without sending them to reputation databases", "If VirusTotal is configured",
                   "ZIP inventory is read on-device", "doesn't delete your original Telegram messages"),
            "uk": ("без піддомену", "не надсилаючи його базам загроз", "Якщо VirusTotal налаштовано",
                   "Склад ZIP читається на пристрої", "не видаляє початкові повідомлення в Telegram"),
            "es": ("sin subdominio", "sin enviar el mensaje a bases de amenazas", "Si VirusTotal está configurado",
                   "El índice ZIP se lee en el dispositivo", "no elimina tus mensajes de Telegram"),
        }
        for lang, items in phrases.items():
            caption = safety.COPY[lang]["data_flow"]
            self.assertIn("SHA-256", caption)
            for item in items:
                self.assertIn(item, caption, (lang, item))


class DataFlowRouting(routing.DispatcherFixture):
    async def test_opening_the_explanation_does_not_change_saved_checks_or_quota(self):
        uid = routing.ALICE
        await storage.add_check(uid, "test.example", "warning")
        old_history = await storage.history(uid)
        old_status = await billing.account_status(uid)
        begin = await self.feed_callback(uid, "screen:privacy")
        self.assert_one_ack(begin)
        details = await self.feed_callback(uid, self.find_action(begin, "screen:data_flow"))
        self.assert_one_ack(details)
        self.assertEqual(shown_caption(details), safety.COPY["en"]["data_flow"])
        self.assertEqual(self.find_action(details, "legal:privacy"), "legal:privacy")
        back = await self.feed_callback(uid, self.find_action(details, "screen:privacy"))
        self.assert_one_ack(back)
        self.assertEqual(self.find_action(back, "screen:data_flow"), "screen:data_flow")
        self.assertEqual(await storage.history(uid), old_history)
        self.assertEqual(await billing.account_status(uid), old_status)

    async def test_no_privacy_navigation_in_unowned_contexts(self):
        for options in ({"chat_id": routing.GROUP}, {"chat_id": routing.BOB},
                        {"inline": True}, {"inaccessible": True}):
            with self.subTest(options=options):
                calls = await self.feed_callback(routing.ALICE, "screen:data_flow", **options)
                self.assert_one_ack(calls, only=True)
