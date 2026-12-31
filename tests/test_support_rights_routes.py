"""Only exact, actor-bound support rights routes are allowed before bot onboarding."""
from unittest.mock import AsyncMock, patch

import consent
import main
import storage
import support_tickets
from test_night_routing import ALICE, BOB, DELEGATE, GROUP, OWNER, DispatcherFixture, actions

TICKET_BODY = "Synthetic private ticket for routing."
FOLLOWUP_BODY = "Synthetic follow-up text for the ticket."


def messages(calls):
    return " ".join(getattr(m, "text", "") or "" for m in calls
                    if m.__api_method__ in {"sendMessage", "answerCallbackQuery", "editMessageText"})


class SupportRightsRouting(DispatcherFixture):
    async def disable_onboarding(self, uid):
        await storage.save_user(uid, "verified", 0)
        await consent.record_decision(uid, False)

    async def test_exact_allowed_shapes_and_legacy_routes(self):
        for callback in (
                "support:home", "support:new", "support:mine:0", "support:mine:10000",
                "support:read:1", "support:read:1:mine:0", "support:read:1:conversation:10000",
                "support:history:3:0", "support:conversation:1:0", "support:followup:1", "support:resolve:1",
                "support:reply_read:7", "support:reply_read:7:1", "support:followup_read:8",
                "support:followup_read:8:10000", f"support:read:{2**63-1}"):
            self.assertTrue(main._support_rights(callback, ALICE), callback)
        for callback in (
                "support", "support:", "support:home:extra", "support:new:0", "support:mine",
                "support:mine:-1", "support:mine:10001", "support:read:0", "support:read:-1",
                f"support:read:{2**63}", "support:read:1:owner_conversation:0",
                "support:read:1:mine:-1", "support:read:1:conversation:10001",
                "support:read:1:conversation", "support:followup", "support:followup:+1",
                "support:followup:１", "support:followup:1:0", "support:followup_read:0:1",
                "support:resolve", "support:resolve:0", "support:resolve:1:0",
                f"support:resolve:{2**63}", "support:resolve:+1",
                "support:followup_read:1:10001", "support:reply_read:2:1:2",
                "support:conversation:1", "support:conversation:1:00:0",
                "support:history:1:100000", "support:owner", "support:owner_read:1",
                "support:owner_conversation:1:0", "support:owner_retry_followup:1",
                "support:confirm:short", "support:cancel:short"):
            self.assertFalse(main._support_rights(callback, ALICE), callback)
        draft = support_tickets._new_draft(ALICE, "followup", 1)
        self.assertTrue(main._support_rights("support:confirm:" + draft.token, ALICE))
        self.assertTrue(main._support_rights("support:cancel:" + draft.token, ALICE))
        self.assertFalse(main._support_rights("support:confirm:" + draft.token, BOB))
        self.assertFalse(main._support_rights("support:confirm:" + draft.token + ":0", ALICE))
        self.assertFalse(main._support_rights("support:confirm:" + "!"*24, ALICE))

    async def test_unverified_owner_of_ticket_can_read_and_submit_followup_after_confirmation(self):
        ticket_id, _ = await support_tickets.submit_ticket(ALICE, "en", TICKET_BODY, "rights-ticket")
        await self.disable_onboarding(ALICE)
        calls = await self.feed_callback(ALICE, f"support:conversation:{ticket_id}:0")
        self.assert_one_ack(calls)
        calls = await self.feed_callback(ALICE, f"support:read:{ticket_id}:conversation:0")
        self.assertIn(TICKET_BODY, messages(calls))
        calls = await self.feed_callback(ALICE, f"support:followup:{ticket_id}")
        self.assert_one_ack(calls)
        self.assertTrue(support_tickets.has_user_draft(ALICE))
        calls = await self.feed_message(ALICE, FOLLOWUP_BODY)
        confirm = self.find_action(calls, "support:confirm:")
        self.assertEqual(await storage._rows("SELECT id FROM support_followups"), [])
        await self.feed_callback(ALICE, confirm)
        rows = await storage._rows("SELECT id FROM support_followups WHERE ticket_id = ?", ticket_id)
        followup_id = rows[0][0]
        self.assertEqual((await support_tickets.followup_for(ALICE, followup_id)).body, FOLLOWUP_BODY)
        calls = await self.feed_callback(ALICE, f"support:followup_read:{followup_id}:0")
        self.assertIn(FOLLOWUP_BODY, messages(calls))
        self.assertFalse(await consent.has_accepted(ALICE))
        self.assertFalse((await storage.get_user(ALICE))[0])
        self.assertEqual(await storage.used_today(ALICE), 0)

    async def test_foreign_actor_delegate_and_group_cannot_access_anothers_conversation(self):
        ticket_id, _ = await support_tickets.submit_ticket(ALICE, "en", TICKET_BODY, "private-ticket")
        followup_id, _ = await support_tickets.save_followup(ALICE, ticket_id, FOLLOWUP_BODY, "private-followup")
        for uid in (BOB, DELEGATE):
            await self.disable_onboarding(uid)
            for action in (f"support:read:{ticket_id}", f"support:conversation:{ticket_id}:0",
                           f"support:followup:{ticket_id}", f"support:resolve:{ticket_id}", f"support:followup_read:{followup_id}:0",
                           f"support:owner_conversation:{ticket_id}:0", f"support:owner_followup_read:{followup_id}"):
                calls = await self.feed_callback(uid, action)
                self.assert_one_ack(calls)
                self.assertNotIn(TICKET_BODY, messages(calls))
                self.assertNotIn(FOLLOWUP_BODY, messages(calls))
                self.assertFalse(support_tickets.has_user_draft(uid))
        for chat in (GROUP, OWNER):
            for action in (f"support:conversation:{ticket_id}:0", f"support:followup:{ticket_id}",
                           f"support:resolve:{ticket_id}", f"support:followup_read:{followup_id}:0"):
                calls = await self.feed_callback(ALICE, action, chat_id=chat)
                self.assert_one_ack(calls, only=True)
                self.assertTrue(calls[0].show_alert)
        await storage.save_user(DELEGATE, "verified", 1)
        await consent.record_decision(DELEGATE, True)
        calls = await self.feed_callback(DELEGATE, f"support:owner_conversation:{ticket_id}:0")
        self.assert_one_ack(calls, only=True)
        self.assertTrue(calls[0].show_alert)

    async def test_malformed_new_callbacks_cannot_bypass_consent_or_captcha(self):
        await self.disable_onboarding(ALICE)
        malformed = ("support:conversation:1", "support:conversation:1:10001",
                     "support:conversation:1:0:0", "support:conversation:-1:0")
        with patch.object(support_tickets, "_show_conversation", AsyncMock()) as target, \
             patch.object(consent, "prompt", AsyncMock(wraps=consent.prompt)) as gate:
            first = await self.feed_callback(ALICE, malformed[0])
            self.assertTrue(any(name.startswith("legal:") for m in first for name in actions(m)))
            # The legal prompt is automatically throttled on repeated callbacks.
            for action in malformed[1:]:
                self.assert_one_ack(await self.feed_callback(ALICE, action))
            self.assertEqual(gate.await_count, len(malformed))
            target.assert_not_awaited()
        self.assertFalse(await consent.has_accepted(ALICE))
        await consent.record_decision(ALICE, True)
        with patch.object(support_tickets, "_show_conversation", AsyncMock()) as target, \
             patch.object(main, "send_captcha", AsyncMock()) as gate:
            for action in malformed:
                self.assert_one_ack(await self.feed_callback(ALICE, action), only=True)
            self.assertEqual(gate.await_count, len(malformed))
            target.assert_not_awaited()
        self.assertFalse((await storage.get_user(ALICE))[0])
