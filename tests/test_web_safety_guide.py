"""Static localized data shared by the Telegram and Mini App safety centers."""
import json
import unittest

import safety_center as safety
from texts import TEXTS


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


class WebSafetyGuide(unittest.TestCase):
    def test_same_stable_plain_text_schema_in_all_four_locales(self):
        for lang in TEXTS:
            c = safety.COPY[lang]
            with self.subTest(lang=lang):
                guide = safety.web_guide(lang)
                self.assertEqual(set(guide), {"triage", "plans", "checkup", "articles", "labels"})
                self.assertEqual(set(guide["triage"]), {"title", "body", "choices", "unsure"})
                self.assertEqual([choice["id"] for choice in guide["triage"]["choices"]],
                                 [*safety.TOPICS, "unsure"])
                self.assertEqual(set(guide["triage"]["unsure"]), {"title", "body", "order"})
                self.assertEqual(guide["triage"]["unsure"]["order"], ["payment", "device", "account", "link"])
                self.assertEqual(set(guide["plans"]), set(safety.TOPICS))
                for topic, plan in guide["plans"].items():
                    self.assertEqual(set(plan), {"title", "urgent", "steps"})
                    self.assertEqual(plan["title"], c["topics"][topic]["title"])
                    self.assertEqual(plan["urgent"], c["topics"][topic]["intro"])
                    self.assertEqual(plan["steps"], [{"title": title, "detail": detail}
                                                    for title, detail in c["topics"][topic]["steps"]])
                self.assertEqual(set(guide["checkup"]), {"title", "intro", "steps", "done"})
                self.assertEqual(len(guide["checkup"]["steps"]), 6)
                self.assertEqual(guide["checkup"]["intro"], c["web_checkup_intro"])
                self.assertEqual(guide["triage"]["body"], c["web_triage_body"])
                self.assertNotEqual(guide["checkup"]["intro"], c["telegram_checkup"]["intro"])
                self.assertEqual(set(guide["articles"]), {"results", "files", "evidence", "data"})
                for article in (*guide["articles"].values(), guide["triage"]["unsure"]):
                    self.assertTrue(article["title"] and article["body"])
                self.assertEqual(set(guide["labels"]), {"now", "followup", "progress", "incident_done", "reset", "back"})
                self.assertIn("3", guide["labels"]["progress"].format(count=3, total=6))
                for visible in strings(guide):
                    self.assertNotRegex(visible, r"</?[a-zA-Z][^>]*>")
                self.assertEqual(json.loads(json.dumps(guide, ensure_ascii=False)), guide)

    def test_returned_nested_values_are_fresh_without_mutating_localized_copy(self):
        first = safety.web_guide("ru")
        first["plans"]["link"]["steps"][0]["detail"] = "modified"
        first["triage"]["choices"].clear()
        first["articles"]["data"]["body"] = "modified"
        first["checkup"]["steps"].pop()
        second = safety.web_guide("ru")
        self.assertNotIn("modified", list(strings(second)))
        self.assertEqual(len(second["triage"]["choices"]), 5)
        self.assertEqual(len(second["checkup"]["steps"]), 6)
        self.assertEqual(second["plans"]["link"]["steps"][0]["detail"], safety.COPY["ru"]["topics"]["link"]["steps"][0][1])
