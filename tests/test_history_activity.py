"""Calendar activity data and Telegram view using only retained history, offline."""
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import AsyncMock, patch

import consent
import history_export
import safety_center
import storage
from test_night_routing import ALICE, BOB, GROUP, TARGET, DispatcherFixture, actions


NOW = datetime(2027, 1, 1, 0, 0, 5, tzinfo=timezone.utc).timestamp()
FIRST_7 = datetime(2026, 12, 26, tzinfo=timezone.utc).timestamp()
FIRST_30 = datetime(2026, 12, 3, tzinfo=timezone.utc).timestamp()


class ActivityDataTests(DispatcherFixture):
    async def insert(self, rows):
        async with storage._db() as db:
            await db.executemany("INSERT INTO checks(user_id,target,verdict,created) VALUES(?,?,?,?)", rows)

    async def test_boundary_windows_unknown_dates_and_own_records(self):
        await self.insert([
            (ALICE, "private-outside.example", "safe", FIRST_30 - 0.1),
            (ALICE, "private-older.example", "warning", FIRST_30),
            (ALICE, "private-older.example", "legacy", FIRST_7 - 0.1),
            (ALICE, "private-name.example", "safe", FIRST_7),
            (ALICE, "private-name.example", "danger", NOW - 6),
            (ALICE, "private-name.example", "warning", NOW),
            (ALICE, "private-name.example", None, NOW - 5),
            (ALICE, "private-future.example", "danger", NOW + 0.1),
            (ALICE, "private-undated.example", "danger", None),
            (ALICE, "private-undated.example", "danger", "unknown"),
            (ALICE, "private-invalid.example", "danger", float("inf")),
            (BOB, "other-account.example", "danger", NOW),
        ])
        with patch.object(storage, "_rows", new=AsyncMock(wraps=storage._rows)) as query:
            week = await storage.history_activity(ALICE, 7, now=NOW)
            sql = query.await_args.args[0].lower()
            self.assertNotIn("target", sql)
            self.assertNotIn("select *", sql)
        month = await storage.history_activity(ALICE, 30, now=NOW)
        self.assertEqual(list(week["daily"]), [(datetime(2026, 12, 26) + timedelta(days=i)).date().isoformat()
                                                for i in range(7)])
        self.assertEqual((week["start"], week["end"]), ("2026-12-26", "2027-01-01"))
        self.assertEqual(week["totals"], {"safe": 1, "danger": 1, "warning": 1, "unknown": 1})
        self.assertEqual(week["daily"]["2026-12-26"], 1)
        self.assertEqual(week["daily"]["2026-12-31"], 1)
        self.assertEqual(week["daily"]["2027-01-01"], 2)
        self.assertEqual(month["start"], "2026-12-03")
        self.assertEqual(len(month["daily"]), 30)
        self.assertEqual(month["totals"], {"safe": 1, "danger": 1, "warning": 2, "unknown": 2})
        self.assertEqual(month["daily"]["2026-12-03"], 1)
        self.assertEqual(month["daily"]["2026-12-25"], 1)
        self.assertEqual(sum(month["daily"].values()), sum(month["totals"].values()))
        encoded = json.dumps(month)
        self.assertNotIn(str(ALICE), encoded)
        self.assertNotIn("private", encoded)
        self.assertNotIn("other-account", encoded)
        for days in (0, 14, True, 30.0, "7"):
            with self.assertRaises(ValueError):
                await storage.history_activity(ALICE, days, now=NOW)
        with self.assertRaises(ValueError):
            await storage.history_activity(ALICE, 7, now=float("nan"))

    async def test_retention_before_filter_and_real_erase(self):
        await self.insert([
            *((ALICE, "old.example", "danger", NOW) for _ in range(6)),
            *((BOB, "foreign.example", "safe", NOW) for _ in range(15)),
            *((ALICE, "outside.example", "safe", FIRST_30 - 1) for _ in range(storage.HISTORY_LIMIT - 8)),
            *((ALICE, "recent.example", "warning", NOW) for _ in range(8)),
        ])
        before = await storage.history_activity(ALICE, 30, now=NOW)
        self.assertEqual(before["totals"], {"warning": 8, "safe": 0, "danger": 0, "unknown": 0})
        self.assertEqual(before["daily"]["2027-01-01"], 8)
        await storage.clear_history(ALICE)
        self.assertEqual(sum((await storage.history_activity(ALICE, 30, now=NOW))["daily"].values()), 0)
        self.assertEqual((await storage.history_activity(BOB, 7, now=NOW))["totals"]["safe"], 15)

    async def test_negative_epoch_boundary_uses_calendar_floor(self):
        await self.insert([(ALICE, "dated.example", "safe", -1.0),
                           (ALICE, "dated.example", "warning", -86400.1)])
        result = await storage.history_activity(ALICE, 7, now=0)
        self.assertEqual(result["daily"]["1969-12-31"], 1)
        self.assertEqual(result["daily"]["1969-12-30"], 1)
        self.assertEqual(result["daily"]["1970-01-01"], 0)


