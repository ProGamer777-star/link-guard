"""Private service diagnostics with synthetic procfs and a real isolated SQLite file."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import admin
import admin_overview
import checker
import consent
import miniapp
import storage
from test_night_routing import ALICE, DELEGATE, GROUP, OWNER, DispatcherFixture, actions

MiB = 1024**2
GiB = 1024**3
NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc).timestamp()


def upload_data(**fields):
    result = dict(enabled=True, busy=False, configured_max_bytes=650*MiB, disk_budget_bytes=768*MiB,
                  available_limit_bytes=500*MiB, disk_free_bytes=700*MiB)
    result.update(fields)
    return result


class ProcTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.proc = self.root / "proc"
        (self.proc / "self").mkdir(parents=True)
        self.mount = self.root / "group mount"
        self.mount.mkdir()

    def put(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def cgroup(self, membership, roots):
        self.put(self.proc / "self/cgroup", membership)
        self.put(self.proc / "self/mountinfo", "".join(
            f"{i} 1 0:42 {root} {str(mount).replace(' ', chr(92)+'040')} rw - {kind} none {options}\n"
            for i, (root, mount, kind, options) in enumerate(roots, start=10)
        ))

    def test_rss_and_peak_only(self):
        self.put(self.proc / "self/status",
                 "Name:\tPRIVATE-NAME\nVmRSS:\t16384 kB\nVmHWM:\t32768 kB\nVmSize: 9999 kB\n")
        self.assertEqual(admin_overview._process_memory(self.proc), (16*MiB, 32*MiB))
        self.put(self.proc / "self/status", "VmRSS: 0 kB\nVmHWM: broken\n")
        self.assertEqual(admin_overview._process_memory(self.proc), (0, None))
        self.assertEqual(admin_overview._process_memory(self.root / "missing"), (None, None))

    def test_cgroup2_hierarchical_visible_limit_and_escaped_mount(self):
        self.cgroup("0::/scope/team/job\n", [("/scope", self.mount, "cgroup2", "rw")])
        self.put(self.mount / "memory.max", str(512*MiB))
        self.put(self.mount / "team/memory.max", str(256*MiB))
        self.put(self.mount / "team/job/memory.max", "max")
        self.put(self.mount / "team/job/memory.current", str(80*MiB))
        self.assertEqual(admin_overview._cgroup_memory(self.proc), (80*MiB, 256*MiB))
        self.put(self.mount / "team/memory.max", "max")
        self.put(self.mount / "memory.max", "max")
        self.assertEqual(admin_overview._cgroup_memory(self.proc), (80*MiB, None))
        # Nonmatching mount roots should not be mistaken for this group's limits.
        self.cgroup("0::/unknown/job\n", [("/scope", self.mount, "cgroup2", "rw")])
        self.assertEqual(admin_overview._cgroup_memory(self.proc), (None, None))

    def test_cgroup1_sentinel_and_hybrid_fallback(self):
        unused = self.root / "unavailable-v2"
        self.cgroup("0::/not-accounted\n4:cpu,memory:/team/work\n", [
            ("/", unused, "cgroup2", "rw"),
            ("/", self.mount, "cgroup", "rw,memory"),
        ])
        self.put(self.mount / "team/work/memory.limit_in_bytes", "9223372036854771712")
        self.put(self.mount / "team/memory.limit_in_bytes", str(GiB))
        self.put(self.mount / "team/work/memory.usage_in_bytes", "0")
        self.assertEqual(admin_overview._cgroup_memory(self.proc), (0, GiB))
        self.put(self.mount / "team/memory.limit_in_bytes", "9223372036854771712")
        self.assertEqual(admin_overview._cgroup_memory(self.proc), (0, None))


class ProviderTests(unittest.TestCase):
    def setUp(self):
        change = patch.object(admin_overview, "_upload_provider", None)
        change.start()
        self.addCleanup(change.stop)

    def test_provider_whitelist_stale_cleanup_and_failures(self):
        def old():
            return upload_data(extra="CONFIDENTIAL-PATH")
        unregister_old = admin_overview.register_upload_status(old)
        snapshot = admin_overview._upload_status()
        self.assertEqual(snapshot.disk_free_bytes, 700*MiB)
        self.assertNotIn("CONFIDENTIAL", repr(snapshot))
        unregister_new = admin_overview.register_upload_status(lambda: upload_data(
            busy=True, available_limit_bytes=650*MiB))
        unregister_old()
        self.assertTrue(admin_overview._upload_status().busy)
        unregister_new()
        self.assertIsNone(admin_overview._upload_status())
        for data in (upload_data(enabled=1), upload_data(available_limit_bytes=651*MiB),
                     upload_data(disk_free_bytes=True), {}):
            admin_overview.register_upload_status(lambda: data)
            self.assertIsNone(admin_overview._upload_status())

        def error():
            raise OSError("PRIVATE-PATH")
        self.addCleanup(admin_overview.register_upload_status(error))
        self.assertIsNone(admin_overview._upload_status())


class ServiceStatusTests(DispatcherFixture):
    @staticmethod
    def screen(calls):
        return next(method for method in calls if method.__api_method__ == "sendMessage")

    async def test_real_readonly_db_and_missing_file_never_created(self):
        self.assertTrue(await admin_overview._is_db_readable())
        absent = Path(storage.DB_PATH).with_name("does-not-exist.db")
        with patch.object(storage, "DB_PATH", absent):
            self.assertFalse(await admin_overview._is_db_readable())
        self.assertFalse(absent.exists())

    async def test_snapshot_and_owner_dispatch_no_private_values(self):
        with patch.object(admin_overview, "_process_memory", return_value=(128*MiB, 256*MiB)), \
             patch.object(admin_overview, "_cgroup_memory", return_value=(450*MiB, GiB)), \
             patch.object(admin_overview, "_upload_provider", None), \
             patch.object(admin_overview, "time") as clock:
            clock.time.return_value = NOW
            snapshot = await admin_overview.service(OWNER)
            self.assertIsNone(snapshot.upload)
            self.assertEqual(snapshot.chat_file_limit, checker.MAX_DOWNLOAD)
            self.assertEqual(snapshot.web_hash_limit, miniapp.HASH_FILE_LIMIT)
            self.assertEqual(snapshot.legal_version, consent.legal.VERSION)
            self.assertTrue(snapshot.db_readable)
            self.assertIn("Состояние загрузчика недоступно.", admin_overview.format_service(snapshot))
            unregister = admin_overview.register_upload_status(lambda: upload_data(
                busy=True, available_limit_bytes=650*MiB, extra="PRIVATE-PATH"))
            try:
                home = self.screen(await self.feed_callback(OWNER, "admin"))
                self.assertIn("admin:service", actions(home))
                await self.feed_callback(OWNER, "admin:grant")
                self.assertIn(OWNER, admin.state)
                calls = await self.feed_callback(OWNER, "admin:service")
            finally:
                unregister()
        screen = self.screen(calls)
        self.assertNotIn(OWNER, admin.state)
        self.assert_one_ack(calls)
        for label in ("Состояние сервиса", "SQLite (чтение схемы): доступно", "128 MiB", "256 MiB",
                      "450 MiB", "1 GiB", "700 MiB", "650 MiB", "Номинальный предел при занятости",
                      "не тариф Railway"):
            self.assertIn(label, screen.text)
        self.assertNotIn("PRIVATE-PATH", screen.text)
        self.assertNotIn(str(OWNER), screen.text)
        self.assertEqual(actions(screen), {"admin:service", "admin"})

    async def test_owner_only_no_db_or_resource_probes_for_other_users(self):
        with patch.object(admin_overview, "_process_memory", side_effect=AssertionError("non-owner resource probe")), \
             patch.object(admin_overview, "_upload_provider", (lambda: self.fail("non-owner upload probe"),)):
            for actor in (DELEGATE, ALICE):
                with self.assertRaises(PermissionError):
                    await admin_overview.service(actor)
            self.assertNotIn("admin:service", actions(self.screen(await self.feed_callback(DELEGATE, "admin"))))
            for uid, chat in ((ALICE, ALICE), (DELEGATE, DELEGATE), (OWNER, GROUP), (OWNER, ALICE)):
                calls = await self.feed_callback(uid, "admin:service", chat_id=chat)
                self.assertFalse(any("Состояние сервиса" in (getattr(method, "text", "") or "")
                                     for method in calls))
