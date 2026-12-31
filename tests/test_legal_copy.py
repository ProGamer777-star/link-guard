from html.parser import HTMLParser
import os
import unittest
from unittest.mock import patch

from texts import legal


class LegalCopyTests(unittest.TestCase):
    def test_documents_and_lengths(self):
        class Formatting(HTMLParser):
            def handle_starttag(self, name, attrs):
                if name != "b" or attrs:
                    raise AssertionError((name, attrs))

        with patch.dict(os.environ, {"LEGAL_CONTACT": "&" * 150, "LEGAL_OPERATOR_NAME": "<" * 150}):
            for locale in ("ru", "en", "uk", "es"):
                for kind, count in (("terms", 2), ("privacy", 3)):
                    with self.subTest(lang=locale, kind=kind):
                        result = legal.pages(kind, locale)
                        self.assertEqual(len(result), count)
                        self.assertIn(legal.VERSION, result[0])
                        self.assertIn("/paysupport", result[0])
                        for page in result:
                            Formatting().feed(page)
                            self.assertLess(len(page.encode("utf-16-le")) // 2, 3800)
                        text = " ".join(result)
                        for detail in (("00:00 UTC", "Premium", "Telegram Stars", "24") if kind == "terms"
                                       else ("Railway", "VirusTotal", "SHA-256", "RDAP", "100", "JSON")):
                            self.assertIn(detail, text)

    def test_locale_and_contact(self):
        with patch.dict(os.environ, {"LEGAL_OPERATOR_NAME": "A < B", "LEGAL_CONTACT": "", "SUPPORT_CONTACT": "@help"}):
            pages = legal.pages("privacy", "en-GB")
            self.assertIn("A &lt; B", pages[0])
            self.assertIn("Contact: @help", pages[0])
            self.assertEqual(pages, legal.pages("privacy", "en"))
            self.assertEqual(legal.pages("terms", "unknown"), legal.pages("terms", "ru"))
        with patch.dict(os.environ, {"LEGAL_OPERATOR_NAME": "", "LEGAL_CONTACT": "@privacy", "SUPPORT_CONTACT": "@old"}):
            first = legal.pages("terms", "en")[0]
            self.assertNotIn("Operator:", first)
            self.assertNotIn("@old", first)
            self.assertIn("Contact: @privacy", first)

    def test_unknown_documents_are_not_paths(self):
        for kind in ("", "TERMS.md", "../README.md"):
            with self.assertRaises(KeyError):
                legal.pages(kind, "en")


if __name__ == "__main__":
    unittest.main()
