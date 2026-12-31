"""Private support queues and verified review views, with real SQLite and offline Telegram doubles."""
import re
import tempfile
import time
import unittest
from html import unescape
from pathlib import Path
from unittest.mock import patch

import billing
import payment_store
import reviews
import storage
import support_tickets as support
from tests.test_reviews import Chat, buttons
from tests.test_support import callback


OWNER, USER, OTHER = 7700001, 7700002, 7700003


class SupportReviewPolish(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for setting in (patch.object(storage, "DB_PATH", Path(temp.name) / "offline.db"),
                        patch.object(billing, "ADMIN_ID", OWNER),
                        patch.object(reviews, "sessions", reviews.Sessions()),
                        patch.object(support, "_drafts", {})):
            setting.start()
            self.addCleanup(setting.stop)
        await storage.init()
        await payment_store.init()
        await support.init()
        await reviews.init()

    async def paid(self, uid):
        quote = await payment_store.create_invoice(uid, 1, 100)
        self.assertTrue(await payment_store.approve_prepaid(quote, uid, 100))
        self.assertIsNotNone(await payment_store.accept_prepaid(quote, uid, 100, f"charge-{uid}"))

    async def open_support(self, uid, data, lang="en"):
        call = callback(uid, data, None)
        await support.on_callback(call, lang)
        return call

    async def test_unanswered_queue_changes_after_reply_or_close_without_disclosing_text(self):
        first, _ = await support.submit_ticket(USER, "en", "Private account question", "first")
        second, _ = await support.submit_ticket(OTHER, "en", "Other private question", "second")
        third, _ = await support.submit_ticket(USER, "en", "Closed issue", "third")
        await support.close_ticket(OWNER, third)
        for lang, t in support.COPY.items():
            call = await self.open_support(OWNER, "support:owner_waiting:0", lang)
            answer = call.message.answer.await_args
            opts = buttons(answer.kwargs["reply_markup"])
            self.assertIn(t["waiting_hint"], answer.args[0])
            self.assertEqual([b.callback_data for b in opts[:2]], [
                f"support:owner_read:{first}:owner_waiting:0", f"support:owner_read:{second}:owner_waiting:0"])
            self.assertNotIn("Private account", str(opts))
            self.assertIn(t["state_waiting"], opts[0].text)
            self.assertRegex(opts[0].text, r"\d{4}-\d{2}-\d{2}")
            detail = await self.open_support(OWNER, opts[0].callback_data, lang)
            self.assertIn("support:owner_waiting:0", [b.callback_data for b in
                          buttons(detail.message.answer.await_args.kwargs["reply_markup"])])

        await support.save_reply(OWNER, first, "A private reply", "reply")
        self.assertEqual([r[0] for r in (await support._list_for(OWNER, 0, owner=True, waiting_only=True))[0]],
                         [second])
        mine = await self.open_support(USER, "support:mine:0")
        opts = buttons(mine.message.answer.await_args.kwargs["reply_markup"])
        self.assertIn("Reply available", next(b.text for b in opts if b.callback_data == f"support:read:{first}"))
        self.assertIn(support.COPY["en"]["state_closed"], next(b.text for b in opts
                      if b.callback_data == f"support:read:{third}"))
        denied = await self.open_support(OTHER, "support:owner_waiting:0")
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        denied.message.answer.assert_not_awaited()
        denied = await self.open_support(OTHER, f"support:read:{first}:owner_waiting:0")
        denied.message.answer.assert_not_awaited()
        await support.close_ticket(OWNER, second)
        empty = await self.open_support(OWNER, "support:owner_waiting:0")
        self.assertIn(support.COPY["en"]["waiting_empty"], empty.message.answer.await_args.args[0])

    async def test_waiting_page_navigation_and_access_boundary(self):
        ids = []
        for n in range(support.PAGE + 2):
            tid, created = await support.submit_ticket(USER + n, "en", "Private question", f"item{n}")
            self.assertTrue(created)
            ids.append(tid)
        first = await self.open_support(OWNER, "support:owner_waiting:0")
        opts = buttons(first.message.answer.await_args.kwargs["reply_markup"])
        self.assertIn("support:owner_waiting:1", [b.callback_data for b in opts])
        second = await self.open_support(OWNER, "support:owner_waiting:1")
        options = buttons(second.message.answer.await_args.kwargs["reply_markup"])
        self.assertEqual(options[0].callback_data, f"support:owner_read:{ids[support.PAGE]}:owner_waiting:1")
        detail = await self.open_support(OWNER, options[0].callback_data)
        self.assertIn("support:owner_waiting:1", [b.callback_data for b in
                      buttons(detail.message.answer.await_args.kwargs["reply_markup"])])
        self.assertEqual(await support._list_for(USER, 0, waiting_only=True), ([], False))

    async def test_filtered_counts_follow_refunds_and_keep_negative_and_unpublished_ratings(self):
        for uid, rating in ((USER, 1), (OTHER, 5)):
            await self.paid(uid)
            await reviews._save_confirmed(uid, rating, "My pending feedback", time.time())
        viewer = Chat(123456)
        await viewer.click("reviews:home")
        switch, message = viewer.find("reviews:verified:0")
        await viewer.click(switch, message)
        counts, total, items, page = await reviews._public_data(0, verified_only=True)
        self.assertEqual((counts, total, page), ({1: 1, 5: 1}, 2, 0))
        self.assertTrue(all(i.paid and not i.text for i in items))
        all_payments = await storage.recent_payments()
        self.assertTrue((await payment_store.refund_entitlement(next(r[0] for r in all_payments if r[1] == OTHER)))[0])
        for lang, t in reviews.COPY.items():
            await viewer.click("reviews:verified:999999", lang=lang)
            text = viewer.sent[-1].text
            self.assertIn(t["summary"].format(avg="1.00", count=1), text)
            self.assertIn(t["verified_info"], text)
            self.assertNotIn("My pending", text)
            self.assertEqual(text.count(t["paid"]), 1)
            self.assertIn("reviews:home", [b.callback_data for b in buttons(viewer.sent[-1].markup)])
        self.assertTrue((await payment_store.refund_entitlement(next(r[0] for r in all_payments if r[1] == USER)))[0])
        await viewer.click("reviews:verified:0")
        self.assertIn(reviews.COPY["en"]["verified_empty"], viewer.sent[-1].text)
        self.assertEqual((await reviews.public_page())[:2], ({1: 1, 5: 1}, 2))

    async def test_filtered_pagination_and_all_languages_fit_telegram_utf16(self):
        body = "😀" * reviews.MAX_TEXT
        for i in range(reviews.PAGE_SIZE + 1):
            uid = USER + i
            await self.paid(uid)
            await reviews._save_confirmed(uid, 1 + i % 5, body, time.time())
            rid, rev = (await storage._rows("SELECT id,revision FROM premium_reviews WHERE user_id=?", uid))[0]
            self.assertTrue(await reviews._moderate(OWNER, rid, rev, "show"))
        viewer = Chat(USER)
        for lang in reviews.COPY:
            await viewer.click("reviews:verified:0", lang=lang)
            result = viewer.sent[-1]
            text = unescape(re.sub(r"<[^>]+>", "", result.text))
            self.assertEqual(text.count("😀"), reviews.MAX_TEXT * reviews.PAGE_SIZE)
            self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4096)
            data, msg = viewer.find("reviews:verified:1")
            await viewer.click(data, msg, lang=lang)
            self.assertEqual(viewer.sent[-1].text.count("😀"), reviews.MAX_TEXT)
            self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in buttons(viewer.sent[-1].markup)))
            self.assertIn("reviews:verified:0", [b.callback_data for b in buttons(viewer.sent[-1].markup)])

    async def test_revise_text_and_score_respects_actor_message_and_explicit_final_confirmation(self):
        await self.paid(USER)
        chat = Chat(USER)
        await chat.click("reviews:write")
        first = chat.sent[-1]
        rate = next(b.callback_data for b in buttons(first.markup) if b.callback_data.endswith(":4"))
        await chat.click(rate, first.message)
        await reviews.handle_input(chat.message(text="Initial experience"), "en")
        old_publish, preview = chat.find("reviews:publish:")
        edit, _ = chat.find("reviews:revise:")
        denied = await Chat(OTHER).click(edit, preview)
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        denied = await chat.click(edit, chat.message())  # different message in the same private chat
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        await chat.click(edit, preview)
        self.assertIn("Initial experience", chat.sent[-1].text)
        self.assertIn(reviews.COPY["en"]["draft_text"], chat.sent[-1].text)
        self.assertIsNone(await reviews.own_review(USER))
        denied = await chat.click(old_publish, preview)
        self.assertTrue(denied.answer.await_args.kwargs["show_alert"])
        await reviews.handle_input(chat.message(text="Changed opinion"), "en")
        self.assertIn("(4/5)", chat.sent[-1].text)
        data, msg = chat.find("reviews:rescore:")
        await chat.click(data, msg)
        score = next(b.callback_data for b in buttons(chat.sent[-1].markup) if b.callback_data.endswith(":2"))
        await chat.click(score, chat.sent[-1].message)
        self.assertIn("Changed opinion", chat.sent[-1].text)
        self.assertIn("(2/5)", chat.sent[-1].text)
        self.assertIsNone(await reviews.own_review(USER))
        publish, preview = chat.find("reviews:publish:")
        await chat.click(publish, preview)
        self.assertEqual((await reviews.own_review(USER))[:3], (2, "Changed opinion", "pending"))
