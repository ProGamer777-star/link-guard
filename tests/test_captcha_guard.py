import unittest
from concurrent.futures import ThreadPoolExecutor

from captcha_guard import CaptchaGuard


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class CaptchaGuardTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.g = CaptchaGuard(clock=self.clock)

    def issue_bound(self, uid=99, mid=111):
        result = self.g.issue(uid)
        self.assertEqual(result.status, "issued")
        c = result.challenge
        self.assertTrue(self.g.bind_message(uid, c.token, mid))
        return c

    def answer(self, c, correct=True, uid=99, mid=111):
        index = c.options.index(c.code)
        return self.g.check(uid, mid, c.callback(index if correct else (index + 1) % len(c.options)))

    def test_web_and_chat_share_a_single_challenge_and_failure_window(self):
        chat = self.issue_bound()
        web = self.g.issue(99, web=True).challenge
        self.assertEqual((web.token, web.code), (chat.token, chat.code))
        self.assertTrue(self.g.bind_web(99, web.token, b"synthetic-image"))
        self.assertEqual(self.g.web_picture(99), (web.token, b"synthetic-image"))
        self.assertIsNone(self.g.web_picture(100))
        self.assertEqual(self.g.check_web(100, web.token, web.code).status, "stale")
        self.assertEqual(self.g.check_web(99, web.token, web.code).status, "passed")
        self.assertEqual(self.g.check_text(99, chat.code).status, "stale")
        self.assertIsNone(self.g.web_picture(99))
        web = self.g.issue(99, web=True).challenge
        self.assertTrue(self.g.bind_web(99, web.token, b"synthetic-image"))
        chat = self.g.issue(99).challenge
        self.assertEqual(chat.token, web.token)
        self.assertTrue(self.g.bind_message(99, chat.token, 111))
        self.assertEqual(self.g.check_text(99, chat.code).status, "passed")
        self.assertEqual(self.g.check_web(99, web.token, web.code).status, "stale")

    def test_wrong_attempts_in_both_channels_share_cooldown(self):
        chat = self.issue_bound()
        web = self.g.issue(99, web=True).challenge
        self.assertTrue(self.g.bind_web(99, web.token, b"picture"))
        self.assertEqual(self.g.check_web(99, web.token, "00000").status, "wrong")
        chat = self.issue_bound(mid=112)
        self.assertEqual(self.g.check_text(99, "00000").status, "wrong")
        web = self.g.issue(99, web=True).challenge
        self.assertTrue(self.g.bind_web(99, web.token, b"picture"))
        self.assertEqual(self.g.check_web(99, web.token, "00000").status, "cooldown")
        self.assertEqual(self.g.issue(99).status, "cooldown")
        self.assertEqual(self.g.issue(99, web=True).status, "cooldown")

    def test_web_image_reuse_and_unsent_channel_abort(self):
        web = self.g.issue(99, web=True).challenge
        self.assertFalse(self.g.bind_web(99, "wrong", b"picture"))
        self.assertEqual(self.g.check_web(99, web.token, web.code).status, "stale")
        self.assertTrue(self.g.bind_web(99, web.token, b"picture"))
        self.assertEqual(self.g.issue(99, web=True).status, "active")
        self.assertEqual(self.g.web_picture(99), (web.token, b"picture"))
        chat = self.g.issue(99).challenge
        self.assertTrue(self.g.abort(99, chat.token))
        self.assertEqual(self.g.check_web(99, web.token, web.code).status, "passed")

    def test_six_unique_legible_labels_with_short_opaque_callbacks(self):
        c = self.issue_bound()
        self.assertEqual(len(set(c.options)), 6)
        for i, label in enumerate(c.options):
            self.assertRegex(label, r'^[ACDEFHJKMNPRTUVWXY34679]{5}$')
            self.assertRegex(c.callback(i), r'^captcha:[a-zA-Z0-9_-]{16}:[0-5]$')
            self.assertLessEqual(len(c.callback(i).encode()), 64)
        self.assertIn(c.code, c.options)
        for invalid in (-1, 6, True, 0.1, '1'):
            with self.assertRaises(ValueError):
                c.callback(invalid)

    def test_binding_privacy_and_single_use(self):
        c = self.g.issue(99).challenge
        self.assertEqual(self.answer(c).status, 'stale')
        self.assertFalse(self.g.bind_message(99, c.token, 0))
        self.assertFalse(self.g.bind_message(100, c.token, 111))
        self.assertFalse(self.g.bind_message(99, 'wrong', 111))
        self.assertTrue(self.g.bind_message(99, c.token, 111))
        self.assertFalse(self.g.bind_message(99, c.token, 222))
        self.assertFalse(self.g.abort(99, c.token))
        self.assertEqual(self.answer(c, mid=222).status, 'stale')
        self.assertEqual(self.answer(c, uid=100).status, 'stale')
        self.assertEqual(self.answer(c).status, 'passed')
        self.assertEqual(self.answer(c).status, 'stale')

    def test_malformed_callbacks_do_not_spend_a_try(self):
        c = self.issue_bound()
        for data in ('captcha:', 'captcha:AAAAA', None, 'captcha:' + 'Ж' * 16 + ':2',
                     c.callback(0) + ':2', c.callback(0)[:-1] + '6'):
            self.assertEqual(self.g.check(99, 111, data).status, 'stale')
        self.assertEqual(self.answer(c).status, 'passed')

    def test_wrong_consumes_current_task_not_new_task_attempts(self):
        old = self.issue_bound()
        self.assertEqual(self.answer(old, correct=False).status, 'wrong')
        new = self.issue_bound(mid=112)
        self.assertNotEqual(old.token, new.token)
        self.assertEqual(self.answer(old).status, 'stale')
        self.assertEqual(self.answer(old, mid=112).status, 'stale')
        self.assertEqual(self.answer(new, mid=112).status, 'passed')

    def test_expiry_and_stale_binding(self):
        old = self.issue_bound()
        self.clock.now += 120
        self.assertEqual(self.answer(old).status, 'expired')
        self.assertEqual(self.answer(old).status, 'stale')
        c = self.g.issue(99).challenge
        self.assertFalse(self.g.bind_message(99, old.token, 500))
        self.clock.now += 120
        self.assertFalse(self.g.bind_message(99, c.token, 500))
        self.assertEqual(self.g.issue(99).status, 'issued')

    def test_concurrent_issue_and_complete_are_single_use(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            issued = list(pool.map(lambda _: self.g.issue(99), range(12)))
            self.assertEqual([x.status for x in issued].count('issued'), 1)
            self.assertEqual([x.status for x in issued].count('active'), 11)
            c = next(x.challenge for x in issued if x.challenge)
            self.assertTrue(self.g.bind_message(99, c.token, 111))
            self.assertEqual(self.g.issue(99).status, 'active')
            checked = list(pool.map(lambda _: self.answer(c).status, range(12)))
        self.assertEqual(checked.count('passed'), 1)
        self.assertEqual(checked.count('stale'), 11)

    def test_three_wrong_answers_have_a_temporary_not_permanent_block(self):
        for mid, expected in ((111,'wrong'), (112,'wrong'), (113,'cooldown')):
            c = self.issue_bound(mid=mid)
            self.assertEqual(self.answer(c, correct=False, mid=mid).status, expected)
        denied = self.g.issue(99)
        self.assertEqual((denied.status, denied.retry_after), ('cooldown', 90))
        self.clock.now += 89.2
        self.assertEqual(self.g.issue(99).retry_after, 1)
        self.clock.now += 0.8
        self.assertEqual(self.answer(self.issue_bound()).status, 'passed')

    def test_failures_are_forgotten_after_quiet_window(self):
        for mid in (111, 112):
            c = self.issue_bound(mid=mid)
            self.assertEqual(self.answer(c, False, mid=mid).status, 'wrong')
        self.clock.now += 301
        c = self.issue_bound(mid=113)
        self.assertEqual(self.answer(c, False, mid=113).status, 'wrong')

    def test_send_failure_is_recoverable_without_rapid_regeneration(self):
        c = self.g.issue(99).challenge
        self.assertFalse(self.g.abort(99, 'other-token'))
        self.assertTrue(self.g.abort(99, c.token))
        self.assertFalse(self.g.bind_message(99, c.token, 111))
        delayed = self.g.issue(99)
        self.assertEqual((delayed.status, delayed.retry_after), ('throttled', 4))
        self.clock.now += 4
        new = self.g.issue(99).challenge
        self.assertFalse(self.g.abort(99, c.token))
        self.assertTrue(self.g.bind_message(99, new.token, 111))

    def test_bounded_memory_no_eviction_of_active_users(self):
        self.g = CaptchaGuard(max_keys=2, clock=self.clock)
        first = self.issue_bound()
        self.assertEqual(self.g.issue(100).status, 'issued')
        self.assertEqual(self.g.issue(101).status, 'busy')
        self.assertEqual(self.answer(first).status, 'passed')
        self.assertEqual(self.g.issue(101).status, 'issued')
        self.clock.now += 300
        self.assertEqual(self.g.issue(103).status, 'issued')

    def test_global_render_budget_is_limited_and_recovers(self):
        self.g = CaptchaGuard(clock=self.clock, burst=2, refill_per_second=0.25)
        self.assertEqual(self.g.issue(1).status, 'issued')
        self.assertEqual(self.g.issue(2).status, 'issued')
        result = self.g.issue(3)
        self.assertEqual((result.status, result.retry_after), ('busy', 4))
        self.clock.now += 3
        self.assertEqual(self.g.issue(3).retry_after, 1)
        self.clock.now += 1
        self.assertEqual(self.g.issue(3).status, 'issued')

    def test_typed_answer_requires_successful_send_and_is_case_insensitive(self):
        challenge = self.g.issue(99).challenge
        self.assertEqual(self.g.check_text(99, challenge.code).status, 'stale')
        self.assertEqual(self.g.check_text(100, challenge.code).status, 'stale')
        self.assertTrue(self.g.bind_message(99, challenge.token, 111))
        self.assertEqual(self.g.check_text(99, challenge.code.lower()).status, 'passed')
        self.assertEqual(self.g.check_text(99, challenge.code).status, 'stale')

    def test_invalid_typed_format_does_not_consume_challenge(self):
        c = self.issue_bound()
        for invalid in (
            None, 12345, '', c.code[:-1], c.code + 'A', ' ' + c.code, c.code + '\n',
            'HELLO!', 'АВСDE', 'ＡＢＣＤＥ', 'A.CDE', 'ABCDE\u200b',
        ):
            self.assertEqual(self.g.check_text(99, invalid).status, 'invalid')
        self.assertEqual(self.g.check_text(99, c.code).status, 'passed')

    def test_typed_wrong_answer_consumes_picture_and_block_is_temporary(self):
        for mid, expected in ((111, 'wrong'), (112, 'wrong'), (113, 'cooldown')):
            c = self.issue_bound(mid=mid)
            wrong = next(option for option in c.options if option != c.code)
            self.assertEqual(self.g.check_text(99, wrong.lower()).status, expected)
            self.assertEqual(self.g.check_text(99, c.code).status, 'stale')
            self.assertEqual(self.g._entries[99].code, '')
        denied = self.g.issue(99)
        self.assertEqual((denied.status, denied.retry_after), ('cooldown', 90))
        self.clock.now += 90
        self.assertEqual(self.g.check_text(99, self.issue_bound().code).status, 'passed')

    def test_typed_challenge_expiry_and_abort_clear_the_answer(self):
        c = self.issue_bound()
        self.clock.now += 120
        self.assertEqual(self.g.check_text(99, c.code).status, 'expired')
        self.assertEqual(self.g.check_text(99, c.code).status, 'stale')
        self.assertEqual(self.g._entries[99].code, '')
        pending = self.g.issue(99).challenge
        self.assertTrue(self.g.abort(99, pending.token))
        self.assertEqual(self.g._entries[99].code, '')
        self.assertEqual(self.g.check_text(99, pending.code).status, 'stale')

    def test_typed_and_callback_answers_cannot_both_pass(self):
        c = self.issue_bound()
        self.assertEqual(self.g.check_text(99, c.code).status, 'passed')
        self.assertEqual(self.answer(c).status, 'stale')
        c = self.issue_bound(mid=222)
        self.assertEqual(self.answer(c, mid=222).status, 'passed')
        self.assertEqual(self.g.check_text(99, c.code).status, 'stale')

    def test_concurrent_typed_answers_are_single_use_per_user(self):
        c = self.issue_bound()
        other = self.issue_bound(uid=100, mid=222)
        submissions = ([(99, c.code), (100, other.code), (101, c.code)] * 8)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda p: self.g.check_text(*p).status, submissions))
        for offset in (0, 1):
            user_results = results[offset::3]
            self.assertEqual(user_results.count('passed'), 1)
            self.assertEqual(user_results.count('stale'), 7)
        self.assertEqual(results[2::3], ['stale'] * 8)


if __name__ == '__main__':
    unittest.main()
