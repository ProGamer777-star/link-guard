"""Offline, deterministic admission checks; no Telegram, load generator, or sockets."""
import asyncio
import unittest

from abuse_guard import AbuseGuard, LaneLimits, Limit


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def guard(self, *, user=None, chat=None, total=None, **options):
        high = Limit(30, 30, 30)
        policy = LaneLimits(user or high, chat or high, total or high)
        return AbuseGuard(limits={"light": policy}, clock=self.clock, **options)

    def visit(self, g, u=1, c=-1, *, kind="light"):
        with g.admit(u, c, kind=kind) as permit:
            return permit

    def test_normal_navigation_and_single_heavy_scan(self):
        g = AbuseGuard(clock=self.clock)
        for _ in range(8):
            with g.admit(12, 12) as light:
                self.assertTrue(light.allowed)
        with g.admit(12, 12) as nav, g.admit(12, 12, kind="heavy") as scan:
            self.assertTrue(nav.allowed and scan.allowed)
            self.assertEqual((scan.retry_after, scan.notify), (0, False))

    def test_user_cannot_reset_rate_by_changing_chats(self):
        g = self.guard(user=Limit(1, 0.25, 4))
        self.assertTrue(self.visit(g).allowed)
        blocked = self.visit(g, c=-2)
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.retry_after, 4)
        self.clock.now += 3.5
        self.assertEqual(self.visit(g).retry_after, 1)
        self.clock.now += 0.5
        self.assertTrue(self.visit(g).allowed)

    def test_common_chat_has_own_budget_and_rejections_are_transactional(self):
        g = self.guard(user=Limit(1, 1, 3), chat=Limit(1, 1, 3), total=Limit(2, 1, 3))
        self.assertTrue(self.visit(g, 1, -8).allowed)
        self.assertFalse(self.visit(g, 2, -8).allowed)
        self.assertFalse(self.visit(g, 1, -9).allowed)
        # Neither the unused user's budget nor the unused chat/global budget was drained.
        self.assertTrue(self.visit(g, 2, -9).allowed)

    def test_distinct_actors_and_chats_still_share_a_process_budget(self):
        g = self.guard(total=Limit(1, 1, 2))
        self.assertTrue(self.visit(g).allowed)
        self.assertFalse(self.visit(g, 8, 8).allowed)
        self.clock.now += 1
        self.assertTrue(self.visit(g, 8, 8).allowed)

    def test_parallel_limit_releases_on_exception_without_waiting(self):
        g = self.guard(total=Limit(9, 2, 1))
        with self.assertRaisesRegex(RuntimeError, "synthetic"):
            with g.admit(1, 1) as first:
                self.assertTrue(first.allowed)
                self.assertFalse(self.visit(g, 2, 2).allowed)
                raise RuntimeError("synthetic")
        with g.admit(2, 2) as second:
            self.assertTrue(second.allowed)
            first.release()  # stale/finally cannot release a newer slot
            self.assertFalse(self.visit(g, 3, 3).allowed)
        self.assertTrue(self.visit(g, 3, 3).allowed)

    def test_parallel_caps_apply_independently_per_actor_and_chat(self):
        g = self.guard(user=Limit(9, 9, 1), chat=Limit(9, 9, 1))
        with g.admit(1, -7):
            self.assertFalse(self.visit(g, 1, -8).allowed)
            self.assertFalse(self.visit(g, 2, -7).allowed)
            self.assertTrue(self.visit(g, 2, -8).allowed)

    def test_heavy_capacity_does_not_consume_navigation_or_support(self):
        g = AbuseGuard(clock=self.clock)
        permits = [g.admit(i, i, kind="heavy") for i in range(1, 5)]
        try:
            self.assertTrue(all(p.allowed for p in permits))
            self.assertFalse(self.visit(g, 9, 9, kind="heavy").allowed)
            self.assertTrue(self.visit(g, 9, 9, kind="light").allowed)
            self.assertTrue(self.visit(g, 9, 9, kind="control").allowed)
        finally:
            for p in permits:
                p.release()

    def test_full_registry_preserves_old_ids_and_reserves_separate_control_lane(self):
        g = self.guard(max_keys=2, ttl=20)
        self.assertTrue(self.visit(g, 1, 1).allowed)
        self.assertTrue(self.visit(g, 2, 2).allowed)
        for i in range(3, 10):
            self.assertFalse(self.visit(g, i, i).allowed)
        self.assertTrue(self.visit(g, 1, 1).allowed)
        self.assertTrue(self.visit(g, 9, 9, kind="control").allowed)
        self.assertEqual(len(g._lanes["light"].users.rows), 2)
        self.assertEqual(len(g._lanes["light"].chats.rows), 2)
        self.clock.now += 20
        self.assertTrue(self.visit(g, 3, 3).allowed)

    def test_long_running_work_is_not_evicted_during_ttl_cleanup(self):
        g = self.guard(max_keys=1, ttl=3)
        with g.admit(1, 1) as p:
            self.assertTrue(p.allowed)
            self.clock.now += 15
            self.assertFalse(self.visit(g, 2, 2).allowed)
        self.clock.now += 3
        self.assertTrue(self.visit(g, 2, 2).allowed)

    def test_feedback_has_per_user_per_group_and_global_budgets(self):
        g = self.guard(total=Limit(1, 1, 1), notice_interval=15)
        with g.admit(100, 100):
            self.assertTrue(self.visit(g, 1, 10).notify)
            self.assertFalse(self.visit(g, 1, 11).notify)
            self.assertFalse(self.visit(g, 2, 10).notify)
            for i in (20, 30, 40):
                self.assertTrue(self.visit(g, i, i).notify)
            self.assertFalse(self.visit(g, 50, 50).notify)
            self.clock.now += 2
            self.assertTrue(self.visit(g, 50, 50).notify)
            self.assertFalse(self.visit(g, 1, 10).notify)
            self.clock.now += 13
            self.assertTrue(self.visit(g, 1, 10).notify)

    def test_even_rejected_ids_cannot_fill_unbounded_cooldown_storage(self):
        g = self.guard(max_keys=2, total=Limit(1, 1, 1), notice_interval=30)
        with g.admit(99, 99):
            for i in range(10):
                decision = self.visit(g, i, i)
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.notify, i < 2)
                self.clock.now += 2
            self.assertLessEqual(len(g._noticed), 4)

    def test_missing_sender_uses_chat_and_anonymous_updates_share_a_bucket(self):
        g = self.guard(user=Limit(1, 1, 2), chat=Limit(1, 1, 2))
        self.assertTrue(self.visit(g, None, -1).allowed)
        self.assertTrue(self.visit(g, None, -2).allowed)
        self.assertFalse(self.visit(g, None, -1).allowed)
        self.assertTrue(self.visit(g, 11, None).allowed)
        self.assertTrue(self.visit(g, 12, None).allowed)
        self.assertTrue(self.visit(g, None, None).allowed)
        self.assertFalse(self.visit(g, None, None).allowed)

    def test_clock_rollback_never_mints_an_extra_token(self):
        g = self.guard(user=Limit(1, 1, 1))
        self.visit(g)
        self.clock.now -= 90
        self.assertFalse(self.visit(g).allowed)
        self.clock.now += 90
        self.assertFalse(self.visit(g).allowed)
        self.clock.now += 1
        self.assertTrue(self.visit(g).allowed)


class CancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_task_releases_real_inflight_permit(self):
        limit = Limit(10, 10, 1)
        g = AbuseGuard(limits={"heavy": LaneLimits(limit, limit, limit)})
        entered, never = asyncio.Event(), asyncio.Event()

        async def handler():
            with g.admit(1, 1, kind="heavy") as permit:
                self.assertTrue(permit.allowed)
                entered.set()
                await never.wait()

        task = asyncio.create_task(handler())
        await entered.wait()
        with g.admit(2, 2, kind="heavy") as other:
            self.assertFalse(other.allowed)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        with g.admit(2, 2, kind="heavy") as next_task:
            self.assertTrue(next_task.allowed)
