"""Private, stateless first-response guidance and backwards-compatible checklist routes."""
from html import escape
import unittest

import billing
from tests import test_night_routing as routing
from texts import TEXTS
import safety_center as safety
import storage


class IncidentTriagePresentation(unittest.TestCase):
    def test_choice_and_unsure_pages_use_the_same_four_plans(self):
        for lang in TEXTS:
            with self.subTest(lang=lang):
                labels = safety.COPY[lang]["triage_labels"]
                expected = {f"safety:incident:{topic}:0" for topic in safety.TOPICS}
                self.assertEqual(set(labels), set(safety.TOPICS) | {"unsure"})
                for page in ("safety", "triage_unsure"):
                    asset, caption, rows = safety.screen(page, lang)
                    choices = {action for row in rows[:-1] for _, action in row}
                    self.assertEqual(asset, "safety")
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertEqual(choices, expected | ({"screen:triage_unsure"} if page == "safety" else set()))
                    self.assertEqual(len(rows), 6 if page == "safety" else 5)
                    self.assertEqual([action for _, action in rows[-1]], [
                        "screen:protection" if page == "safety" else "screen:safety", "screen:menu",
                    ])
                    for row in rows[:-1]:
                        label, action = row[0]
                        self.assertLessEqual(len(action.encode("utf-8")), 64)
                        key = "unsure" if action == "screen:triage_unsure" else safety.parse_incident(action)[0]
                        self.assertEqual(label, labels[key])
                _, _, unsure_rows = safety.screen("triage_unsure", lang)
                self.assertEqual([safety.parse_incident(row[0][1])[0] for row in unsure_rows[:-1]],
                                 ["payment", "device", "account", "link"])

    def test_urgent_advice_precedes_checklist_and_never_disappears_when_marked(self):
        for lang in TEXTS:
            copy = safety.COPY[lang]
            for topic in safety.TOPICS:
                plan = copy["topics"][topic]
                for mask in range(1 << len(plan["steps"])):
                    with self.subTest(lang=lang, topic=topic, mask=mask):
                        _, caption, rows = safety.incident(lang, topic, mask)
                        self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                        self.assertLess(caption.index(copy["triage_now"]), caption.index(escape(plan["intro"])))
                        self.assertLess(caption.index(escape(plan["intro"])), caption.index(copy["triage_followup"]))
                        self.assertLess(caption.index(copy["triage_followup"]),
                                        caption.index(copy["progress"].format(count=mask.bit_count(), total=len(plan["steps"]))))
                        self.assertEqual([action for _, action in rows[-1]], ["screen:safety", "screen:menu"])
                        # The original bit values and toggle contract are still used by Telegram
                        # keyboards saved before the refreshed triage screen was introduced.
                        for bit, row in enumerate(rows[:len(plan["steps"])]):
                            self.assertEqual(safety.parse_incident(row[0][1]), (topic, mask ^ (1 << bit)))


def shown_caption(calls):
    for call in reversed(calls):
        if call.__api_method__ == "editMessageMedia":
            return call.media.caption
        if call.__api_method__ == "sendPhoto":
            return call.caption
    raise AssertionError("Incident response page was not shown in Telegram")


class IncidentTriageRouting(routing.DispatcherFixture):
    async def test_triage_choices_and_checklists_dont_acquire_scan_slots_or_save_results(self):
        uid = routing.ALICE
        old_history = await storage.history(uid)
        old_status = await billing.account_status(uid)
        safety.sessions.arm_text(uid)

        entry = await self.feed_callback(uid, "screen:safety")
        self.assert_one_ack(entry)
        self.assertEqual(shown_caption(entry), safety.COPY["en"]["safety"])
        unsure = await self.feed_callback(uid, self.find_action(entry, "screen:triage_unsure"))
        self.assert_one_ack(unsure)
        self.assertEqual(shown_caption(unsure), safety.COPY["en"]["triage_unsure"])
        for topic in safety.TOPICS:
            route = self.find_action(unsure, f"safety:incident:{topic}:0")
            plan = await self.feed_callback(uid, route)
            self.assert_one_ack(plan)
            self.assertEqual(shown_caption(plan), safety.incident("en", topic, 0)[1])
            mark = await self.feed_callback(uid, self.find_action(plan, f"safety:incident:{topic}:1"))
            self.assert_one_ack(mark)
            self.assertEqual(shown_caption(mark), safety.incident("en", topic, 1)[1])
            back = await self.feed_callback(uid, self.find_action(mark, "screen:safety"))
            self.assert_one_ack(back)
            self.assertEqual(shown_caption(back), safety.COPY["en"]["safety"])

        # Guidance is free to read, does not consume scan quota or log a result,
        # and any old text-scanning prompt is disarmed by the navigation.
        self.assertFalse(safety.sessions.text_pending(uid))
        self.assertEqual(await storage.history(uid), old_history)
        self.assertEqual(await billing.account_status(uid), old_status)

    async def test_triage_is_inaccessible_outside_the_actors_personal_chat(self):
        uid = routing.ALICE
        for kwargs in ({"chat_id": routing.GROUP}, {"chat_id": routing.BOB},
                       {"inline": True}, {"inaccessible": True}):
            for callback in ("screen:triage_unsure", "safety:incident:payment:0"):
                with self.subTest(callback=callback, kwargs=kwargs):
                    calls = await self.feed_callback(uid, callback, **kwargs)
                    self.assert_one_ack(calls, only=True)
