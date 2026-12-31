"""Private period TXT export; all dates and counts derive from retained aggregates."""
from datetime import datetime, timedelta, timezone
import re
import unittest
from unittest.mock import AsyncMock, patch

import billing
import consent
import history_export
import safety_center
import storage
from test_night_routing import ALICE, BOB, GROUP, TARGET, DispatcherFixture


def snapshot(days, *, empty=False):
    start = datetime(2026, 12, 31) - timedelta(days=days - 2)
    daily = {(start + timedelta(days=i)).date().isoformat(): 0 for i in range(days)}
    if not empty:
        daily[next(iter(daily))] = 2
        daily[next(reversed(daily))] = 3
    return {
        "days": days, "start": next(iter(daily)), "end": next(reversed(daily)),
        "daily": daily,
        "totals": {"safe": 0 if empty else 2, "warning": 0 if empty else 1,
                   "danger": 0 if empty else 1, "unknown": 0 if empty else 1},
        "kind_totals": {"link": 0 if empty else 1, "file": 0 if empty else 2,
                        "qr": 0 if empty else 1, "unknown": 0 if empty else 1},
        "raw_target": "https://private.example/token", "user_id": 918273645,
    }


class PeriodFormatTests(unittest.TestCase):
    def test_exact_dates_all_outcomes_and_types_four_languages(self):
        for days in (7, 30):
            data = snapshot(days)
            for lang, labels in history_export._ACTIVITY_COPY.items():
                with self.subTest(days=days, lang=lang):
                    output = history_export.make_activity_export(data, lang).decode("utf-8")
                    self.assertIn(f"{labels[str(days)]} · {data['start']} — {data['end']} · UTC", output)
                    self.assertIn(labels["period_privacy"], output)
                    self.assertIn(labels["note"].format(limit=storage.HISTORY_LIMIT), output)
                    self.assertIn(labels["kind_note"], output)
                    self.assertIn(labels["caution"], output)
                    self.assertIn(f"{labels['records']}: 5", output)
                    verdicts = safety_center.COPY[lang]["export_verdicts"]
                    for verdict, count in data["totals"].items():
                        self.assertIn(f"{verdicts[verdict]}: {count}\n", output)
                    for kind, count in data["kind_totals"].items():
                        self.assertIn(f"{labels[kind]}: {count}\n", output)
                    dated = re.findall(r"^([0-9]{4}-[0-9]{2}-[0-9]{2}): (\d+)$", output, re.MULTILINE)
                    self.assertEqual(dated, [(day, str(n)) for day, n in data["daily"].items()])
                    for forbidden in ("private.example", "https:", "918273645", "<b>", "<code>"):
                        self.assertNotIn(forbidden, output)

    def test_empty_and_mismatched_data_do_not_invent_activity(self):
        data = snapshot(7, empty=True)
        document = history_export.make_activity_export(data, "ru").decode()
        self.assertIn(history_export._ACTIVITY_COPY["ru"]["empty"], document)
        self.assertEqual(len(re.findall(r"^\d{4}-\d{2}-\d{2}: 0$", document, re.MULTILINE)), 7)
        data["totals"]["safe"] = 1
        with self.assertRaises(ValueError):
            history_export.make_activity_export(data, "en")
        data["totals"]["safe"] = "private.example"
        with self.assertRaises(ValueError):
            history_export.make_activity_export(data, "en")
        data["days"] = 31
        with self.assertRaises(ValueError):
            history_export.make_activity_export(data, "en")


class PeriodRoutes(DispatcherFixture):
    async def test_real_private_dispatcher_downloads_both_periods_without_quota_or_names(self):
        await storage.add_check(ALICE, "sensitive-recent.pdf", "danger", kind="file")
        await storage.add_check(ALICE, "legacy-unknown.example", "warning")
        await storage.add_check(BOB, "foreign-name.pdf", "danger", kind="file")
        older = datetime.now(timezone.utc).timestamp() - 12 * 86400
        async with storage._db() as db:
            await db.execute("INSERT INTO checks(user_id,target,verdict,created,kind) VALUES(?,?,?,?,?)",
                             (ALICE, "sensitive-older.example", "safe", older, "link"))
        before = await storage.history_with_kind(ALICE)
        for days, callback in zip((7, 30), history_export.ACTIVITY_EXPORT_CALLBACKS):
            with patch.object(storage, "history", new=AsyncMock(side_effect=AssertionError)), \
                    patch.object(storage, "history_with_kind", new=AsyncMock(side_effect=AssertionError)), \
                    patch.object(storage, "history_verdict_counts", new=AsyncMock(side_effect=AssertionError)), \
                    patch.object(billing, "take_check", new=AsyncMock(side_effect=AssertionError)) as quota:
                calls = await self.feed_callback(ALICE, callback)
                quota.assert_not_awaited()
            self.assert_one_ack(calls)
            docs = [call for call in calls if call.__api_method__ == "sendDocument"]
            self.assertEqual(len(docs), 1)
            doc = docs[0]
            self.assertEqual(doc.chat_id, ALICE)
            self.assertEqual(doc.document.filename, f"antiscam-activity-{days}d.txt")
            output = doc.document.data.decode()
            self.assertIn(f"Saved records in this period: {2 if days == 7 else 3}", output)
            self.assertIn("Files: 1", output)
            self.assertIn("Links: " + ("0" if days == 7 else "1"), output)
            self.assertIn("Not recorded: 1", output)
            self.assertEqual(len(re.findall(r"^\d{4}-\d{2}-\d{2}: \d+$", output, re.MULTILINE)), days)
            for forbidden in ("sensitive-recent", "sensitive-older", "legacy-unknown", "foreign-name",
                              str(ALICE), str(BOB), ".example"):
                self.assertNotIn(forbidden, output)
            self.assertIn(history_export._ACTIVITY_COPY["en"]["period_privacy"], doc.caption)
            self.assertIn(history_export._ACTIVITY_COPY["en"]["note"].format(limit=storage.HISTORY_LIMIT), doc.caption)
            self.assertFalse(any(call.__api_method__ == "deleteMessage" for call in calls))
        self.assertEqual(await storage.history_with_kind(ALICE), before)

    async def test_forbidden_contexts_never_read_activity(self):
        with patch.object(storage, "history_activity", new=AsyncMock(side_effect=AssertionError)) as read:
            for callback in history_export.ACTIVITY_EXPORT_CALLBACKS:
                for uid, mode in ((ALICE, {"chat_id": BOB}), (ALICE, {"chat_id": GROUP}),
                                  (ALICE, {"inline": True}), (ALICE, {"inaccessible": True}), (TARGET, {})):
                    calls = await self.feed_callback(uid, callback, **mode)
                    self.assertFalse(any(call.__api_method__ == "sendDocument" for call in calls))
            await consent.record_decision(ALICE, False)
            for callback in history_export.ACTIVITY_EXPORT_CALLBACKS:
                calls = await self.feed_callback(ALICE, callback)
                self.assertFalse(any(call.__api_method__ == "sendDocument" for call in calls))
            read.assert_not_awaited()
