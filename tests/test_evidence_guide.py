"""Private evidence-preservation advice; there is no evidence submission workflow."""
import unittest

import billing
import main
import safety_center as safety
import storage
from tests import test_night_routing as routing
from tests.test_incident_triage import shown_caption
from texts import TEXTS


class EvidenceGuidePresentation(unittest.TestCase):
    def test_evidence_choice_shares_help_row_without_adding_a_menu_or_form(self):
        for lang in TEXTS:
            c = safety.COPY[lang]
            with self.subTest(lang=lang):
                _, _, help_markup = main.screen("help", lang)
                matching = [
                    row for row in help_markup.inline_keyboard
                    if any(button.callback_data == "screen:evidence_guide" for button in row)
                ]
                self.assertEqual(len(matching), 1)
                self.assertEqual([b.callback_data for b in matching[0]], ["screen:safety", "screen:evidence_guide"])
                self.assertEqual(matching[0][1].text, c["btn_evidence_guide"])
                asset, caption, rows = safety.screen("evidence_guide", lang)
                self.assertEqual(asset, "guide")
                self.assertTrue((main.ASSETS / lang / f"{asset}.jpg").is_file())
                self.assertEqual(caption, c["evidence_guide"])
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                self.assertEqual(len(rows), 1)
                self.assertEqual([action for _, action in rows[0]], ["screen:help", "screen:menu"])

    def test_localized_copy_preserves_originals_redacts_only_copies_and_needs_no_upload(self):
        phrases = {
            "ru": ("Не удаляйте переписку", "Перед передачей копии", "Загружать материалы в AntiScam не нужно."),
            "en": ("Don't delete messages", "Before sharing a copy", "You don't need to upload evidence to AntiScam."),
            "uk": ("Не видаляйте листування", "Перед надсиланням копії", "Завантажувати матеріали в AntiScam не потрібно."),
            "es": ("No borres mensajes", "Antes de compartir una copia", "No hace falta subir pruebas a AntiScam."),
        }
        for lang, items in phrases.items():
            for phrase in items:
                self.assertIn(phrase, safety.COPY[lang]["evidence_guide"], (lang, phrase))


class EvidenceGuideRouting(routing.DispatcherFixture):
    async def test_open_and_return_does_not_collect_evidence_or_acquire_a_scan_slot(self):
        uid = routing.ALICE
        old_history = await storage.history(uid)
        old_status = await billing.account_status(uid)
        safety.sessions.arm_text(uid)
        help_page = await self.feed_callback(uid, "screen:help")
        self.assert_one_ack(help_page)
        evidence = await self.feed_callback(uid, self.find_action(help_page, "screen:evidence_guide"))
        self.assert_one_ack(evidence)
        self.assertEqual(shown_caption(evidence), safety.COPY["en"]["evidence_guide"])
        returned = await self.feed_callback(uid, self.find_action(evidence, "screen:help"))
        self.assert_one_ack(returned)
        self.assertEqual(self.find_action(returned, "screen:evidence_guide"), "screen:evidence_guide")
        self.assertFalse(safety.sessions.text_pending(uid))
        self.assertEqual(await storage.history(uid), old_history)
        self.assertEqual(await billing.account_status(uid), old_status)

    async def test_evidence_guide_has_same_private_ownership_gate(self):
        for options in ({"chat_id": routing.GROUP}, {"chat_id": routing.BOB},
                        {"inline": True}, {"inaccessible": True}):
            with self.subTest(options=options):
                calls = await self.feed_callback(routing.ALICE, "screen:evidence_guide", **options)
                self.assert_one_ack(calls, only=True)
