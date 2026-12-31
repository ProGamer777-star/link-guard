"""Typed history migration, retention and exact-source labels; offline data only."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import history_export
import storage


ALICE = 18400001
BOB = 18400002
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc).timestamp()


class KindStorageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="antiscam-kind-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "kind.db"
        change = patch.object(storage, "DB_PATH", self.path)
        change.start()
        self.addCleanup(change.stop)

    async def test_old_schema_migrates_twice_without_guessing_or_changing_records(self):
        legacy = [
            (1, ALICE, "sample.zip", "safe", NOW - 12),
            (2, BOB, "private-other.example", "danger", NOW - 10),
            (3, ALICE, "QR tg://login", "warning", NOW - 8),
            (4, ALICE, "https://example.test/hidden?private=1", "warning", NOW - 3),
        ]
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE checks (id INTEGER PRIMARY KEY,user_id INTEGER,"
                       "target TEXT,verdict TEXT,created REAL)")
            db.executemany("INSERT INTO checks VALUES(?,?,?,?,?)", legacy)
        await storage.init()
        await storage.init()
        with sqlite3.connect(self.path) as db:
            columns = list(db.execute("PRAGMA table_info(checks)"))
            kind = next(column for column in columns if column[1] == "kind")
            self.assertEqual((kind[2], kind[3], kind[4]), ("TEXT", 0, None))
            self.assertEqual([row[:-1] for row in db.execute("SELECT * FROM checks ORDER BY id")], legacy)
            self.assertTrue(all(row[0] is None for row in db.execute("SELECT kind FROM checks")))
        counts, old_rows = await storage.history(ALICE, limit=storage.HISTORY_LIMIT)
        typed = await storage.history_with_kind(ALICE)
        self.assertEqual(counts, {"safe": 1, "warning": 2})
        self.assertEqual([row[:3] for row in typed], old_rows)
        self.assertTrue(all(row[3] is None for row in typed))
        old_export, _, _ = history_export.make_export(old_rows, "en", NOW)
        self.assertTrue(all("kind" not in check for check in json.loads(old_export)["checks"]))
        self.assertEqual(await storage.history_with_kind(BOB),
                         [("private-other.example", "danger", NOW - 10, None)])

    async def test_exact_type_for_same_target_and_invalid_input_is_not_written(self):
        await storage.init()
        for kind in ("link", "file"):
            await storage.add_check(ALICE, "sample.zip", "warning", kind=kind)
        await storage.add_check(ALICE, "QR", "warning", kind="qr")
        await storage.add_check(ALICE, "legacy-looking.test", "safe")
        await storage.add_check(BOB, "other.test", "danger", kind="link")
        before = await storage.history_with_kind(ALICE)
        self.assertEqual([(t, k) for t, _, _, k in before], [
            ("legacy-looking.test", None), ("QR", "qr"), ("sample.zip", "file"), ("sample.zip", "link"),
        ])
        for invalid in ("text", "LINK", "unknown", "", False, [], {"kind": "file"}):
            with self.subTest(kind=invalid), self.assertRaises(ValueError):
                await storage.add_check(ALICE, "invalid.example", "warning", kind=invalid)
        self.assertEqual(await storage.history_with_kind(ALICE), before)
        self.assertEqual(await storage.history_with_kind(ALICE, 2), before[:2])
        self.assertEqual(await storage.history_with_kind(ALICE, 0), [])
        for limit in (-1, 2.0, False):
            with self.assertRaises(ValueError):
                await storage.history_with_kind(ALICE, limit)

    async def test_kind_aggregation_is_exact_and_retention_applies_before_period(self):
        await storage.init()
        async with storage._db() as db:
            # Old IDs include valid dates, but must be excluded by retention.
            await db.executemany("INSERT INTO checks(user_id,target,verdict,created,kind) VALUES(?,?,?,?,?)", [
                *((ALICE, "pruned-kind.test", "danger", NOW, "link") for _ in range(6)),
                *((ALICE, "outside-period.test", "safe", NOW - 31 * 86400, "link")
                  for _ in range(storage.HISTORY_LIMIT - 7)),
                (ALICE, "same.zip", "warning", NOW - 3, "link"),
                (ALICE, "same.zip", "safe", NOW - 2, "file"),
                (ALICE, "QR", "warning", NOW - 1, "qr"),
                (ALICE, "old.example", "legacy", NOW, None),
                (ALICE, "imported.example", "warning", NOW, "bad-imported-value"),
                (ALICE, "undated.example", "danger", None, "file"),
                (ALICE, "future.example", "danger", NOW + 1, "qr"),
                (BOB, "other-account.example", "danger", NOW, "file"),
            ])
        result = await storage.history_activity(ALICE, 30, now=NOW)
        self.assertEqual(result["kind_totals"], {"link": 1, "file": 1, "qr": 1, "unknown": 2})
        self.assertEqual(sum(result["kind_totals"].values()), sum(result["totals"].values()))
        self.assertEqual(sum(result["kind_totals"].values()), sum(result["daily"].values()))
        self.assertNotIn("imported.example", json.dumps(result))
        self.assertEqual((await storage.history_activity(BOB, 30, now=NOW))["kind_totals"]["file"], 1)
        typed = await storage.history_with_kind(ALICE, 500)
        self.assertEqual(len(typed), storage.HISTORY_LIMIT)
        self.assertFalse(any(row[0] == "other-account.example" or row[0] == "pruned-kind.test" for row in typed))
        self.assertIsNone(next(row[3] for row in typed if row[0] == "imported.example"))
        await storage.clear_history(ALICE)
        self.assertEqual(await storage.history_with_kind(ALICE), [])
        self.assertFalse(any((await storage.history_activity(ALICE, 7, now=NOW))["kind_totals"].values()))
        self.assertEqual(len(await storage.history_with_kind(BOB)), 1)


class KindActivityCopyTests(unittest.TestCase):
    def test_activity_type_counts_and_unknown_are_localized_without_exceeding_caption(self):
        start = datetime(2026, 12, 2)
        daily = {(start + timedelta(days=i)).date().isoformat(): (3 if i < 29 else 13)
                 for i in range(30)}
        data = {"days": 30, "start": "2026-12-02", "end": "2026-12-31",
                "totals": {"safe": 60, "warning": 20, "danger": 10, "unknown": 10},
                "daily": daily, "kind_totals": {"link": 30, "file": 40, "qr": 15, "unknown": 15}}
        for lang, labels in history_export._ACTIVITY_COPY.items():
            with self.subTest(lang=lang):
                caption = history_export._activity_caption(data, lang)
                self.assertIn(f"<b>{labels['kinds']}</b>", caption)
                self.assertIn(f"{labels['link']}: 30", caption)
                self.assertIn(f"{labels['file']}: 40", caption)
                self.assertIn(f"{labels['qr']}: 15", caption)
                self.assertIn(f"{labels['unknown']}: 15", caption)
                self.assertIn(labels["kind_note"], caption)
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
