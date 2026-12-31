"""Opt-in browser checks for the standalone Safety Center.

ANTISCAM_CHROMIUM=/path/to/chromium python -m unittest -v tests.test_web_safety_view
The renderer is evaluated against local fixture data; all browser network requests
are blocked, and no Telegram or Railway service is contacted.
"""
import os
from pathlib import Path
import unittest

import safety_center


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("ANTISCAM_CHROMIUM"), "opt-in local Chromium renderer checks")
class SafetyViewBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ["ANTISCAM_CHROMIUM"],
                                             args=["--no-sandbox", "--disable-dev-shm-usage"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce",
                                            offline=True)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(4500)
        self.errors = []
        self.requests = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("request", lambda request: self.requests.append(request.url))
        self.page.route("**/*", lambda route: route.abort())
        self.page.set_content("""
<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body {margin:0;padding:12px;background:#101a16;color:#f1f5ee;font:16px system-ui}
#slot {max-width:740px;margin:0 auto;border:1px solid #314139;padding:12px;box-sizing:border-box}</style>
<div id="outside">Unrelated application content</div><div id="slot"></div>
""")
        self.page.add_script_tag(path=str(ROOT / "web/safety-view.js"))

    def tearDown(self):
        self.ctx.close()
        self.assertEqual(self.errors, [])
        self.assertEqual(self.requests, [])

    def mount(self, lang, guide=None):
        data = safety_center.web_guide(lang) if guide is None else guide
        self.page.evaluate("""([guide,language]) => {
            window.fixtureCleanup = window.AntiScamSafety.mount(document.querySelector('#slot'), guide, {language});
        }""", [data, lang])
        return data

    def active_panel(self):
        return self.page.locator("#slot [role=tabpanel]:not([hidden])")

    def test_mobile_widths_and_native_tab_keyboard_behavior_in_every_locale(self):
        for lang in ("ru", "en", "uk", "es"):
            for width in (320, 390, 760, 1440):
                with self.subTest(lang=lang, width=width):
                    self.page.set_viewport_size({"width": width, "height": 820})
                    self.mount(lang)
                    tabs = self.page.locator("#slot [role=tab]")
                    self.assertEqual(tabs.count(), 3)
                    for index in range(3):
                        tabs.nth(index).click()
                        self.assertEqual(tabs.nth(index).get_attribute("aria-selected"), "true")
                        self.assertEqual(self.active_panel().count(), 1)
                        self.assertTrue(self.page.locator(".safety-guide").evaluate("""root => {
                            const rect = root.getBoundingClientRect();
                            return root.scrollWidth <= root.clientWidth + 2 && [...root.querySelectorAll('button')]
                                .filter(b => b.getClientRects().length)
                                .every(b => b.getBoundingClientRect().left >= rect.left - 1
                                     && b.getBoundingClientRect().right <= rect.right + 1
                                     && b.getBoundingClientRect().height >= 43);
                        }"""))
                    tabs.first.focus()
                    self.page.keyboard.press("ArrowRight")
                    self.assertEqual(tabs.nth(1).get_attribute("aria-selected"), "true")
                    self.assertTrue(tabs.nth(1).evaluate("n => n === document.activeElement"))
                    self.page.keyboard.press("End")
                    self.assertEqual(tabs.nth(2).get_attribute("aria-selected"), "true")
                    self.page.keyboard.press("Home")
                    self.assertEqual(tabs.first.get_attribute("aria-selected"), "true")

    def test_incident_unsure_plan_progress_reset_and_back(self):
        guide = self.mount("ru")
        panel = self.active_panel()
        self.assertEqual(panel.locator("h3").text_content(), guide["triage"]["title"])
        panel.get_by_role("button", name=guide["triage"]["choices"][-1]["label"]).click()
        self.assertEqual(panel.locator("h3").text_content(), guide["triage"]["unsure"]["title"])
        choices = {item["id"]: item["label"] for item in guide["triage"]["choices"]}
        panel.get_by_role("button", name=choices["payment"]).click()
        self.assertEqual(panel.locator("h3").text_content(), guide["plans"]["payment"]["title"])
        self.assertIn(guide["plans"]["payment"]["urgent"], panel.locator(".sg-urgent").inner_text())
        self.assertTrue(panel.locator("h3").evaluate("n => n === document.activeElement"))
        checks = panel.locator("input[type=checkbox]")
        checks.first.check()
        self.assertEqual(panel.locator("progress").evaluate("n => n.value"), 1)
        self.assertFalse(panel.locator(".sg-detail").first.is_visible())
        panel.locator(".sg-back").click()
        payment = panel.get_by_role("button", name=choices["payment"])
        self.assertEqual(payment.locator(".sg-choice-progress").text_content(),
                         guide["labels"]["progress"].format(count=1, total=4))
        payment.click()
        self.assertTrue(checks.first.is_checked())
        tabs = self.page.locator("#slot [role=tab]")
        tabs.nth(1).click()
        tabs.first.click()
        self.assertTrue(checks.first.is_checked())
        for index in range(1, checks.count()):
            checks.nth(index).check()
        self.assertTrue(panel.locator(".sg-done").is_visible())
        self.assertEqual(panel.locator(".sg-done").text_content(), guide["labels"]["incident_done"])
        checks.first.uncheck()
        self.assertTrue(panel.locator(".sg-detail").first.is_visible())
        self.assertFalse(panel.locator(".sg-done").is_visible())
        panel.locator(".sg-reset").click()
        self.assertEqual(panel.locator("progress").evaluate("n => n.value"), 0)
        self.assertTrue(panel.locator(".sg-reset").is_disabled())
        panel.locator(".sg-back").click()
        self.assertEqual(panel.locator("h3").text_content(), guide["triage"]["unsure"]["title"])
        panel.locator(".sg-back").click()
        self.assertEqual(panel.locator("h3").text_content(), guide["triage"]["title"])

    def test_checkup_completion_and_all_articles(self):
        guide = self.mount("es")
        tabs = self.page.locator("#slot [role=tab]")
        tabs.nth(1).click()
        panel = self.active_panel()
        self.assertEqual(panel.locator("h3").text_content(), guide["checkup"]["title"])
        checks = panel.locator("input[type=checkbox]")
        self.assertEqual(checks.count(), 6)
        for index in range(checks.count()):
            checks.nth(index).check()
        self.assertEqual(panel.locator(".sg-done").text_content(), guide["checkup"]["done"])
        self.assertTrue(panel.locator(".sg-done").is_visible())
        panel.locator(".sg-reset").click()
        self.assertEqual(panel.locator("progress").evaluate("n => n.value"), 0)
        tabs.nth(2).click()
        for content in guide["articles"].values():
            panel.get_by_role("button", name=content["title"]).click()
            self.assertEqual(panel.locator("h3").text_content(), content["title"])
            self.assertIn(content["body"].split("\n\n")[0], panel.locator(".sg-article").inner_text())
            self.assertEqual(panel.locator("a").count(), 0)
            panel.locator(".sg-back").click()

    def test_guide_text_is_literal_and_cleanup_is_scoped_to_its_own_mount(self):
        guide = safety_center.web_guide("en")
        guide["triage"]["title"] = "<em data-fixture>Literal title</em>"
        self.mount("en", guide)
        self.assertEqual(self.active_panel().locator("h3").text_content(), guide["triage"]["title"])
        self.assertEqual(self.page.locator("#slot em[data-fixture]").count(), 0)

        self.page.evaluate("window.oldFixtureCleanup = window.fixtureCleanup")
        new = self.mount("uk")
        self.page.evaluate("window.oldFixtureCleanup()")
        self.assertEqual(self.active_panel().locator("h3").text_content(), new["triage"]["title"])
        self.page.evaluate("window.fixtureCleanup()")
        self.assertEqual(self.page.locator("#slot").evaluate("n => n.children.length"), 0)
        self.assertEqual(self.page.locator("#outside").text_content(), "Unrelated application content")

    def test_invalid_guide_shows_local_fallback_without_interacting_with_other_dom(self):
        self.mount("ru", {"not": "a guide"})
        self.assertEqual(self.page.locator("#slot .sg-error").text_content(), "Инструкции пока недоступны.")
        self.assertEqual(self.page.locator("#slot button").count(), 0)
        self.assertEqual(self.page.locator("#outside").text_content(), "Unrelated application content")
