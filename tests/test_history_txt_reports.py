"""TXT reports: formatting, data minimisation and end-to-end offline routing."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import history_export as export
import safety_center
import storage
from test_night_routing import ALICE, BOB, GROUP, TARGET, DispatcherFixture, actions


class ReportFormatTests(unittest.TestCase):
    def test_log_separates_outcomes_and_defangs_locations(self):
        rows = [
            ("https://name:hidden-key@sample.org/private?q=private-token", "warning", 1_767_268_800),
            ("Report Feb.pdf", "safe", 0), ("invoice.zip", "unknown", float("nan")),
            ("https://[2001:db8::4]/private", "danger", 0),
            ("https://пример.рф/private", "safe", 0),
            ("C:\\User\\person\\private-file.pdf", "old/private-status", None),
            ("not a filename\nprivate line", "warning", None),
        ]
        for lang in ("ru", "en", "es", "uk"):
            with self.subTest(lang=lang):
                result = export.make_report(rows, lang).decode("utf-8")
                labels = safety_center.COPY[lang]["export_verdicts"]
                for v, n in {"safe": 2, "danger": 1, "warning": 2, "unknown": 2}.items():
                    self.assertIn(f"{labels[v]}: {n}\n", result)
                self.assertIn("2026-01-01 12:00:00", result)
                self.assertIn("1970-01-01 00:00:00", result)
                self.assertIn(f"—  |  {labels['unknown']}  |  invoice[.]zip", result)
                self.assertIn("sample[.]org", result)
                self.assertIn("2001[:]db8[:][:]4", result)
                self.assertIn("xn--e1afmkfd[.]xn--p1ai", result)
                self.assertIn("Report Feb.pdf", result)
                self.assertIn(export._REPORT_COPY[lang]["caution"], result)
                self.assertLess(result.index("sample[.]org"), result.index("Report Feb.pdf"))
                for omitted in ("hidden-key", "private-token", "private-file", "private-status",
                                "private line", "https:", "sample.org", "invoice.zip", "2001:db8"):
                    self.assertNotIn(omitted, result)

    def test_bounded_input_and_empty_reports(self):
        def many():
            for index in range(storage.HISTORY_LIMIT):
                yield f"item{index}.example", "safe", 0
            raise AssertionError("Read more than the maximum history size")

        log = export.make_report(many(), "en").decode()
        self.assertIn(f"Records included: {storage.HISTORY_LIMIT} (", log)
        self.assertIn(f"item{storage.HISTORY_LIMIT - 1}[.]example", log)
        for lang in ("ru", "en", "es", "uk"):
            for document in (export.make_report([], lang), export.make_summary({}, lang)):
                self.assertIn(export._REPORT_COPY[lang]["empty"], document.decode())
                for label in safety_center.COPY[lang]["export_verdicts"].values():
                    self.assertIn(f"{label}: 0\n", document.decode())


class PrivateReportRoutes(DispatcherFixture):
    async def test_real_dispatcher_switches_between_all_formats(self):
        await storage.add_check(BOB, "other-account.example", "danger")
        await storage.add_check(ALICE, "https://mine.example/private", "warning")
        await storage.add_check(ALICE, "Sample report.pdf", "legacy")
        downloads = []
        for callback, filename in ((export.EXPORT_CALLBACK, "antiscam-history.json"),
                                   (export.REPORT_CALLBACK, "antiscam-history.txt"),
                                   (export.SUMMARY_CALLBACK, "antiscam-summary.txt")):
            if callback == export.SUMMARY_CALLBACK:
                # The summary's separate aggregate query must never fetch names.
                with patch.object(storage, "history", new=AsyncMock(side_effect=AssertionError)):
                    calls = await self.feed_callback(ALICE, callback)
            else:
                calls = await self.feed_callback(ALICE, callback)
            self.assert_one_ack(calls)
            docs = [c for c in calls if c.__api_method__ == "sendDocument"]
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0].chat_id, ALICE)
            self.assertEqual(docs[0].document.filename, filename)
            downloads.append(docs[0].document.data.decode())
            expected = {export.EXPORT_CALLBACK, export.REPORT_CALLBACK, export.SUMMARY_CALLBACK} - {callback}
            self.assertTrue(expected.issubset(actions(docs[0])))
            self.assertNotIn("other-account", downloads[-1])
        structured, report, summary = downloads
        self.assertEqual(json.loads(structured)["record_count"], 2)
        self.assertIn("mine[.]example", report)
        self.assertIn("Sample report.pdf", report)
        for value in ("mine", "example", "Sample report", str(ALICE), str(BOB), "UTC"):
            self.assertNotIn(value, summary)
        self.assertNotRegex(summary, r"\b\d{4}-\d{2}-\d{2}\b")
        self.assertIn("No data: 1", summary)

    async def test_summary_is_scoped_to_latest_saved_records(self):
        async with storage._db() as db:
            await db.executemany("INSERT INTO checks(user_id,target,verdict,created) VALUES(?,?,?,?)",
                                 [(ALICE, "old.example", "danger", 0),
                                  *[(ALICE, "mine.example", "warning", 1)] * (storage.HISTORY_LIMIT - 2),
                                  (ALICE, "recent.example", None, 2), (ALICE, "final.example", "legacy", 3),
                                  (BOB, "another.example", "safe", 4)])
        self.assertEqual(await storage.history_verdict_counts(ALICE),
                         {"warning": storage.HISTORY_LIMIT - 2, "unknown": 2})
        self.assertEqual(await storage.history_verdict_counts(BOB), {"safe": 1})
        await storage.clear_history(ALICE)
        self.assertEqual(await storage.history_verdict_counts(ALICE), {})

    async def test_foreign_group_inline_and_unverified_get_no_document(self):
        with patch.object(storage, "history", new=AsyncMock(side_effect=AssertionError)), \
                patch.object(storage, "history_verdict_counts", new=AsyncMock(side_effect=AssertionError)):
            for callback in (export.REPORT_CALLBACK, export.SUMMARY_CALLBACK):
                for uid, mode in ((ALICE, {"chat_id": BOB}), (ALICE, {"chat_id": GROUP}),
                                  (ALICE, {"inline": True}), (TARGET, {})):
                    with self.subTest(callback=callback, user=uid, mode=mode):
                        calls = await self.feed_callback(uid, callback, **mode)
                        self.assertFalse(any(c.__api_method__ == "sendDocument" for c in calls))
