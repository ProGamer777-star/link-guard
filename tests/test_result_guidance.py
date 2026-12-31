"""Scope explanations for passive scans, local ZIP previews, and safe navigation."""
import unittest

import billing
import main
import safety_center as safety
import storage
from tests import test_night_routing as routing
from tests.test_incident_triage import shown_caption
from texts import TEXTS


class LocalizedResultGuidance(unittest.TestCase):
    def test_help_links_to_both_result_guides_and_preserves_return_targets(self):
        for lang in TEXTS:
            with self.subTest(lang=lang):
                c = safety.COPY[lang]
                _, _, markup = main.screen("help", lang)
                actions = {b.callback_data: b.text for row in markup.inline_keyboard for b in row}
                self.assertEqual(actions["screen:result_key"], c["btn_result_key"])
                self.assertEqual(actions["screen:report_key"], c["btn_report_key"])
                for route, copy_key, back in (
                    ("result_key", "result_key", "help"),
                    ("report_key", "report_key", "help"),
                    ("file_report_key", "report_key", "file"),
                ):
                    asset, caption, rows = safety.screen(route, lang)
                    self.assertEqual(asset, "guide")
                    self.assertTrue((main.ASSETS / lang / f"{asset}.jpg").is_file())
                    self.assertEqual(caption, c[copy_key])
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertEqual([callback for _, callback in rows[-1]], [f"screen:{back}", "screen:menu"])

    def test_copy_distinguishes_passive_heuristics_unknown_and_zip_metadata(self):
        expected = {
            "ru": ("Сам сайт не посещается", "QR-код.", "Это не доказывает обман", "Нет совпадений.",
                   "Нет данных / проверка неполна.", "без отправки, распаковки", "по расширениям", "размеры не подтверждены"),
            "en": ("The site isn't visited", "QR codes.", "not proof of fraud", "No matches.",
                   "No data / incomplete check.", "without uploads, extraction", "by extension", "sizes aren't verified"),
            "uk": ("Сам сайт не відвідуємо", "QR-код.", "Це не доводить обман", "Немає збігів.",
                   "Немає даних / перевірка неповна.", "без надсилання, розпакування", "за розширенням", "розміри не підтверджено"),
            "es": ("No visitamos el sitio", "Códigos QR.", "no prueba de fraude", "Sin coincidencias.",
                   "Sin datos / análisis incompleto.", "sin enviar ni extraer", "por extensión", "tamaños no se verifican"),
        }
        for lang, words in expected.items():
            c = safety.COPY[lang]
            for phrase in words[:5]:
                self.assertIn(phrase, c["result_key"], (lang, phrase))
            for phrase in ("ZIP", "SHA-256", *words[5:]):
                self.assertIn(phrase, c["report_key"], (lang, phrase))


class ResultGuidanceRouting(routing.DispatcherFixture):
    async def test_result_guides_are_read_only_navigation_without_scan_debit(self):
        uid = routing.ALICE
        old_history = await storage.history(uid)
        old_status = await billing.account_status(uid)
        safety.sessions.arm_text(uid)
        help_page = await self.feed_callback(uid, "screen:help")
        self.assert_one_ack(help_page)
        for route, expected_page in (("screen:result_key", "result_key"), ("screen:report_key", "report_key")):
            data = self.find_action(help_page, route)
            calls = await self.feed_callback(uid, data)
            self.assert_one_ack(calls)
            self.assertEqual(shown_caption(calls), safety.COPY["en"][expected_page])
            self.assertEqual(self.find_action(calls, "screen:help"), "screen:help")
        self.assertFalse(safety.sessions.text_pending(uid))
        self.assertEqual(await storage.history(uid), old_history)
        self.assertEqual(await billing.account_status(uid), old_status)

    async def test_result_guidance_does_not_render_in_group_or_foreign_chat(self):
        for route in ("screen:result_key", "screen:file_report_key"):
            for options in ({"chat_id": routing.GROUP}, {"chat_id": routing.BOB},
                            {"inaccessible": True}, {"inline": True}):
                with self.subTest(route=route, options=options):
                    self.assert_one_ack(await self.feed_callback(routing.ALICE, route, **options), only=True)


class EraseCancellation(unittest.TestCase):
    def test_cancel_only_revokes_own_pending_request_and_old_token_stays_stale(self):
        sessions = safety.Sessions(clock=lambda: 0.1)
        alice = sessions.request_erase(111)
        bob = sessions.request_erase(222)
        self.assertTrue(sessions.bind_erase(111, alice, 10))
        self.assertTrue(sessions.bind_erase(222, bob, 20))

        sessions.cancel_erase(111)
        sessions.cancel_erase(111)  # idempotent
        self.assertFalse(sessions.consume_erase(111, 10, alice))
        self.assertTrue(sessions.consume_erase(222, 20, bob))

        replacement = sessions.request_erase(111)
        self.assertNotEqual(alice, replacement)
        self.assertTrue(sessions.bind_erase(111, replacement, 30))
        self.assertFalse(sessions.consume_erase(111, 10, alice))
        self.assertTrue(sessions.consume_erase(111, 30, replacement))
