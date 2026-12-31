"""Acceptance, rights, verification and billing through the offline aiogram Dispatcher."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram.types import BusinessConnection, Chat, Message, PreCheckoutQuery, SuccessfulPayment, Update

from abuse_guard import Permit
import campaigns
import consent
import main
import payment_store
import storage
import support_tickets
from test_night_routing import ALICE, BOB, GROUP, TARGET, DispatcherFixture, actions
from texts import legal


class OnboardingIntegration(DispatcherFixture):
    async def precheckout(self, uid, payload):
        self.update_id += 1
        query = PreCheckoutQuery(id=f"q-{self.update_id}", from_user=self.user(uid),
                                 currency="XTR", total_amount=100, invoice_payload=payload)
        before = len(self.session.calls)
        await main.dp.feed_update(self.bot, Update(update_id=self.update_id, pre_checkout_query=query))
        answers = [m for m in self.session.calls[before:] if m.__api_method__ == "answerPreCheckoutQuery"]
        self.assertEqual(len(answers), 1)
        return answers[0].ok

    async def receipt(self, uid, payload, charge, **extra):
        self.update_id += 1
        msg = Message(message_id=self.session.allocate(), chat=Chat(id=uid, type="private"), from_user=self.user(uid),
                      date=datetime.now(timezone.utc), successful_payment=SuccessfulPayment(
                          invoice_payload=payload, total_amount=100, currency="XTR", telegram_payment_charge_id=charge,
                          provider_payment_charge_id="", **extra))
        await main.dp.feed_update(self.bot, Update(update_id=self.update_id, message=msg))

    @staticmethod
    def action(calls, suffix):
        return next(a for method in calls for a in actions(method) if a.startswith("legal:") and a.endswith(suffix))

    async def review(self, uid, calls, mid):
        for kind in ("terms", "privacy"):
            for i, body in enumerate(legal.pages(kind, "en")):
                action = self.action(calls, f":{kind}:{i}")
                calls = await self.feed_callback(uid, action, message_id=mid)
                self.assert_one_ack(calls)
                self.assertTrue(any(getattr(m, "text", None) == body for m in calls))
        return calls

    async def test_old_verified_cannot_scan_export_or_buy_until_current_version_accepted(self):
        uid = TARGET
        await storage.save_user(uid, "verified", 1)
        await storage.add_check(uid, "private.test", "warning")
        with patch.object(legal, "VERSION", "prior-test-version"):
            await consent.record_decision(uid, True)
        with patch.object(main, "reports", side_effect=AssertionError("Must not start scanning without consent")):
            calls = await self.feed_message(uid, "https://example.test/")
        self.assertTrue(self.action(calls, ":yes"))
        self.assertFalse(await consent.has_accepted(uid))
        self.assertEqual(await storage.used_today(uid), 0)
        for action in ("history:export", "premium_buy:1:100", "support:owner"):
            calls = await self.feed_callback(uid, action)
            # Rapid stale taps may be acknowledged without re-sending the same legal prompt.
            self.assert_one_ack(calls)
            self.assertFalse(await consent.has_accepted(uid))
            self.assertFalse(any(m.__api_method__ in {"sendDocument", "sendInvoice"} for m in calls))
        calls = await self.feed_message(uid, "/legal")
        mid = self.session.mid
        yes = self.action(calls, ":yes")
        self.assert_one_ack(await self.feed_callback(uid, yes, message_id=mid), only=True)
        self.assertFalse(await consent.has_accepted(uid))
        await self.review(uid, calls, mid)
        for u, chat, source in ((uid, GROUP, mid), (BOB, uid, mid), (uid, uid, mid+1)):
            self.assert_one_ack(await self.feed_callback(u, yes, chat_id=chat, message_id=source), only=True)
            self.assertFalse(await consent.has_accepted(uid))
        self.assert_one_ack(await self.feed_callback(uid, yes, message_id=mid))
        self.assertTrue(await consent.has_accepted(uid))
        self.assertFalse(await campaigns.has_news(uid))
        docs = await self.feed_callback(uid, "history:export")
        self.assertTrue(any(m.__api_method__ == "sendDocument" and m.chat_id == uid for m in docs))

    async def test_new_referral_accept_then_solve_personal_challenge_only_once(self):
        uid = TARGET
        calls = await self.feed_message(uid, f"/start ref_{ALICE}")
        mid = self.session.mid
        calls = await self.review(uid, calls, mid)
        accepted = await self.feed_callback(uid, self.action(calls, ":yes"), message_id=mid)
        self.assertIn("menu_new", set().union(*(actions(m) for m in accepted)))
        self.assertTrue(await consent.has_accepted(uid))
        self.assertFalse((await storage.get_user(uid))[0])
        self.assertEqual((await storage.referral_progress(ALICE)).confirmed, 0)
        self.assertFalse(await self.precheckout(uid, "premium"), "consent alone is not CAPTCHA verification")
        with patch.object(main, "captcha_image", return_value=b"synthetic-image") as render:
            challenge = await self.feed_callback(uid, "menu_new")
        photo = next(m for m in challenge if m.__api_method__ == "sendPhoto")
        image_answer = render.call_args.args[0]
        # The answer exists only in the image. No buttons or caption reveal text to a bot.
        self.assertFalse(any(action.startswith("captcha:") for action in actions(photo)))
        self.assertNotRegex(photo.caption, rf"(?<![A-Z0-9]){image_answer}(?![A-Z0-9])")
        await self.feed_message(uid, image_answer, chat_id=GROUP)
        await self.feed_callback(uid, "captcha:outdated-answer", message_id=self.session.mid)
        self.assertFalse((await storage.get_user(uid))[0])
        await self.feed_message(uid, image_answer)
        self.assertTrue((await storage.get_user(uid))[0])
        await self.feed_message(uid, image_answer)
        self.assertEqual((await storage.referral_progress(ALICE)).confirmed, 1)
        self.assertEqual((await storage.history(uid))[0], {})
        self.assertEqual(await storage.used_today(uid), 0)

    async def test_decline_still_can_read_both_documents_and_use_payment_support(self):
        uid = TARGET
        for command, kind in (("/agreement", "terms"), ("/privacy", "privacy")):
            calls = await self.feed_message(uid, command)
            self.assertTrue(any(getattr(m, "text", None) == legal.pages(kind, "en")[0] for m in calls))
        prompt = await self.feed_message(uid, "/legal")
        mid = self.session.mid
        await self.feed_callback(uid, self.action(prompt, ":no"), message_id=mid)
        self.assertFalse(await consent.has_accepted(uid))
        self.assertFalse((await storage.get_user(uid))[0])
        self.assertTrue(self.action(await self.feed_callback(uid, "screen:menu"), ":yes"))
        self.assertTrue(any(m.__api_method__ == "sendMessage" for m in await self.feed_message(uid, "/terms")))
        self.assertTrue(any("support:home" in actions(m) for m in await self.feed_message(uid, "/paysupport")))
        await self.feed_callback(uid, "support:new")
        preview = await self.feed_message(uid, "Synthetic billing question")
        confirm = self.find_action(preview, "support:confirm:")
        self.assertEqual(await support_tickets._list_for(uid, 0), ([], False))
        await self.feed_callback(uid, confirm, message_id=self.session.mid)
        items, _ = await support_tickets._list_for(uid, 0)
        self.assertEqual(len(items), 1)
        self.assertEqual(await storage.used_today(uid), 0)
        self.assertFalse(await consent.has_accepted(uid))

    async def test_precheckout_needs_acceptance_but_captured_payment_is_settled_once(self):
        uid = TARGET
        await storage.save_user(uid, "verified", 1)
        quote = await payment_store.create_invoice(uid, 1, 100)
        self.assertFalse(await self.precheckout(uid, quote))
        self.assertFalse(await self.precheckout(uid, "premium"), "a generic historical link is not an existing subscription")
        await consent.record_decision(uid, True)
        self.assertTrue(await self.precheckout(uid, quote))
        await consent.record_decision(uid, False)  # decline after Telegram pre-checkout, before delivery
        with patch.object(main.traffic_guard, "admit", side_effect=AssertionError("payment event was throttled")):
            await self.receipt(uid, quote, "paid-once")
            expiry = await storage.premium_until(uid)
            await self.receipt(uid, quote, "paid-once")
        self.assertGreater(expiry, 0)
        self.assertEqual(await storage.premium_until(uid), expiry)
        self.assertEqual(len(await storage.recent_payments()), 1)
        self.assertFalse(await consent.has_accepted(uid))

    async def test_known_legacy_subscription_can_renew_or_cancel_without_accepting(self):
        uid = TARGET
        await storage.add_payment("old-subscription", uid, 100)
        info = await self.feed_message(uid, "/paysupport")
        self.assertIn("cancel_sub", set().union(*(actions(m) for m in info)))
        with patch.object(main.traffic_guard, "admit", side_effect=AssertionError("payment event was throttled")):
            self.assertTrue(await self.precheckout(uid, "premium"))
            await self.receipt(uid, "premium", "legacy-renewal", is_recurring=True,
                               subscription_expiration_date=int(datetime.now(timezone.utc).timestamp()) + 3600)
        self.assertGreater(await storage.premium_until(uid), 0)
        calls = await self.feed_callback(uid, "cancel_sub")
        self.assertTrue(any(m.__api_method__ == "editUserStarSubscription" for m in calls))
        self.assertFalse(await consent.has_accepted(uid))

    async def test_business_owner_must_accept_before_any_passive_processing(self):
        uid = TARGET
        await storage.save_user(uid, "verified", 1)
        await storage.grant_premium(uid, 1, "days")
        connection = BusinessConnection(id="offline-business", user=self.user(uid), user_chat_id=uid,
                                        date=datetime.now(timezone.utc), is_enabled=True)
        main.cache_connection(connection)
        event = Message(message_id=self.session.allocate(), business_connection_id=connection.id,
                        chat=Chat(id=BOB, type="private"), from_user=self.user(BOB),
                        date=datetime.now(timezone.utc), text="https://example.test/")
        with patch.object(main, "get_connection", AsyncMock(return_value=connection)), \
             patch.object(main, "reports", side_effect=AssertionError("unapproved connected chat scan")) as reports:
            await main.dp.feed_update(self.bot, Update(update_id=999, business_message=event))
        reports.assert_not_called()
        self.assertEqual((await storage.history(uid))[0], {})

        async def clean_reports(bot, message, lang):
            yield "safe", False, "Synthetic", "example.test", None

        await consent.record_decision(uid, True)
        with patch.object(main, "get_connection", AsyncMock(return_value=connection)), \
             patch.object(main, "reports", side_effect=clean_reports) as reports:
            await main.dp.feed_update(self.bot, Update(update_id=1000, business_message=event))
        reports.assert_called_once()
        self.assertEqual((await storage.history(uid))[0], {})

    async def test_declined_existing_subscriber_excluded_can_unsubscribe_without_signup(self):
        uid = TARGET
        await storage.save_user(uid, "verified", 1)
        await campaigns.set_news(uid, True)
        await consent.record_decision(uid, False)
        self.assertNotIn(uid, {who for who, _ in await campaigns.recipients()})
        self.assertIsNone(await campaigns.recipient_language(uid))
        await self.feed_callback(uid, "campaigns:off")
        self.assertFalse(await campaigns.has_news(uid))
        self.assertFalse(await consent.has_accepted(uid))

    async def test_declined_heavy_permit_does_not_spend_quota_or_call_scanner(self):
        lanes = []

        def decide(uid, cid, *, kind):
            self.assertEqual((uid, cid), (ALICE, ALICE))
            lanes.append(kind)
            return Permit(kind != "heavy", notify=False)

        with patch.object(main.traffic_guard, "admit", side_effect=decide), \
             patch.object(main, "reports", side_effect=AssertionError("scan without capacity")) as report:
            calls = await self.feed_message(ALICE, "https://example.test/a")
        self.assertEqual(lanes, ["light", "heavy"])
        report.assert_not_called()
        self.assertEqual(await storage.used_today(ALICE), 0)
        self.assertEqual((await storage.history(ALICE))[0], {})
        self.assertNotIn("sendChatAction", [m.__api_method__ for m in calls])
