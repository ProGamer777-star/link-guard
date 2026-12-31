"""Optional Telegram protection checklist: six user-controlled, stateless marks."""
from html import escape
import unittest

import billing
import main
import safety_center as safety
import storage
from tests import test_night_routing as routing
from tests.test_incident_triage import shown_caption
from texts import TEXTS


START = "safety:checkup:telegram:0"


class TelegramCheckupPresentation(unittest.TestCase):
    def test_checkup_is_optional_from_guide_and_keeps_all_existing_lessons(self):
        for lang, t in TEXTS.items():
            with self.subTest(lang=lang):
                _, _, guide = main.screen("guide", lang)
                buttons = {button.callback_data: button.text for row in guide.inline_keyboard for button in row}
                self.assertEqual(buttons[START], safety.COPY[lang]["btn_telegram_checkup"])
                self.assertTrue(all(f"guide:{i}" in buttons for i in range(len(t["guides"]))))
                for page in ("menu", "protection", "safety", "settings"):
                    _, _, markup = main.screen(page, lang)
                    self.assertNotIn(START, {button.callback_data for row in markup.inline_keyboard for button in row})

    def test_all_64_checkup_states_in_every_locale_fit_telegram(self):
        for lang in TEXTS:
            c = safety.COPY[lang]
            item = c["telegram_checkup"]
            steps = item["steps"]
            self.assertEqual(len(steps), 6)
            self.assertEqual(safety.TELEGRAM_CHECKUP, "telegram")
            self.assertNotIn(safety.TELEGRAM_CHECKUP, safety.TOPICS)
            for mask in range(64):
                with self.subTest(lang=lang, mask=mask):
                    picture, caption, rows = safety.incident(lang, safety.TELEGRAM_CHECKUP, mask)
                    self.assertEqual(picture, "guide")
                    self.assertTrue((main.ASSETS / lang / f"{picture}.jpg").is_file())
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertIn(escape(item["intro"]), caption)
                    self.assertIn(c["progress"].format(count=mask.bit_count(), total=6), caption)
                    self.assertEqual(item["done"] in caption, mask == 63)
                    self.assertEqual(len(rows), 7 + bool(mask))
                    for i, (title, detail) in enumerate(steps):
                        checked = bool(mask & (1 << i))
                        label, callback = rows[i][0]
                        self.assertEqual(escape(detail) in caption, not checked)
                        self.assertEqual(label, f"{'☑' if checked else '☐'} {i + 1}. {title}")
                        self.assertLessEqual(len(callback.encode("utf-8")), 64)
                        self.assertEqual(safety.parse_incident(callback), ("telegram", mask ^ (1 << i)))
                    if mask:
                        self.assertEqual(rows[-2][0], (c["btn_reset"], START))
                    self.assertEqual([action for _, action in rows[-1]], ["screen:guide", "screen:menu"])

    def test_checkup_mask_and_route_are_distinct_from_incidents_and_erasure(self):
        for data in ("safety:checkup:telegram:64", "safety:checkup:telegram:0:1",
                     "safety:checkup:telegram:-1", "safety:checkup:telegram:١", "safety:checkup:telegram:",
                     "safety:checkup:telegram:000", "safety:checkup:device:0",
                     "safety:incident:telegram:0", "safety:incident:device:16",
                     "safety:erase:yes:0", "unknown:checkup:telegram:0"):
            self.assertIsNone(safety.parse_incident(data), data)
        self.assertEqual(safety.parse_incident(START), ("telegram", 0))
        self.assertEqual(safety.parse_incident("safety:checkup:telegram:63"), ("telegram", 63))
        self.assertEqual(safety.parse_incident("safety:incident:device:15"), ("device", 15))
        with self.assertRaises(ValueError):
            safety.incident("ru", "telegram", 64)


class TelegramCheckupRouting(routing.DispatcherFixture):
    async def test_complete_reopen_reset_and_return_without_scanning_or_storing_settings(self):
        uid = routing.ALICE
        old_history = await storage.history(uid)
        old_status = await billing.account_status(uid)
        safety.sessions.arm_text(uid)

        page = await self.feed_callback(uid, "screen:guide")
        self.assert_one_ack(page)
        checklist = await self.feed_callback(uid, self.find_action(page, START))
        self.assert_one_ack(checklist)
        mask = 0
        for bit in range(6):
            mask |= 1 << bit
            # These are complete callback IDs, not prefixes: ':1' must not
            # accidentally select ':16' from an unordered set of buttons.
            action = f"safety:checkup:telegram:{mask}"
            self.assertIn(action, set().union(*(routing.actions(method) for method in checklist)))
            checklist = await self.feed_callback(uid, action)
            self.assert_one_ack(checklist)
            self.assertEqual(shown_caption(checklist), safety.incident("en", "telegram", mask)[1])
        self.assertIn(safety.COPY["en"]["telegram_checkup"]["done"], shown_caption(checklist))
        reopened = await self.feed_callback(uid, self.find_action(checklist, "safety:checkup:telegram:62"))
        self.assert_one_ack(reopened)
        self.assertIn(safety.COPY["en"]["telegram_checkup"]["steps"][0][1], shown_caption(reopened))
        reset = await self.feed_callback(uid, self.find_action(reopened, START))
        self.assert_one_ack(reset)
        self.assertEqual(shown_caption(reset), safety.incident("en", "telegram", 0)[1])
        guide = await self.feed_callback(uid, self.find_action(reset, "screen:guide"))
        self.assert_one_ack(guide)
        self.assertEqual(self.find_action(guide, START), START)

        self.assertFalse(safety.sessions.text_pending(uid))
        self.assertEqual(await storage.history(uid), old_history)
        self.assertEqual(await billing.account_status(uid), old_status)

    async def test_no_access_in_group_foreign_inaccessible_or_inline_context(self):
        uid = routing.ALICE
        for kwargs in ({"chat_id": routing.GROUP}, {"chat_id": routing.BOB},
                       {"inaccessible": True}, {"inline": True}):
            for callback in (START, "safety:checkup:telegram:63"):
                with self.subTest(callback=callback, kwargs=kwargs):
                    calls = await self.feed_callback(uid, callback, **kwargs)
                    self.assert_one_ack(calls, only=True)
