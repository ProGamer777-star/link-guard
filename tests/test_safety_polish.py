"""Public help and incident response behavior in the isolated Telegram UI."""
import unittest
from html import escape

from tests import test_night_routing as routing
from texts import TEXTS
import safety_center as safety


class ChecklistPresentation(unittest.TestCase):
    def test_only_unchecked_advice_is_expanded_and_every_step_is_reversible(self):
        for lang in TEXTS:
            c = safety.COPY[lang]
            self.assertEqual(set(c["topics"]), set(safety.TOPICS))
            for topic, item in c["topics"].items():
                steps = item["steps"]
                all_done = (1 << len(steps)) - 1
                for mask in range(all_done + 1):
                    with self.subTest(lang=lang, topic=topic, mask=mask):
                        _, caption, rows = safety.incident(lang, topic, mask)
                        self.assertIn(c["progress"].format(count=mask.bit_count(), total=len(steps)), caption)
                        self.assertEqual(c["steps_done"] in caption, mask == all_done)
                        for i, (title, detail) in enumerate(steps):
                            checked = bool(mask & (1 << i))
                            self.assertEqual(escape(detail) in caption, not checked)
                            label, callback = rows[i][0]
                            self.assertEqual(label, f"{'☑' if checked else '☐'} {i + 1}. {title}")
                            self.assertEqual(safety.parse_incident(callback), (topic, mask ^ (1 << i)))

    def test_report_guide_keeps_the_entry_screen_as_its_back_destination(self):
        for lang in TEXTS:
            for origin in ("file", "help"):
                with self.subTest(lang=lang, origin=origin):
                    _, intro, rows = safety.screen(origin, lang)
                    route = rows[0][0][1].removeprefix("screen:")
                    if origin == "file":
                        self.assertEqual(intro, TEXTS[lang]["file"])
                    self.assertIn(route, safety.SCREEN_NAMES)
                    asset, caption, links = safety.screen(route, lang)
                    self.assertEqual(asset, "guide")
                    self.assertIn("SHA-256", caption)
                    self.assertEqual(caption, safety.COPY[lang]["report_key"])
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertEqual([url for _, url in links[-1]], [f"screen:{origin}", "screen:menu"])

    def test_legacy_and_new_routes_reject_invalid_masks(self):
        for topic in safety.TOPICS:
            for bad in ("-1", "16", "١", "", "000"):
                self.assertIsNone(safety.parse_incident(f"safety:incident:{topic}:{bad}"))
        self.assertIsNone(safety.parse_incident("safety:incident:unknown:0"))


class SafetyGuidanceRouting(routing.DispatcherFixture):
    async def test_real_private_callbacks_show_guide_and_mark_or_restore_a_step(self):
        uid = routing.ALICE
        for origin in ("help", "file"):
            first = await self.feed_callback(uid, f"screen:{origin}")
            self.assert_one_ack(first)
            target = self.find_action(first, "screen:file_report_key" if origin == "file" else "screen:report_key")
            guide = await self.feed_callback(uid, target)
            self.assert_one_ack(guide)
            self.assertEqual(self.find_action(guide, f"screen:{origin}"), f"screen:{origin}")
            self.assertTrue(any("SHA-256" in str(getattr(req, "media", "")) for req in guide))
        intro = await self.feed_callback(uid, "screen:safety")
        plan = self.find_action(intro, "safety:incident:link:0")
        checklist = await self.feed_callback(uid, plan)
        self.assert_one_ack(checklist)
        checked = await self.feed_callback(uid, self.find_action(checklist, "safety:incident:link:1"))
        self.assert_one_ack(checked)
        self.assertTrue(any("☑ 1." in str(getattr(req, "reply_markup", "")) for req in checked))
        restored = await self.feed_callback(uid, self.find_action(checked, "safety:incident:link:0"))
        self.assert_one_ack(restored)
        self.assertTrue(any("☐ 1." in str(getattr(req, "reply_markup", "")) for req in restored))

    async def test_guides_are_private_and_do_not_start_a_text_scan(self):
        for event in ("screen:report_key", "screen:file_report_key", "safety:incident:link:1"):
            for chat in (routing.GROUP, routing.BOB):
                with self.subTest(event=event, chat=chat):
                    self.assert_one_ack(await self.feed_callback(routing.ALICE, event, chat_id=chat), only=True)
        self.assertFalse(safety.sessions.text_pending(routing.ALICE))
