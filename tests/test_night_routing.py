"""Exercise the real aiogram Dispatcher with an entirely offline Telegram session."""

import asyncio
import json
import tempfile
import unittest
from collections import OrderedDict
from itertools import count
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Chat, InaccessibleMessage, Message, MessageId, PhotoSize, Update, User

import admin
import admin_roles
import billing
import branding
import campaigns
import consent
from abuse_guard import AbuseGuard
from captcha_guard import CaptchaGuard
import main
import menu_ui
import payment_store
import reviews
import safety_center
import storage
import support_tickets

OWNER = 111222333
DELEGATE = 222333444
ALICE = 333444555
BOB = 444555666
TARGET = 555666777
BOT_ID = 999888777
GROUP = -1001234567890


class OfflineTelegramSession(BaseSession):
    """Record Telegram API methods; produce typed Telegram responses without a socket."""
    def __init__(self):
        super().__init__()
        self.calls = []
        self.mid = 100
        self.identity = User(id=BOT_ID, is_bot=True, first_name="AntiScam", username="offline_antiscam_bot")

    def allocate(self):
        self.mid += 1
        return self.mid

    async def close(self):
        return None

    async def stream_content(self, *args, **kwargs):
        raise AssertionError("Network download attempted in offline routing test")
        yield b""  # abstract async-generator API

    async def make_request(self, bot, method, timeout=None):
        name = method.__api_method__
        self.calls.append(method)
        if name == "copyMessage":
            return MessageId(message_id=self.allocate())
        if name == "getMe":
            return self.identity
        if name in {"answerCallbackQuery", "answerPreCheckoutQuery", "deleteMessage", "sendChatAction", "editUserStarSubscription"}:
            return True
        if name in {"sendMessage", "sendPhoto", "sendSticker", "sendInvoice", "sendDocument", "editMessageMedia", "editMessageText", "editMessageCaption"}:
            chat_id = int(method.chat_id)
            media = name in {"sendPhoto", "editMessageMedia"}
            return Message(
                message_id=getattr(method, "message_id", None) or self.allocate(),
                chat=Chat(id=chat_id, type=ChatType.PRIVATE if chat_id > 0 else ChatType.SUPERGROUP),
                date=datetime.now(timezone.utc), from_user=self.identity,
                text=getattr(method, "text", None), caption=getattr(method, "caption", None),
                photo=[PhotoSize(file_id="offline-photo", file_unique_id="offline-unique", width=1280, height=720)] if media else None,
            )
        raise AssertionError(f"Unexpected API method in offline routing test: {name}")


def actions(method):
    markup = getattr(method, "reply_markup", None)
    if markup is None or not hasattr(markup, "inline_keyboard"):
        return set()
    return {button.callback_data for row in markup.inline_keyboard for button in row
            if button.callback_data is not None}


class DispatcherFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="antiscam-routing-")
        self.addCleanup(tmp.cleanup)
        for change in (
            patch.object(storage, "DB_PATH", Path(tmp.name) / "test.db"),
            # Surface handler errors instead of letting the production error screen mask them.
            patch.object(main.dp.errors, "handlers", []),
            patch.object(billing, "ADMIN_ID", OWNER),
            patch.object(billing, "PRICE", 100),
            patch.object(billing, "FREE_DAILY", 30),
            patch.object(main, "bot_username", "offline_antiscam_bot"),
            patch.object(main, "file_ids", {}), patch.object(main, "captcha_state", CaptchaGuard()),
            patch.object(menu_ui, "screens", OrderedDict()),
            patch.object(main, "recent", OrderedDict()), patch.object(main, "captcha_notices", OrderedDict()),
            patch.object(main, "connections", OrderedDict()), patch.object(main, "premium_notices", OrderedDict()),
            patch.object(main, "traffic_guard", AbuseGuard(clock=count(0, 20).__next__)),
            patch.object(consent, "sessions", consent.Sessions()), patch.object(main, "report_cache", {}),
            patch.object(admin, "state", {}), patch.object(support_tickets, "_drafts", {}),
            patch.object(reviews, "sessions", reviews.Sessions()),
            patch.object(safety_center, "sessions", safety_center.Sessions()),
            patch.object(campaigns, "PENDING", {}), patch.object(campaigns, "TASKS", set()),
            patch.object(campaigns, "ACTIVE", False),
        ):
            change.start()
            self.addCleanup(change.stop)
        for module in (storage, consent, payment_store, admin_roles, campaigns, support_tickets, reviews, branding):
            await module.init()
        for uid in (OWNER, DELEGATE, ALICE, BOB):
            await storage.save_user(uid, "verified", 1)
            await storage.save_user(uid, "lang", "en")
            await consent.record_decision(uid, True)
        await admin_roles.grant_role(OWNER, DELEGATE)
        self.session = OfflineTelegramSession()
        self.bot = Bot(token=f"{BOT_ID}:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", session=self.session)
        self.addAsyncCleanup(self.session.close)
        self.update_id = 1

    def user(self, uid):
        return User(id=uid, is_bot=False, first_name="Test", username=f"test_{uid}", language_code="en")

    async def feed_callback(self, uid, data, *, chat_id=None, message_id=None, inaccessible=False, inline=False, markup=None):
        self.update_id += 1
        chat_id = uid if chat_id is None else chat_id
        chat = Chat(id=chat_id, type=ChatType.PRIVATE if chat_id > 0 else ChatType.SUPERGROUP)
        mid = message_id or self.session.allocate()
        if inline:
            msg = None
        elif inaccessible:
            msg = InaccessibleMessage(chat=chat, message_id=mid)
        else:
            msg = Message(chat=chat, message_id=mid, date=datetime.now(timezone.utc), from_user=self.session.identity, reply_markup=markup)
        call = CallbackQuery(id=f"offline-cb-{self.update_id}", from_user=self.user(uid), chat_instance="offline-chat",
                             message=msg, inline_message_id="offline-inline" if inline else None, data=data)
        before = len(self.session.calls)
        await main.dp.feed_update(self.bot, Update(update_id=self.update_id, callback_query=call))
        return self.session.calls[before:]

    async def feed_message(self, uid, text, *, chat_id=None):
        self.update_id += 1
        chat_id = uid if chat_id is None else chat_id
        msg = Message(message_id=self.session.allocate(), chat=Chat(id=chat_id, type=ChatType.PRIVATE if chat_id > 0 else ChatType.SUPERGROUP),
                      date=datetime.now(timezone.utc), from_user=self.user(uid), text=text)
        before = len(self.session.calls)
        await main.dp.feed_update(self.bot, Update(update_id=self.update_id, message=msg))
        return self.session.calls[before:]

    def assert_one_ack(self, calls, *, only=False):
        names = [method.__api_method__ for method in calls]
        self.assertEqual(names.count("answerCallbackQuery"), 1, names)
        if only:
            self.assertEqual(names, ["answerCallbackQuery"])

    def find_action(self, calls, startswith):
        for method in reversed(calls):
            for action in actions(method):
                if action.startswith(startswith):
                    return action
        self.fail(f"No callback action {startswith!r} in recorded methods")


