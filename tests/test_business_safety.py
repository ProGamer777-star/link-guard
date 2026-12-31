"""Connected-chat privacy and admission tests with the real dispatcher, offline only."""
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram.types import BusinessConnection, Chat, Message, Update

import main
import consent
import storage
from abuse_guard import Permit
from test_night_routing import BOB, TARGET, DispatcherFixture


class BusinessSafety(DispatcherFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await storage.save_user(TARGET, "verified", 1)
        await storage.grant_premium(TARGET, 1, "days")
        await consent.record_decision(TARGET, True)
        self.connection = BusinessConnection(id="offline-connection", user=self.user(TARGET), user_chat_id=TARGET,
                                             date=datetime.now(timezone.utc), is_enabled=True)
        main.cache_connection(self.connection)

    def event(self, text):
        self.update_id += 1
        return Update(update_id=self.update_id, business_message=Message(
            message_id=self.session.allocate(), business_connection_id=self.connection.id,
            chat=Chat(id=BOB, type="private"), from_user=self.user(BOB),
            date=datetime.now(timezone.utc), text=text))

    async def test_plain_messages_do_not_spend_heavy_admission_or_fetch_connection(self):
        with patch.object(main.traffic_guard, "admit", side_effect=AssertionError("ordinary traffic charged")), \
             patch.object(main, "get_connection", side_effect=AssertionError("unnecessary Telegram lookup")):
            await main.dp.feed_update(self.bot, self.event("Встретимся завтра!"))
        self.assertEqual(self.session.calls, [])

    async def test_suspicious_text_and_links_still_enter_heavy_lane(self):
        async def reports(bot, message, lang):
            yield "safe", False, "Synthetic", "example.test", None

        with patch.object(main, "reports", side_effect=reports) as scan:
            await main.dp.feed_update(self.bot, self.event("https://example.test/"))
            await main.dp.feed_update(self.bot, self.event("Пришли код из SMS"))
        self.assertEqual(scan.call_count, 2)

    async def test_throttled_business_message_never_replies_to_contact(self):
        with patch.object(main.traffic_guard, "admit", return_value=Permit(False,notify=True)):
            await main.dp.feed_update(self.bot, self.event("https://example.test/"))
        self.assertEqual(self.session.calls, [])

    async def test_new_revocation_wins_against_pending_lookup(self):
        main.connections.clear()
        started, allow = asyncio.Event(), asyncio.Event()
        async def stale_lookup(cid):
            started.set(); await allow.wait()
            return self.connection
        bot = AsyncMock()
        bot.get_business_connection.side_effect = stale_lookup
        task = asyncio.create_task(main.get_connection(bot,self.connection.id))
        await started.wait()
        revoked = self.connection.model_copy(update={"is_enabled":False})
        main.cache_connection(revoked)
        allow.set()
        result = await task
        self.assertFalse(result.is_enabled)
        self.assertFalse(main.connections[self.connection.id][1].is_enabled)

    async def test_valid_suspicious_result_alerts_only_owner_and_records_owner_history(self):
        async def reports(bot,message,lang):
            yield "danger", True, "Synthetic report", "example.test", None
        with patch.object(main,"reports",side_effect=reports), patch.object(main,"alert",AsyncMock()) as alert:
            await main.dp.feed_update(self.bot,self.event("https://example.test/"))
        alert.assert_awaited_once()
        self.assertEqual(alert.await_args.args[2].user.id,TARGET)
        self.assertEqual(len((await storage.history(TARGET))[1]),1)
        self.assertEqual((await storage.history(BOB))[0],{})

    async def test_revocation_during_scan_prevents_alert_and_history(self):
        async def reports(bot,message,lang):
            await main.on_connection(self.connection.model_copy(update={"is_enabled":False}),bot)
            yield "danger", True, "Synthetic report", "example.test", None
        with patch.object(main,"reports",side_effect=reports), patch.object(main,"alert",AsyncMock()) as alert:
            await main.dp.feed_update(self.bot,self.event("https://example.test/"))
        alert.assert_not_awaited()
        self.assertEqual((await storage.history(TARGET))[0],{})

    async def test_revocation_while_reading_alert_mode_prevents_send(self):
        message=self.event("https://example.test/").business_message
        async def mode(uid):
            main.cache_connection(self.connection.model_copy(update={"is_enabled":False}))
            return "owner"
        with patch.object(storage,"get_alert_mode",side_effect=mode), patch.object(main,"send_picture",AsyncMock()) as send:
            await main.alert(self.bot,message,self.connection,"en","danger","Synthetic")
        send.assert_not_awaited()

    async def test_withdrawn_consent_during_scan_prevents_alert_and_history(self):
        async def reports(bot,message,lang):
            await consent.record_decision(TARGET,False)
            yield "danger", True, "Synthetic report", "example.test", None
        with patch.object(main,"reports",side_effect=reports), patch.object(main,"alert",AsyncMock()) as alert:
            await main.dp.feed_update(self.bot,self.event("https://example.test/"))
        alert.assert_not_awaited()
        self.assertEqual((await storage.history(TARGET))[0],{})
