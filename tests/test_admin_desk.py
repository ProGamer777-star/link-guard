"""Owner work queue and grouped panel; private, synthetic Telegram/SQLite only."""
from datetime import datetime, timezone
from unittest.mock import patch

import admin
import admin_overview
import storage
import support_tickets
from test_night_routing import ALICE, DELEGATE, GROUP, OWNER, DispatcherFixture, actions

NOW = 1770000000


class AdminDeskTests(DispatcherFixture):
    @staticmethod
    def screen(calls):
        return next(method for method in calls if method.__api_method__ == "sendMessage")

    async def test_triage_counts_boundary_latest_reply_and_private_texts(self):
        async with storage._db() as db:
            await db.executemany("INSERT INTO support_tickets(id,nonce,user_id,lang,body,created,status) "
                                 "VALUES(?,?,?,'ru','Тайное обращение',?,?)", [
                (1, "s1", ALICE, NOW - 86400, "open"),
                (2, "s2", ALICE, NOW - 86399, "open"),
                (3, "s3", ALICE, NOW - 90000, "closed"),
                (4, "s4", ALICE, NOW - 91000, "open"),
                (5, "s5", ALICE, NOW - 92000, "open"),
                (6, "s6", ALICE, NOW - 93000, "open"),
            ])
            await db.executemany("INSERT INTO support_replies(ticket_id,nonce,body,created,delivery_state) "
                                 "VALUES(?,?,'Тайный ответ',?,?)", [
                (4, "r1", NOW - 400, "failed"), (4, "r2", NOW - 300, "sent"),
                (5, "r3", NOW - 200, "failed"), (6, "r4", NOW - 100, "unknown"),
            ])
            await db.executemany("INSERT INTO premium_reviews(user_id,rating,body,text_state,revision,updated_at) "
                                 "VALUES(?,4,'Тайный отзыв',?,'rev',?)", [
                (ALICE, "pending", NOW), (DELEGATE, "visible", NOW), (OWNER, "hidden", NOW),
            ])
        with patch.object(admin_overview, "time") as clock:
            clock.time.return_value = NOW
            snapshot = await admin_overview.inbox(OWNER)
            self.assertEqual(snapshot, admin_overview.OwnerInbox(NOW, 5, 2, 1, 1, 1))
            self.assertEqual(snapshot, await admin_overview.inbox(OWNER))
            calls = await self.feed_callback(OWNER, "admin:inbox")
        self.assert_one_ack(calls)
        screen = self.screen(calls)
        for label in ("Ждут ответа: <b>2", "сутки или дольше: <b>1", "последний ответ: <b>1",
                      "Всего открыто: 5", "Текстов на модерации: <b>1"):
            self.assertIn(label, screen.text)
        self.assertNotIn("Новых задач нет", screen.text)
        for detail in (str(ALICE), "Тайный ответ", "Тайное обращение", "Тайный отзыв"):
            self.assertNotIn(detail, screen.text)
        for link in ("support:owner_waiting:0", "reviews:modlist:pending:0", "support:owner_open:0"):
            self.assertIn(link, actions(screen))
            follow = await self.feed_callback(OWNER, link)
            self.assert_one_ack(follow)
            self.assertTrue(self.screen(follow).text.strip())

    async def test_inbox_followups_use_the_same_waiting_clock_as_list(self):
        async with storage._db() as db:
            await db.executemany("INSERT INTO support_tickets(id,nonce,user_id,lang,body,created,status) "
                                 "VALUES(?,?,?,'ru','Текст обращения',?,?)", [
                (1, "s1", ALICE, NOW - 90000, "open"),
                (2, "s2", ALICE, NOW - 100000, "open"),
                (3, "s3", ALICE, NOW - 120000, "open"),
                (4, "s4", ALICE, NOW - 120000, "open"),
                (5, "s5", ALICE, NOW - 130000, "closed"),
            ])
            await db.executemany("INSERT INTO support_followups(id,nonce,ticket_id,body,created,notify_owner_id) "
                                 "VALUES(?,?,?,'Новые детали',?,?)", [
                (1, "f1", 2, NOW - 86400, OWNER), (2, "f2", 2, NOW - 20, OWNER),
                (3, "f3", 3, NOW - 90000, OWNER), (4, "f4", 3, NOW - 10, OWNER),
                (5, "f5", 4, NOW - 80000, OWNER),
            ])
            await db.executemany("INSERT INTO support_replies(ticket_id,nonce,body,created,delivery_state,answered_through) "
                                 "VALUES(?,?,'Ответ',?,'sent',?)", [
                (2, "r1", NOW - 90000, 0), (3, "r2", NOW - 80000, 3), (4, "r3", NOW - 70000, 5),
            ])
        with patch.object(admin_overview, "time") as clock:
            clock.time.return_value = NOW
            snapshot = await admin_overview.inbox(OWNER)
        self.assertEqual(snapshot, admin_overview.OwnerInbox(NOW, 4, 3, 2, 0, 0))
        waiting, more = await support_tickets._list_for(OWNER, 0, owner=True, waiting_only=True)
        self.assertEqual([row[0] for row in waiting], [1, 2, 3])
        self.assertEqual([row[2] for row in waiting], [NOW - 90000, NOW - 86400, NOW - 10])
        self.assertFalse(more)

    async def test_owner_home_sections_and_navigation_cancel_previous_input(self):
        home = self.screen(await self.feed_callback(OWNER, "admin"))
        for section in ("admin:inbox", "admin:section:premium", "admin:section:news"):
            self.assertIn(section, actions(home))
            await self.feed_callback(OWNER, "admin:grant")
            self.assertIn(OWNER, admin.state)
            calls = await self.feed_callback(OWNER, section)
            self.assert_one_ack(calls)
            screen = self.screen(calls)
            self.assertIn("admin", actions(screen))
            self.assertNotIn(OWNER, admin.state)
            if section.endswith("premium"):
                self.assertTrue({"admin:payments", "admin:grant"} <= actions(screen))
            elif section.endswith("news"):
                self.assertTrue({"admin:broadcast", "campaigns:home"} <= actions(screen))
            else:
                self.assertIn("Новых задач нет.", screen.text)
                self.assertNotIn("Не доставлен", screen.text)
        # Existing stats/payment routes must also abandon privileged text drafts.
        for view in ("admin:stats", "admin:payments"):
            await self.feed_callback(OWNER, "admin:grant")
            await self.feed_callback(OWNER, view)
            self.assertNotIn(OWNER, admin.state)

    async def test_sections_and_aggregate_are_owner_private_only(self):
        with patch.object(storage, "_db", side_effect=AssertionError("non-owner queried admin inbox")):
            for uid in (DELEGATE, ALICE):
                with self.assertRaises(PermissionError):
                    await admin_overview.inbox(uid)
        for uid, chat in ((ALICE, ALICE), (DELEGATE, DELEGATE), (OWNER, GROUP), (OWNER, ALICE)):
            for view in ("admin:inbox", "admin:section:news", "admin:section:premium", "admin:week"):
                calls = await self.feed_callback(uid, view, chat_id=chat)
                self.assertFalse(any(("Очередь владельца" in (getattr(method, "text", "") or "")
                                      or "Последние 7 дней" in (getattr(method, "text", "") or ""))
                                     or actions(method) & {"support:owner_open:0", "admin:broadcast", "admin:payments"}
                                     for method in calls))

    async def test_week_utc_real_paid_receipts_and_no_historical_guessing(self):
        # Cross month/year, exact midnight and sub-millisecond boundary.
        today = datetime(2026, 1, 3, 0, 0, tzinfo=timezone.utc).timestamp()
        first = datetime(2025, 12, 28, 0, 0, tzinfo=timezone.utc).timestamp()
        current = today + 3600
        async with storage._db() as db:
            await db.executemany("INSERT INTO usage (user_id,day,n) VALUES (?,?,?)", [
                (ALICE, "2025-12-27", 42),
                (ALICE, "2026-01-02", 4), (DELEGATE, "2026-01-02", 3),
                (ALICE, "2026-01-03", 2), (DELEGATE, "2026-01-03", 3),
                (OWNER, "2026-01-03", 0), (OWNER, "2026-01-04", 5),
            ])
            await db.executemany("INSERT INTO payments(charge_id,user_id,stars,created,refunded,kind) VALUES (?,?,?,?,?,?)", [
                ("TEST-outside", ALICE, 100, first - 0.0001, 0, "prepaid"),
                ("TEST-start", ALICE, 10, first, 0, "legacy"),
                ("TEST-last-old-day", ALICE, 20, today - 0.0001, 0, "prepaid"),
                ("TEST-next-day", ALICE, 30, today, 0, "prepaid"),
                ("TEST-at-snapshot", ALICE, 40, current, 0, "legacy"),
                ("TEST-future", ALICE, 90, current + 0.0001, 0, "prepaid"),
                ("TEST-refunded", ALICE, 100, today, 1, "prepaid"),
                ("TEST-unknown-kind", ALICE, 100, today, 0, "manual"),
                ("TEST-zero", OWNER, 0, today, 0, "legacy"),
                ("   ", OWNER, 100, today, 0, "prepaid"),
            ])
            await db.execute("INSERT INTO premium_unverified_payments "
                             "(charge_id,user_id,currency,stars,payload,created) VALUES "
                             "('TEST-unverified',?,'XTR',777,'TEST-payload',?)", (OWNER, today))
            # Historical check records must not masquerade as exact usage.
            await db.execute("INSERT INTO checks(user_id,target,verdict,created) VALUES (?,?,?,?)",
                             (ALICE, "PRIVATE-HISTORY", "ok", first + 3600))
        with patch.object(admin_overview, "time") as clock:
            clock.time.return_value = current
            snapshot = await admin_overview.last_week(OWNER)
            self.assertEqual(snapshot.days, (
                admin_overview.DayOverview("2025-12-28", None, None, 1, 10),
                admin_overview.DayOverview("2025-12-29", None, None, 0, 0),
                admin_overview.DayOverview("2025-12-30", None, None, 0, 0),
                admin_overview.DayOverview("2025-12-31", None, None, 0, 0),
                admin_overview.DayOverview("2026-01-01", None, None, 0, 0),
                admin_overview.DayOverview("2026-01-02", 7, 2, 1, 20),
                admin_overview.DayOverview("2026-01-03", 5, 2, 2, 70),
            ))
            home = self.screen(await self.feed_callback(OWNER, "admin"))
            self.assertIn("admin:week", actions(home))
            await self.feed_callback(OWNER, "admin:grant")
            self.assertIn(OWNER, admin.state)
            calls = await self.feed_callback(OWNER, "admin:week")
            self.assertNotIn(OWNER, admin.state)
        self.assert_one_ack(calls)
        screen = self.screen(calls)
        self.assertIn("28.12 · — / — · 1 / 10", screen.text)
        self.assertIn("03.01 · 5 / 2 · 2 / 70", screen.text)
        self.assertIn("нет, а не 0", screen.text)
        self.assertIn("Платежей за период: <b>4</b>", screen.text)
        self.assertIn("<b>100</b> ⭐", screen.text)
        self.assertNotIn(str(ALICE), screen.text)
        self.assertNotIn("TEST-", screen.text)
        self.assertNotIn("PRIVATE-HISTORY", screen.text)
        self.assertEqual(actions(screen), {"admin:week", "admin:stats", "admin"})

    async def test_week_empty_usage_and_query_budget(self):
        with patch.object(admin_overview, "time") as clock:
            clock.time.return_value = NOW
            snapshot = await admin_overview.last_week(OWNER)
            self.assertEqual(len(snapshot.days), 7)
            self.assertEqual((snapshot.days[-1].checks, snapshot.days[-1].active_users), (0, 0))
            self.assertTrue(all(row.checks is None and row.active_users is None for row in snapshot.days[:-1]))
            self.assertTrue(all(row.purchases == row.stars == 0 for row in snapshot.days))
            with patch.object(admin_overview, "_WEEK_PAYMENT_BUDGET", 1), patch.object(admin_overview, "_WEEK_PAYMENT_STEP", 1):
                limited = await admin_overview.last_week(OWNER)
            self.assertTrue(all(row.purchases is None and row.stars is None for row in limited.days))
            self.assertEqual(limited.days[-1].checks, 0)
            self.assertIn("нет полного среза", admin_overview.format_week(limited))
            self.assertEqual(snapshot, await admin_overview.last_week(OWNER))

    async def test_week_non_owner_denied_before_any_db_query(self):
        with patch.object(storage, "_db", side_effect=AssertionError("non-owner queried admin week")):
            for uid in (DELEGATE, ALICE):
                with self.assertRaises(PermissionError):
                    await admin_overview.last_week(uid)
        self.assertNotIn("admin:week", actions(self.screen(await self.feed_callback(DELEGATE, "admin"))))
        for uid, chat in ((ALICE, ALICE), (DELEGATE, DELEGATE), (OWNER, GROUP), (OWNER, ALICE)):
            calls = await self.feed_callback(uid, "admin:week", chat_id=chat)
            self.assertFalse(any("Последние 7 дней" in (getattr(method, "text", "") or "")
                                 for method in calls))