class ActivityPresentationTests(unittest.TestCase):
    def test_caption_bound_and_locales(self):
        # Distinct dates/counts, 23 earlier days, and all four outcomes.
        first = datetime(2026, 12, 3)
        daily = {(first + timedelta(days=i)).date().isoformat(): (3 if i < 29 else 13)
                 for i in range(30)}
        data = {"days": 30, "start": "2026-12-03", "end": "2027-01-01",
                "totals": {"safe": 60, "danger": 10, "warning": 20, "unknown": 10}, "daily": daily}
        for lang, c in history_export._ACTIVITY_COPY.items():
            with self.subTest(lang=lang):
                caption = history_export._activity_caption(data, lang)
                labels = safety_center.COPY[lang]["export_verdicts"]
                self.assertIn(c["title"], caption)
                self.assertIn(c["note"].format(limit=storage.HISTORY_LIMIT), caption)
                self.assertIn(c["caution"], caption)
                self.assertIn(f"{c['older']}: 69", caption)
                self.assertIn(f"{labels['warning']}: <b>20</b>", caption)
                self.assertIn(f"{labels['unknown']}: <b>10</b>", caption)
                self.assertIn("2026-12-03 — 2027-01-01 · UTC", caption)
                self.assertIn("01.01  13 ━━━━━━━━", caption)
                self.assertEqual(caption.count("<code>"), 7)
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)


class ActivityRouteTests(DispatcherFixture):
    async def test_discoverable_activity_switch_replacement_and_back(self):
        first = await self.feed_callback(ALICE, "history")
        self.assertIn(history_export.ACTIVITY_CALLBACK, set().union(*(actions(c) for c in first)))
        await storage.add_check(ALICE, "mine.example", "warning")
        await storage.add_check(BOB, "other.example", "danger")
        for callback, days in zip(history_export.ACTIVITY_CALLBACKS, (7, 30)):
            with patch.object(storage, "history", new=AsyncMock(side_effect=AssertionError)):
                calls = await self.feed_callback(ALICE, callback)
            self.assert_one_ack(calls)
            candidates = [m for m in calls if getattr(m, "__api_method__", None) in ("editMessageMedia", "sendPhoto")]
            self.assertEqual(len(candidates), 1)
            screen = candidates[0]
            caption = (screen.media.caption if screen.__api_method__ == "editMessageMedia" else screen.caption)
            self.assertIn("My activity", caption)
            self.assertIn("Saved records in this period: <b>1</b>", caption)
            self.assertNotIn("mine.example", caption)
            self.assertNotIn("other.example", caption)
            self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
            download = history_export.ACTIVITY_EXPORT_CALLBACKS[0 if days == 7 else 1]
            all_actions = set(history_export.ACTIVITY_CALLBACKS) | {"history", download}
            self.assertEqual(actions(screen), all_actions)
            active = next(button for row in screen.reply_markup.inline_keyboard for button in row
                          if button.callback_data == callback)
            self.assertEqual(active.text, f"● {days} days")
        back = await self.feed_callback(ALICE, "history")
        self.assertIn(history_export.ACTIVITY_CALLBACK, set().union(*(actions(c) for c in back)))

    async def test_foreign_unverified_and_unconsented_get_no_data(self):
        with patch.object(storage, "history_activity", new=AsyncMock(side_effect=AssertionError)) as read:
            for callback in history_export.ACTIVITY_CALLBACKS:
                for uid, mode in ((ALICE, {"chat_id": BOB}), (ALICE, {"chat_id": GROUP}),
                                  (ALICE, {"inline": True}), (ALICE, {"inaccessible": True}), (TARGET, {})):
                    await self.feed_callback(uid, callback, **mode)
            await consent.record_decision(ALICE, False)
            for callback in history_export.ACTIVITY_CALLBACKS:
                await self.feed_callback(ALICE, callback)
            read.assert_not_awaited()
