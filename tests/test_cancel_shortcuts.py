"""Private quick checks and cancellation without charging quota or losing saved data."""
import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram.types import BusinessConnection, Chat, Message, Update

import billing
import consent
import main
import menu_ui
import safety_center
import storage
import support_tickets
from test_night_routing import ALICE, BOB, BOT_ID, GROUP, OWNER, TARGET, DispatcherFixture, actions


def pictures(calls):
    return [method for method in calls if method.__api_method__ == "sendPhoto"]


class CancelShortcuts(DispatcherFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        fresh = patch.object(main, "practice_runs", OrderedDict())
        fresh.start()
        self.addCleanup(fresh.stop)

    def screen_id(self, uid):
        return menu_ui.screens[(BOT_ID, uid)]

    async def test_quick_tool_shortcuts_use_existing_screens_without_spending_quota(self):
        with patch.object(billing, "take_check", AsyncMock()) as quota, \
             patch.object(main, "analyze_url", AsyncMock()) as network:
            for command, name in (("/check link", "link"), ("/check file", "file"),
                                  ("/CHECK QR", "qr"), ("/check text", "scam"), ("/check","checks")):
                calls = await self.feed_message(ALICE, command)
                card, = pictures(calls)
                self.assertEqual(card.caption, main.screen(name, "en")[1])
                self.assertEqual(safety_center.sessions.text_pending(ALICE), name == "scam")
            calls = await self.feed_message(ALICE, "/check PRIVATE-UNKNOWN-ARG-TEXT")
            card, = pictures(calls)
            self.assertIn(main.TEXTS["en"]["shortcuts"]["check_hint"], card.caption)
            self.assertNotIn("PRIVATE-UNKNOWN-ARG-TEXT", card.caption)
            self.assertIn("screen:file", actions(card))
            quota.assert_not_awaited()
            network.assert_not_awaited()

    async def test_cancel_from_explicit_text_is_not_scanned_or_charged(self):
        await self.feed_message(ALICE, "/check text")
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        with patch.object(billing, "take_check", AsyncMock()) as quota, \
             patch.object(main, "reports", side_effect=AssertionError("cancel must not scan")):
            calls = await self.feed_message(ALICE, "/cancel")
            card, = pictures(calls)
            self.assertIn(main.TEXTS["en"]["shortcuts"]["cancelled"], card.caption)
            self.assertIn("screen:checks", actions(card))
            self.assertFalse(safety_center.sessions.text_pending(ALICE))
            quota.assert_not_awaited()
        self.assertEqual(await storage.used_today(ALICE), 0)
        self.assertEqual(await storage.history(ALICE), ({}, []))

    async def test_direct_text_prompt_still_arms_exactly_one_local_check(self):
        await self.feed_message(ALICE, "/check text")
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        calls = await self.feed_message(ALICE, "Synthetic checking example.")
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        self.assertIn("screen:scam", set().union(*(actions(m) for m in calls)))
        self.assertEqual(await storage.used_today(ALICE), 1)
        self.assertEqual(await storage.history(ALICE), ({}, []))
        await self.feed_message(ALICE, "Another ordinary message.")
        self.assertEqual(await storage.used_today(ALICE), 1)

    async def test_cancel_is_actor_bound_and_clears_only_own_drafts(self):
        await self.feed_message(ALICE, "/check text")
        await self.feed_message(BOB, "/check text")
        await self.feed_callback(OWNER, "admin:grant")
        self.assertIn(OWNER, main.admin.state)
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        self.assertTrue(safety_center.sessions.text_pending(BOB))
        for chat in (GROUP, BOB):
            self.assertEqual(await self.feed_message(ALICE, "/cancel", chat_id=chat), [])
            self.assertTrue(safety_center.sessions.text_pending(ALICE))
            self.assertTrue(safety_center.sessions.text_pending(BOB))
        await self.feed_message(ALICE, "/cancel")
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        self.assertTrue(safety_center.sessions.text_pending(BOB))
        self.assertIn(OWNER, main.admin.state)

        await self.feed_callback(ALICE, "support:new")
        self.assertTrue(support_tickets.has_user_draft(ALICE))
        await self.feed_message(ALICE, "/cancel")
        self.assertFalse(support_tickets.has_user_draft(ALICE))
        self.assertEqual(await storage._rows("SELECT id FROM support_tickets WHERE user_id = ?", ALICE), [])

        await self.feed_callback(ALICE, "practice:start")
        self.assertIn(ALICE, main.practice_runs)
        await self.feed_message(ALICE, "/cancel")
        self.assertNotIn(ALICE, main.practice_runs)
        await self.feed_message(OWNER, "/cancel")
        self.assertNotIn(OWNER, main.admin.state)
        self.assertTrue(safety_center.sessions.text_pending(BOB))

    async def test_cancel_invalidates_own_pending_erase_but_not_others(self):
        await storage.add_check(ALICE, "alice.test", "warning")
        await storage.add_check(BOB, "bob.test", "danger")
        calls = await self.feed_callback(ALICE, "history_clear")
        alice_prompt = self.screen_id(ALICE)
        alice_confirm = self.find_action(calls, "safety:erase:yes:")
        markup = next(m.reply_markup for m in calls if m.__api_method__=="sendMessage")
        styled = [(b.callback_data,b.style) for row in markup.inline_keyboard for b in row if b.style]
        self.assertEqual(styled,[(alice_confirm,"danger")])
        calls = await self.feed_callback(BOB, "history_clear")
        bob_prompt = self.screen_id(BOB)
        bob_confirm = self.find_action(calls, "safety:erase:yes:")
        calls = await self.feed_message(ALICE, "/cancel")
        self.assertIn(alice_prompt, [m.message_id for m in calls if m.__api_method__ == "deleteMessage"])
        self.assertNotIn(bob_prompt, [m.message_id for m in calls if m.__api_method__ == "deleteMessage"])
        calls = await self.feed_callback(ALICE, alice_confirm, message_id=alice_prompt)
        self.assert_one_ack(calls, only=True)
        self.assertTrue(calls[0].show_alert)
        self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})
        await self.feed_callback(BOB, bob_confirm, message_id=bob_prompt)
        self.assertEqual(await storage.history(BOB), ({}, []))
        self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})

    async def test_erase_confirmation_is_bound_before_old_screen_cleanup_finishes(self):
        await storage.add_check(ALICE, "own.test", "safe")
        ready, released = asyncio.Event(), asyncio.Event()
        displayed = menu_ui.displayed
        copy = safety_center.COPY["en"]

        async def hold_cleanup(source, sent, **kwargs):
            if getattr(sent,"text",None) == copy["erase_prompt"]:
                ready.set()
                await released.wait()
            return await displayed(source, sent, **kwargs)

        with patch.object(menu_ui,"displayed",side_effect=hold_cleanup):
            task = asyncio.create_task(self.feed_callback(ALICE,"history_clear"))
            try:
                await asyncio.wait_for(ready.wait(),timeout=3)
                # The callback came from Telegram's already accepted, visible confirmation.
                token = self.find_action(self.session.calls,"safety:erase:yes:")
                prompt_id = self.session.mid
                calls = await self.feed_callback(ALICE,token,message_id=prompt_id)
                self.assert_one_ack(calls)
                self.assertEqual(await storage.history(ALICE),({},[]))
            finally:
                released.set()
                await task

    async def test_other_private_navigation_closes_pending_erase(self):
        await storage.add_check(ALICE, "own.test", "safe")
        calls = await self.feed_callback(ALICE, "history_clear")
        prompt = self.screen_id(ALICE)
        confirm = self.find_action(calls, "safety:erase:yes:")
        await self.feed_message(ALICE, "/history")
        calls = await self.feed_callback(ALICE, confirm, message_id=prompt)
        self.assert_one_ack(calls, only=True)
        self.assertTrue(calls[0].show_alert)
        self.assertEqual((await storage.history(ALICE))[0], {"safe": 1})

    async def test_unverified_support_cancel_stays_in_support_without_unlocking_bot(self):
        await self.feed_callback(TARGET, "support:new")
        self.assertTrue(support_tickets.has_user_draft(TARGET))
        calls = await self.feed_message(TARGET, "/cancel")
        self.assertEqual(pictures(calls), [])
        self.assertFalse(support_tickets.has_user_draft(TARGET))
        self.assertFalse(await consent.has_accepted(TARGET))
        self.assertFalse((await storage.get_user(TARGET))[0])
        self.assertEqual(await storage.used_today(TARGET), 0)
        calls = await self.feed_message(TARGET, "/check file")
        self.assertTrue(any(action.startswith("legal:") for m in calls for action in actions(m)))

    async def test_cancel_text_is_not_a_command_in_connected_business_conversation(self):
        await storage.grant_premium(ALICE, 1, "days")
        await self.feed_message(ALICE, "/check text")
        connection = BusinessConnection(id="offline-cancel-business", user=self.user(ALICE), user_chat_id=ALICE,
                                        date=datetime.now(timezone.utc), is_enabled=True)
        main.cache_connection(connection)
        event = Message(message_id=self.session.allocate(), chat=Chat(id=BOB, type="private"),
                        from_user=self.user(BOB), text="/cancel", date=datetime.now(timezone.utc),
                        business_connection_id=connection.id)
        start = len(self.session.calls)
        await main.dp.feed_update(self.bot, Update(update_id=999, business_message=event))
        self.assertEqual(self.session.calls[start:], [])
        self.assertTrue(safety_center.sessions.text_pending(ALICE))

    async def test_every_locale_includes_the_shortcuts_without_oversized_help_caption(self):
        for lang,t in main.TEXTS.items():
            commands = dict(t["commands"])
            self.assertIn("cancel", commands)
            caption = main.screen("help", lang)[1]
            for tool in main.CHECK_SHORTCUT_TOOLS:
                self.assertIn(f"/check {tool}", caption)
            self.assertIn("/cancel", caption)
            self.assertIn("/cancel", t["help"])
            self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