class DispatcherRoutingTests(DispatcherFixture):
    async def test_unrelated_navigation_closes_scam_and_admin_input(self):
        for data in ("premium", "lang:ru", "guide:0", "quiz:0:0", "invite", "terms", "mode", "history", "admin:grant"):
            with self.subTest(data=data):
                await self.feed_callback(OWNER, "screen:scam")
                self.assertTrue(safety_center.sessions.text_pending(OWNER))
                self.assert_one_ack(await self.feed_callback(OWNER, data))
                self.assertFalse(safety_center.sessions.text_pending(OWNER), data)
        await self.feed_callback(OWNER, "admin:grant")
        self.assertEqual(admin.state[OWNER]["step"], "grant")
        await self.feed_callback(ALICE, "screen:safety")
        self.assertEqual(admin.state[OWNER]["step"], "grant", "another user must not cancel the owner flow")
        await self.feed_callback(OWNER, "quiz:0:0")
        self.assertNotIn(OWNER, admin.state)
        await self.feed_message(OWNER, f"{TARGET} 7")
        self.assertEqual(await storage.premium_until(TARGET), 0)

    async def test_support_review_and_scanner_drafts_are_mutually_exclusive(self):
        await self.feed_callback(ALICE, "screen:scam")
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        self.assert_one_ack(await self.feed_callback(ALICE, "support:new"))
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        self.assertIn(ALICE, support_tickets._drafts)
        await self.feed_callback(ALICE, "reviews:home")
        self.assertNotIn(ALICE, support_tickets._drafts)
        self.assertEqual(await support_tickets._list_for(ALICE, 0), ([], False))
        quote = await payment_store.create_invoice(ALICE, 1, 100)
        self.assertTrue(await payment_store.approve_prepaid(quote, ALICE, 100))
        self.assertIsNotNone(await payment_store.accept_prepaid(quote, ALICE, 100, "routing-test-paid"))
        self.assert_one_ack(await self.feed_callback(ALICE, "reviews:write"))
        self.assertIn(ALICE, reviews.sessions.items)
        await self.feed_callback(ALICE, "screen:scam")
        self.assertNotIn(ALICE, reviews.sessions.items)
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        await self.feed_message(ALICE, "/start")
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        self.assertIsNone(await reviews.own_review(ALICE))

    async def test_campaign_preview_cannot_be_confirmed_after_navigation_or_start(self):
        no_recipients = await self.feed_callback(OWNER, "campaigns:preview:daily")
        self.assert_one_ack(no_recipients)
        self.assertNotIn(OWNER, campaigns.PENDING)
        self.assertFalse(any(action.startswith("campaigns:confirm:") for method in no_recipients for action in actions(method)))
        await campaigns.set_news(ALICE, True)
        for destination in ("screen:menu", "/start", "/terms"):
            with self.subTest(destination=destination):
                calls = await self.feed_callback(OWNER, "campaigns:preview:daily")
                self.assert_one_ack(calls)
                token_action = self.find_action(calls, "campaigns:confirm:")
                self.assertIn(OWNER, campaigns.PENDING)
                preview_id = campaigns.PENDING[OWNER][3]
                self.assert_one_ack(await self.feed_callback(OWNER, token_action, message_id=preview_id + 1), only=True)
                self.assertIn(OWNER, campaigns.PENDING)
                if destination.startswith("/"):
                    await self.feed_message(OWNER, destination)
                else:
                    await self.feed_callback(OWNER, destination)
                self.assertNotIn(OWNER, campaigns.PENDING)
                self.assert_one_ack(await self.feed_callback(OWNER, token_action, message_id=preview_id), only=True)
                self.assertFalse(campaigns.ACTIVE)
                self.assertEqual(campaigns.TASKS, set())

    async def test_group_foreign_inline_and_inaccessible_callbacks_do_not_act_on_account(self):
        await storage.save_user(ALICE, "alert_mode", "chat")
        await storage.add_payment("routing-legacy", ALICE, 100)
        self.assertEqual(await payment_store.legacy_cancel_candidates(ALICE), ["routing-legacy"])
        group_actions = (
            "mode", "lang:ru", "premium", "cancel_sub", "history", "history_clear", "history:export",
            "terms", "invite", "screen:scam", "guide:0", "quiz:0:0", "answer:0:0:0",
            "support:home", "reviews:home", "campaigns:news", "admin:grant", "safety:incident:device:0",
        )
        with self.assertNoLogs("main", level="ERROR"):
            for data in group_actions:
                with self.subTest(data=data):
                    self.assert_one_ack(await self.feed_callback(ALICE, data, chat_id=GROUP), only=True)
            self.assert_one_ack(await self.feed_callback(OWNER, "admin:grant", chat_id=GROUP), only=True)
            self.assert_one_ack(await self.feed_callback(ALICE, "lang:ru", chat_id=BOB), only=True)
            self.assert_one_ack(await self.feed_callback(ALICE, "premium", inaccessible=True), only=True)
            self.assert_one_ack(await self.feed_callback(ALICE, "cancel_sub", inline=True), only=True)
        self.assertEqual(await storage.get_alert_mode(ALICE), "chat")
        self.assertEqual((await storage.get_user(ALICE))[1], "en")
        self.assertEqual(await payment_store.legacy_cancel_candidates(ALICE), ["routing-legacy"])
        self.assertNotIn(OWNER, admin.state)
        self.assertNotIn(ALICE, support_tickets._drafts)
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        self.assertFalse(await campaigns.has_news(ALICE))

    async def test_unknown_and_malformed_callbacks_ack_once_without_generic_errors(self):
        malformed = (
            "not_a_known_callback", "screen:bad-screen", "lang:bad", "guide:nope", "guide:-1", "guide:999999",
            "quiz:garbage", "answer:", "answer:0:0", "answer:-1:0:0", "answer:999:0:0",
            "answer:0:99:0", "answer:0:0:2", "answer:0:0:0:1", "premium_buy:no:price", "safety:garbage",
            "support:bad-action", "reviews:bad-action", "campaigns:preview:missing", "admin:grant",
        )
        with self.assertNoLogs("main", level="ERROR"):
            for data in malformed:
                with self.subTest(data=data):
                    self.assert_one_ack(await self.feed_callback(ALICE, data), only=True)
        self.assertEqual((await storage.get_user(ALICE))[1], "en")
        self.assertNotIn(ALICE, admin.state)
        self.assertFalse(safety_center.sessions.text_pending(ALICE))

    async def test_history_export_uses_real_child_router_and_sends_only_owners_sanitized_rows(self):
        await storage.add_check(ALICE, "https://example.test/secret?token=testing-private-value", "warning")
        await storage.add_check(BOB, "bob-only.example", "danger")
        await self.feed_callback(ALICE, "screen:scam")
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        calls = await self.feed_callback(ALICE, "history:export")
        self.assert_one_ack(calls)
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        documents = [method for method in calls if method.__api_method__ == "sendDocument"]
        self.assertEqual(len(documents), 1)
        document = documents[0]
        self.assertEqual(document.chat_id, ALICE)
        self.assertEqual(document.document.filename, "antiscam-history.json")
        payload = json.loads(document.document.data.decode("utf-8"))
        self.assertEqual(payload["record_count"], 1)
        self.assertEqual(payload["checks"][0]["target"], "example.test")
        serialized = document.document.data.decode("utf-8")
        for secret in ("testing-private-value", "bob-only.example", str(ALICE), str(BOB)):
            self.assertNotIn(secret, serialized)
        self.assertEqual((await storage.history(ALICE))[0], {"warning": 1})

    async def test_payment_terms_and_support_entry_available_before_consent_and_verification(self):
        calls = await self.feed_message(TARGET, "/paysupport")
        names = [method.__api_method__ for method in calls]
        self.assertIn("sendMessage", names)
        self.assertNotIn("sendPhoto", names)
        self.assertFalse((await storage.get_user(TARGET))[0])
        self.assertTrue(any("support:home" in actions(method) for method in calls))
        help_calls = await self.feed_callback(TARGET, "support:home")
        self.assert_one_ack(help_calls)
        self.assertTrue(any("support:new" in actions(method) for method in help_calls))
        self.assertFalse(await consent.has_accepted(TARGET))
        self.assertNotIn(TARGET, support_tickets._drafts)
        self.assertEqual(await storage.used_today(TARGET), 0)

    async def test_real_owner_and_delegate_overview_routes_keep_finance_and_links_owner_only(self):
        await storage.add_payment("routing-overview-payment", ALICE, 123)
        owner = await self.feed_callback(OWNER, "admin:stats")
        delegate = await self.feed_callback(DELEGATE, "admin:stats")
        for calls in (owner, delegate):
            self.assert_one_ack(calls)
            self.assertEqual(sum(m.__api_method__ == "sendMessage" for m in calls), 1)
        owner_message = next(m for m in owner if m.__api_method__ == "sendMessage")
        delegate_message = next(m for m in delegate if m.__api_method__ == "sendMessage")
        self.assertIn("Операционный обзор", owner_message.text)
        self.assertIn("123", owner_message.text)
        self.assertTrue({"admin:payments", "support:owner", "reviews:owner", "admin:roles", "campaigns:home"} <= actions(owner_message))
        self.assertNotIn("123", delegate_message.text)
        self.assertFalse({"admin:payments", "support:owner", "reviews:owner", "admin:roles", "campaigns:home"} & actions(delegate_message))
        self.assertNotIn(str(ALICE), owner_message.text)

    async def test_real_review_flow_survives_its_own_callbacks_and_publishes_only_after_confirmation(self):
        quote = await payment_store.create_invoice(BOB, 1, 100)
        self.assertTrue(await payment_store.approve_prepaid(quote, BOB, 100))
        self.assertIsNotNone(await payment_store.accept_prepaid(quote, BOB, 100, "routing-review-paid"))
        start = await self.feed_callback(BOB, "reviews:write")
        self.assert_one_ack(start)
        draft = reviews.sessions.items[BOB]
        rate_action = next(action for method in start for action in actions(method)
                           if action.startswith("reviews:rate:") and action.endswith(":4"))
        rated = await self.feed_callback(BOB, rate_action, message_id=draft.message_id)
        self.assert_one_ack(rated)
        body = "Synthetic Premium feedback"
        preview = await self.feed_message(BOB, body)
        confirmation = self.find_action(preview, "reviews:publish:")
        draft = reviews.sessions.items[BOB]
        self.assertIsNone(await reviews.own_review(BOB))
        self.assert_one_ack(await self.feed_callback(BOB, confirmation, message_id=draft.message_id))
        own = await reviews.own_review(BOB)
        self.assertEqual(own[:3], (4, body, "pending"))
        mine = await self.feed_callback(BOB, "reviews:mine")
        self.assert_one_ack(mine)
        self.assertTrue(any(body in (getattr(method, "text", "") or "") for method in mine))
        public = await self.feed_callback(ALICE, "reviews:home")
        self.assert_one_ack(public)
        self.assertFalse(any(body in (getattr(method, "text", "") or "") for method in public))

    async def test_campaign_confirmation_uses_frozen_verified_audience_and_direct_cta(self):
        await campaigns.set_news(ALICE, True)
        await campaigns.set_news(DELEGATE, True)
        preview = await self.feed_callback(OWNER, "campaigns:preview:files")
        action = self.find_action(preview, "campaigns:confirm:")
        pending = campaigns.PENDING[OWNER]
        self.assertEqual(set(pending[4]), {ALICE, DELEGATE})
        await campaigns.set_news(DELEGATE, False)
        await campaigns.set_news(BOB, True)
        offset = len(self.session.calls)
        self.assert_one_ack(await self.feed_callback(OWNER, action, message_id=pending[3]))
        if campaigns.TASKS:
            await asyncio.wait_for(asyncio.gather(*tuple(campaigns.TASKS)), timeout=2)
        delivered = [method for method in self.session.calls[offset:] if method.__api_method__ == "sendPhoto"]
        self.assertEqual([method.chat_id for method in delivered], [ALICE])
        self.assertIn("screen:file", actions(delivered[0]))
        self.assertIn("campaigns:off", actions(delivered[0]))
        self.assertFalse(campaigns.ACTIVE)

    async def test_manual_broadcast_real_dispatcher_snapshot_and_navigation(self):
        await campaigns.set_news(ALICE, True)
        await campaigns.set_news(DELEGATE, True)
        await self.feed_callback(OWNER, "admin:broadcast")
        calls = await self.feed_message(OWNER, "Offline announcement")
        action = self.find_action(calls, "admin:send:")
        mid = admin.state[OWNER]["confirmation_id"]
        await self.feed_callback(OWNER, "admin:stats")
        self.assertNotIn(OWNER, admin.state)
        self.assert_one_ack(await self.feed_callback(OWNER, action, message_id=mid), only=True)
        await self.feed_callback(OWNER, "admin:broadcast")
        calls = await self.feed_message(OWNER, "Offline announcement")
        action = self.find_action(calls, "admin:send:")
        mid = admin.state[OWNER]["confirmation_id"]
        await campaigns.set_news(DELEGATE, False)
        await campaigns.set_news(BOB, True)
        offset = len(self.session.calls)
        self.assert_one_ack(await self.feed_callback(OWNER, action, message_id=mid))
        if campaigns.TASKS:
            await asyncio.wait_for(asyncio.gather(*tuple(campaigns.TASKS)), timeout=2)
        copies = [m for m in self.session.calls[offset:] if m.__api_method__ == "copyMessage"]
        self.assertEqual([m.chat_id for m in copies], [ALICE])
        self.assertIn("campaigns:off", actions(copies[0]))
        history = await self.feed_callback(OWNER, "campaigns:history")
        self.assertTrue(any("Завершена" in (getattr(m, "text", "") or "") for m in history))
        self.assert_one_ack(await self.feed_callback(DELEGATE, "campaigns:history"), only=True)

    async def test_valid_real_dispatcher_routes_still_work_and_use_private_ui(self):
        for uid, data in ((ALICE, "screen:menu"), (ALICE, "guide:0"), (ALICE, "quiz:0:0"),
                          (ALICE, "answer:0:0:0"), (ALICE, "campaigns:news"), (ALICE, "support:home"),
                          (ALICE, "reviews:home"), (DELEGATE, "admin"), (OWNER, "campaigns:home")):
            with self.subTest(data=data, uid=uid):
                calls = await self.feed_callback(uid, data)
                self.assert_one_ack(calls)
                self.assertTrue(any(method.__api_method__ in {"sendMessage", "sendPhoto", "editMessageMedia"}
                                    for method in calls), [method.__api_method__ for method in calls])
