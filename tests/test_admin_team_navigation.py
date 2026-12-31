"""Owner-only team list, existing role workflow routes, and stable ID pagination.

All rows here are fixtures in a temporary SQLite database; no role confirmations
or external services are used by these tests.
"""
from datetime import datetime, timezone
from unittest.mock import patch

import admin
import admin_overview
import admin_roles
import storage
from test_night_routing import ALICE, DELEGATE, GROUP, OWNER, DispatcherFixture, actions

BASE = 700000000
NOW = datetime(2026, 12, 31, 12, 20, 1, tzinfo=timezone.utc).timestamp()


class OwnerTeamTests(DispatcherFixture):
    @staticmethod
    def screen(calls):
        return next(method for method in calls if method.__api_method__ == "sendMessage")

    async def fixtures(self):
        async with storage._db() as db:
            # Keep the fixture's legitimate DELEGATE; extra roles are direct DB
            # test rows, not actions via any grant API.
            await db.executemany("INSERT INTO delegated_admins(user_id,granted_by,granted_at,username_at_grant,generation) "
                                 "VALUES(?,?,?,?,?)", [
                (BASE+i, OWNER, NOW-i, "old_name" if i%2 else None, "PRIVATE-GENERATION") for i in range(1, 13)
            ])
            await db.executemany("INSERT INTO delegated_admins(user_id,granted_by,granted_at,username_at_grant,generation) "
                                 "VALUES(?,?,?,?,?)", [
                (BASE+13, OWNER+1, NOW, "foreign_name", "PRIVATE-GENERATION"),
                (2**52, OWNER, NOW, "invalid_large_id", "PRIVATE-GENERATION"),
                (-1, OWNER, NOW, "invalid_negative_id", "PRIVATE-GENERATION"),
                (OWNER, OWNER, NOW, "owner_db_row", "PRIVATE-GENERATION"),
            ])

    async def test_id_keyset_pages_visible_grants_only_and_utc_date(self):
        await self.fixtures()
        first = await admin_overview.team_page(OWNER)
        ids = lambda page: [entry.user_id for entry in page.entries]
        self.assertEqual(ids(first), [DELEGATE, *range(BASE+1, BASE+6)])
        self.assertIsNone(first.previous)
        self.assertEqual(first.following, BASE+5)
        first_text = admin_overview.format_team_page(first)
        self.assertIn("31.12.2026 12:20:00 UTC", first_text)
        self.assertIn("@old_name (при выдаче)", first_text)
        self.assertIn("Имя при выдаче не записано", first_text)
        for hidden in ("foreign_name", "invalid_large_id", "invalid_negative_id", "owner_db_row", "PRIVATE-GENERATION"):
            self.assertNotIn(hidden, first_text)
            self.assertNotIn(hidden, repr(first))
        second = await admin_overview.team_page(OWNER, "n", first.following)
        self.assertEqual(ids(second), list(range(BASE+6, BASE+12)))
        self.assertEqual(second.previous, BASE+6)
        self.assertEqual(second.following, BASE+11)
        third = await admin_overview.team_page(OWNER, "n", second.following)
        self.assertEqual(ids(third), [BASE+12])
        self.assertIsNone(third.following)
        self.assertEqual(ids(await admin_overview.team_page(OWNER, "p", third.previous)), ids(second))
        # A newly recorded smaller ID must not shift a later keyset page.
        async with storage._db() as db:
            await db.execute("INSERT INTO delegated_admins(user_id,granted_by,granted_at,username_at_grant,generation) "
                             "VALUES(?,?,?,?,?)", (BASE-1, OWNER, NOW, "new_row", "PRIVATE-GENERATION"))
        self.assertEqual(ids(await admin_overview.team_page(OWNER, "n", first.following)), ids(second))
        expected_count = 1 + 12 + 1
        self.assertEqual((await admin_overview.owner(OWNER)).active_delegates, expected_count)

    async def test_owner_dispatch_scope_existing_actions_and_legacy_navigation(self):
        await self.fixtures()
        with patch.object(admin_roles, "grant_role", side_effect=AssertionError("unexpected grant")), \
             patch.object(admin_roles, "revoke_role", side_effect=AssertionError("unexpected revoke")):
            calls = await self.feed_callback(OWNER, "admin:roles")
            self.assert_one_ack(calls)
            screen = self.screen(calls)
            buttons = actions(screen)
            self.assertIn("admin:roles:cursor:n:" + str(BASE+5), buttons)
            self.assertTrue({"admin:roles:grant", "admin:roles:revoke", "admin:roles:status"} <= buttons)
            self.assertIn("Только владелец", screen.text)
            self.assertIn("общая статистика", screen.text)
            self.assertIn("Имя при выдаче", screen.text)
            self.assertNotIn(str(OWNER), screen.text)
            self.assertNotIn("PRIVATE-GENERATION", screen.text)
            next_screen = self.screen(await self.feed_callback(OWNER, "admin:roles:cursor:n:" + str(BASE+5)))
            self.assertIn("admin:roles:cursor:p:" + str(BASE+6), actions(next_screen))
            self.assertIn(str(BASE+6), next_screen.text)
            legacy = self.screen(await self.feed_callback(OWNER, "admin:roles:page:2"))
            self.assertIn("старые номера страниц заменены", legacy.text)
            self.assertIn("admin:roles:cursor:n:" + str(BASE+5), actions(legacy))
            # Existing draft entry remains available, but don't submit a target
            # and never click any grant/revoke confirmation.
            await self.feed_callback(OWNER, "admin:roles:status")
            self.assertEqual(admin.state[OWNER]["step"], "role_status")
            await self.feed_callback(OWNER, "admin:roles")
            self.assertNotIn(OWNER, admin.state)

    async def test_cursor_validation_permission_and_no_budget_partial_page(self):
        with patch.object(storage, "_db", side_effect=AssertionError("non-owner team query")):
            for uid in (DELEGATE, ALICE):
                with self.assertRaises(PermissionError):
                    await admin_overview.team_page(uid)
        for cursor in (0, -1, 2**52, 1.0, False):
            with self.assertRaises(ValueError):
                await admin_overview.team_page(OWNER, "n", cursor)
        for uid, chat in ((ALICE, ALICE), (DELEGATE, DELEGATE), (OWNER, GROUP), (OWNER, ALICE)):
            for route in ("admin:roles", "admin:roles:page:2", "admin:roles:cursor:n:1"):
                calls = await self.feed_callback(uid, route, chat_id=chat)
                self.assertFalse(any("Доступ команды AntiScam" in (getattr(method, "text", "") or "")
                                     for method in calls))
        owner_calls = await self.feed_callback(OWNER, "admin:roles:cursor:n:4503599627370496")
        self.assert_one_ack(owner_calls)
        self.assertFalse(any(method.__api_method__ == "sendMessage" for method in owner_calls))
        with patch.object(admin_overview, "_TEAM_QUERY_STEP", 1), patch.object(admin_overview, "_TEAM_QUERY_BUDGET", 1):
            limited = await admin_overview.team_page(OWNER)
        self.assertFalse(limited.complete)
        self.assertEqual(limited.entries, ())
        self.assertIn("Не удалось получить полный срез", admin_overview.format_team_page(limited))
        self.assertTrue((await admin_overview.team_page(OWNER)).complete)
