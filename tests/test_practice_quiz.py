"""The local safety practice, exercised through the real private-chat dispatcher."""
import asyncio
from collections import OrderedDict
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramBadRequest

import consent
import main
import menu_ui
import storage
from test_night_routing import ALICE, BOB, BOT_ID, GROUP, DispatcherFixture, actions


def captions(calls):
    return [getattr(m, "caption", None) or getattr(getattr(m, "media", None), "caption", "")
            for m in calls if m.__api_method__ in {"sendPhoto", "editMessageMedia"}]


class PracticeQuiz(DispatcherFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        cleanup = patch.object(main, "practice_runs", OrderedDict())
        cleanup.start()
        self.addCleanup(cleanup.stop)

    def message_id(self, uid=ALICE):
        return menu_ui.screens[(BOT_ID, uid)]

    async def start(self, uid=ALICE):
        calls = await self.feed_message(uid, "/help")
        self.assertIn("screen:help", set().union(*(actions(m) for m in calls)))
        calls = await self.feed_callback(uid, "screen:help", message_id=self.message_id(uid))
        self.assertIn("practice:start", set().union(*(actions(m) for m in calls)))
        calls = await self.feed_callback(uid, "practice:start", message_id=self.message_id(uid))
        self.assert_one_ack(calls)
        self.assertIn("Safety practice", " ".join(captions(calls)))
        self.assertTrue(main.practice_runs[uid].message_id)
        return calls

    async def reject(self, uid, data, **kwargs):
        calls = await self.feed_callback(uid, data, **kwargs)
        self.assert_one_ack(calls, only=True)
        self.assertTrue(calls[0].show_alert)

    async def test_complete_practice_and_replay_without_spending_check_quota(self):
        with patch.object(main.billing, "take_check", AsyncMock()) as quota:
            calls = await self.start()
            first_run = main.practice_runs[ALICE].token
            expected_score = 0
            for number, correct in enumerate(main.PRACTICE_CORRECT):
                selected = (correct + 1) % 3 if number == 1 else correct
                options = set().union(*(actions(m) for m in calls))
                answer = f"practice:answer:{first_run}:{number}:{selected}"
                self.assertIn(answer, options)
                calls = await self.feed_callback(ALICE, answer, message_id=self.message_id())
                self.assert_one_ack(calls)
                expected_score += selected == correct
                self.assertIn(main.TEXTS["en"]["practice"]["right" if selected == correct else "wrong"],
                              " ".join(captions(calls)))
                self.assertIn(main.TEXTS["en"]["practice"]["items"][number][2], " ".join(captions(calls)))
                self.assertEqual(main.practice_runs[ALICE].score, expected_score)
                next_action = f"practice:next:{first_run}:{number}"
                self.assertIn(next_action, set().union(*(actions(m) for m in calls)))
                # Repeated answers, a forged next-step number and stale controls never add points.
                await self.reject(ALICE, answer, message_id=self.message_id())
                await self.reject(ALICE, f"practice:next:{first_run}:{number+1}", message_id=self.message_id())
                calls = await self.feed_callback(ALICE, next_action, message_id=self.message_id())
                self.assert_one_ack(calls)
            self.assertNotIn(ALICE, main.practice_runs)
            summary, = captions(calls)
            self.assertIn(f"{expected_score}/{len(main.PRACTICE_CORRECT)}", summary)
            self.assertIn("practice:start", set().union(*(actions(m) for m in calls)))
            calls = await self.feed_callback(ALICE, "practice:start", message_id=self.message_id())
            self.assertNotEqual(main.practice_runs[ALICE].token, first_run)
            self.assertEqual(main.practice_runs[ALICE].score, 0)
            quota.assert_not_awaited()
        self.assertEqual(await storage.history(ALICE), ({}, []))

    async def test_rejects_foreign_message_owner_token_and_invalid_transition(self):
        await self.start(ALICE)
        run = main.practice_runs[ALICE]
        answer = f"practice:answer:{run.token}:0:0"
        await self.start(BOB)
        await self.reject(BOB, answer, message_id=self.message_id(BOB))
        await self.reject(BOB, answer, chat_id=ALICE, message_id=self.message_id(ALICE))
        await self.reject(ALICE, answer, chat_id=GROUP, message_id=self.message_id(ALICE))
        await self.reject(ALICE, "practice:start", chat_id=GROUP)
        await self.reject(ALICE, answer, message_id=self.session.allocate())
        await self.reject(ALICE, answer, inline=True)
        await self.reject(ALICE, answer, inaccessible=True)
        for malformed in ("practice:", "practice:answer", f"practice:answer:{run.token}:0:3",
                          f"practice:answer:{run.token}:00:0", f"practice:next:{run.token}:0",
                          f"practice:answer:{run.token}:0:0:1", f"practice:answer:{run.token}:1:0",
                          f"practice:answer:{run.token}:0:0:9999"):
            await self.reject(ALICE, malformed, message_id=self.message_id(ALICE))
        self.assertEqual(main.practice_runs[ALICE], run)
        self.assertEqual(main.practice_runs[BOB].score, 0)

    async def test_expiry_navigation_and_second_start_invalidate_previous_buttons(self):
        await self.start()
        expired = replace(main.practice_runs[ALICE], expires=0)
        main.practice_runs[ALICE] = expired
        old_action = f"practice:answer:{expired.token}:0:1"
        await self.reject(ALICE, old_action, message_id=self.message_id())
        self.assertNotIn(ALICE, main.practice_runs)
        await self.feed_callback(ALICE, "practice:start", message_id=self.message_id())
        old = main.practice_runs[ALICE]
        await self.feed_callback(ALICE, "practice:start", message_id=self.message_id())
        await self.reject(ALICE, f"practice:answer:{old.token}:0:1", message_id=self.message_id())
        run = main.practice_runs[ALICE]
        await self.feed_callback(ALICE, "screen:menu", message_id=self.message_id())
        self.assertNotIn(ALICE, main.practice_runs)
        await self.reject(ALICE, f"practice:answer:{run.token}:0:1", message_id=self.message_id())
        await self.start()
        await self.feed_message(ALICE, "/history")
        self.assertNotIn(ALICE, main.practice_runs)

    async def test_answer_binds_replacement_message_when_edit_not_possible(self):
        await self.feed_message(ALICE, "/help")
        old_id = self.message_id()
        request = self.session.make_request

        async def edit_rejected(bot, method, timeout=None):
            if method.__api_method__ == "editMessageMedia":
                raise TelegramBadRequest(method=method, message="message can't be edited")
            return await request(bot, method, timeout)
        with patch.object(self.session, "make_request", side_effect=edit_rejected):
            await self.feed_callback(ALICE, "practice:start", message_id=old_id)
        run = main.practice_runs[ALICE]
        self.assertEqual(run.message_id, self.message_id())
        self.assertNotEqual(run.message_id, old_id)
        answer = f"practice:answer:{run.token}:0:1"
        await self.reject(ALICE, answer, message_id=old_id)
        calls = await self.feed_callback(ALICE, answer, message_id=run.message_id)
        self.assertIn(main.TEXTS["en"]["practice"]["right"], " ".join(captions(calls)))

    async def test_double_start_while_first_screen_is_pending_does_not_replace_token(self):
        await self.feed_message(ALICE, "/help")
        screen_id = self.message_id()
        ready, proceed = asyncio.Event(), asyncio.Event()
        show = main.show

        async def hold_screen(*args, **kwargs):
            ready.set()
            await proceed.wait()
            await show(*args, **kwargs)

        with patch.object(main, "show", side_effect=hold_screen):
            first = asyncio.create_task(self.feed_callback(ALICE, "practice:start", message_id=screen_id))
            try:
                await asyncio.wait_for(ready.wait(), timeout=3)
                pending = main.practice_runs[ALICE]
                self.assertEqual(pending.message_id, 0)
                second = await self.feed_callback(ALICE, "practice:start", message_id=screen_id)
                self.assert_one_ack(second, only=True)
                self.assertEqual(main.practice_runs[ALICE], pending)
            finally:
                proceed.set()
                await first
        self.assertEqual(main.practice_runs[ALICE].token, pending.token)
        self.assertEqual(main.practice_runs[ALICE].message_id, self.message_id())

    async def test_captcha_and_consent_gate_remains_required(self):
        for uid, verified, accepted in ((ALICE, 0, True), (BOB, 1, False)):
            await storage.save_user(uid, "verified", verified)
            await consent.record_decision(uid, accepted)
            calls = await self.feed_callback(uid, "practice:start")
            self.assertNotIn(uid, main.practice_runs)
            self.assertFalse(any("practice:answer:" in a for m in calls for a in actions(m)))

    async def test_locales_render_all_choices_and_feedback_without_external_links(self):
        self.assertEqual(len(main.PRACTICE_CORRECT), len(main.TEXTS["en"]["practice"]["items"]))
        for lang,t in main.TEXTS.items():
            items = t["practice"]["items"]
            self.assertEqual(len(items), len(main.PRACTICE_CORRECT))
            self.assertEqual(len(set(question for question, _, _ in items)), len(items))
            for n, (question, options, reason) in enumerate(items):
                self.assertTrue(question and reason)
                self.assertEqual(len(set(options)), 3)
                for choice in (None, 0, 1, 2):
                    run = main.PracticeRun("A"*16, expires=300, question=n, choice=choice)
                    picture, caption, keyboard = main.practice_screen(lang, run)
                    self.assertTrue((main.ASSETS / lang / f"{picture}.jpg").is_file())
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    styled = [b for row in keyboard.inline_keyboard for b in row if b.style]
                    if choice is None:
                        self.assertEqual(styled,[])
                    else:
                        self.assertEqual(len(styled),1)
                        self.assertEqual(styled[0].style,"primary")
                        self.assertTrue(styled[0].callback_data.startswith("practice:next:"))
                    for row in keyboard.inline_keyboard:
                        for button in row:
                            self.assertIsNone(button.url)
                            self.assertIsNone(button.web_app)
                            self.assertTrue(0 < len(button.callback_data.encode("utf-8")) <= 64)
                            self.assertTrue(0 < len(button.text) <= 64)
                    self.assertNotIn("http", caption.casefold())
            self.assertIn("practice:start", {button.callback_data
                                              for row in main.screen("help", lang)[2].inline_keyboard
                                              for button in row})

    async def test_original_domain_quiz_remains_reachable(self):
        await self.feed_message(ALICE, "/start")
        calls = await self.feed_callback(ALICE, "screen:protection", message_id=self.message_id())
        self.assertIn("quiz:0:0", set().union(*(actions(m) for m in calls)))
        calls = await self.feed_callback(ALICE, "quiz:0:0", message_id=self.message_id())
        self.assertIn("answer:0:0:0", set().union(*(actions(m) for m in calls)))
        self.assertIn("answer:0:0:1", set().union(*(actions(m) for m in calls)))
