"""Offline verified review UX and owner-only moderation correction regression cases."""
import re
import tempfile
import time
import unittest
from html import unescape
from pathlib import Path
from unittest.mock import patch

import admin_roles
import billing
import payment_store
import reviews
import storage
from tests.test_reviews import Chat, buttons


OWNER, BUYER, SECOND, DELEGATE = 980001, 980002, 980003, 980004


class ReviewModerationPolish(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for setting in (patch.object(storage, "DB_PATH", Path(temp.name) / "reviews.db"),
                        patch.object(billing, "ADMIN_ID", OWNER),
                        patch.object(reviews, "sessions", reviews.Sessions())):
            setting.start(); self.addCleanup(setting.stop)
        await storage.init()
        await payment_store.init()
        await admin_roles.init()
        await reviews.init()

    async def purchase(self, uid):
        quote = await payment_store.create_invoice(uid, 1, 100)
        self.assertTrue(await payment_store.approve_prepaid(quote, uid, 100))
        self.assertIsNotNone(await payment_store.accept_prepaid(quote, uid, 100, f"charge-{uid}"))

    async def save(self, uid, rating, body, when=None):
        self.assertTrue(await reviews._save_confirmed(uid, rating, body, time.time() if when is None else when))
        return (await storage._rows("SELECT id,revision FROM premium_reviews WHERE user_id=?", uid))[0]

    async def test_edit_only_score_or_text_always_requires_confirmation_and_preserves_state(self):
        await self.purchase(BUYER)
        rid, revision = await self.save(BUYER, 1, "Premium activated slowly")
        buyer = Chat(BUYER)
        await buyer.click("reviews:mine")
        self.assertIn(reviews.COPY["en"]["status_pending"], buyer.sent[-1].text)
        self.assertTrue(await reviews._moderate(OWNER, rid, revision, "hide"))
        await buyer.click("reviews:mine")
        self.assertIn(reviews.COPY["en"]["status_hidden"], buyer.sent[-1].text)
        score, screen = buyer.find("reviews:edit_score")
        await buyer.click(score, screen)
        self.assertIn(reviews.COPY["en"]["score_only"].format(rating=1), buyer.sent[-1].text)
        rating = next(b.callback_data for b in buttons(buyer.sent[-1].markup) if b.callback_data.endswith(":2"))
        await buyer.click(rating, buyer.sent[-1].message)
        self.assertIn("Premium activated slowly", buyer.sent[-1].text)
        self.assertEqual((await reviews.own_review(BUYER))[:3], (1, "Premium activated slowly", "hidden"))
        publish, preview = buyer.find("reviews:publish:")
        foreign=Chat(SECOND)
        wrong = await foreign.click(publish, foreign.message(number=preview.message_id))
        self.assertTrue(wrong.answer.await_args.kwargs["show_alert"])
        await buyer.click(publish, preview)
        self.assertEqual((await reviews.own_review(BUYER))[:3], (2, "Premium activated slowly", "hidden"))
        self.assertIn(reviews.COPY["en"]["status_hidden"], buyer.sent[-1].text)
        edit, screen = buyer.find("reviews:edit_body")
        await buyer.click(edit, screen)
        self.assertIn("Premium activated slowly", buyer.sent[-1].text)
        self.assertTrue(await reviews.handle_input(buyer.message(text="Activation is now working"), "en"))
        self.assertIn("(2/5)", buyer.sent[-1].text)
        self.assertEqual((await reviews.own_review(BUYER))[1], "Premium activated slowly")
        publish, preview = buyer.find("reviews:publish:")
        await buyer.click(publish, preview)
        own = await reviews.own_review(BUYER)
        self.assertEqual(own[:3], (2, "Activation is now working", "pending"))
        self.assertIn(reviews.COPY["en"]["status_pending"], buyer.sent[-1].text)
        self.assertTrue(await reviews._moderate(OWNER, rid, own[3], "show"))
        await buyer.click("reviews:mine")
        self.assertIn(reviews.COPY["en"]["status_visible"], buyer.sent[-1].text)
        edit, msg = buyer.find("reviews:edit_body")
        await buyer.click(edit, msg)
        skip, msg = buyer.find("reviews:skip:")
        await buyer.click(skip, msg)
        publish, msg = buyer.find("reviews:publish:")
        await buyer.click(publish, msg)
        self.assertEqual((await reviews.own_review(BUYER))[:3], (2, "", "none"))
        self.assertIn(reviews.COPY["en"]["status_none"], buyer.sent[-1].text)
        self.assertEqual((await reviews.public_page())[:2], ({2:1}, 1))

    async def test_owner_requeue_is_revision_bound_and_never_automatically_publishes(self):
        await self.purchase(BUYER)
        rid, revision = await self.save(BUYER, 1, "My experience was poor")
        await self.purchase(SECOND)
        await self.save(SECOND, 5, "")
        self.assertTrue(await reviews._moderate(OWNER, rid, revision, "hide"))
        await admin_roles.grant_role(OWNER, DELEGATE)
        owner = Chat(OWNER)
        await owner.click("reviews:owner")
        self.assertIn(reviews.COPY["en"]["owner_rating_only"].format(count=1), owner.sent[-1].text)
        self.assertIn(reviews.COPY["en"]["owner_queue_empty"], owner.sent[-1].text)
        hidden, menu = owner.find("reviews:modlist:hidden:0")
        await owner.click(hidden, menu)
        action, msg = owner.find("reviews:mod:queue:")
        self.assertIn("Updated:", owner.sent[-1].text)
        self.assertTrue(action.endswith(":h:0"))
        self.assertLessEqual(len(action.encode()),64)
        forged = await Chat(DELEGATE).click(action)
        self.assertTrue(forged.answer.await_args.kwargs["show_alert"])
        self.assertEqual((await reviews.own_review(BUYER))[2],"hidden")
        complete = await owner.click(action, msg)
        self.assertIn(reviews.COPY["en"]["requeued"], complete.answer.await_args.args[0])
        self.assertEqual((await reviews.own_review(BUYER))[:3], (1, "My experience was poor", "pending"))
        counts,total,items=await reviews.public_page()
        self.assertEqual((counts,total),({1:1,5:1},2))
        self.assertFalse(any(i.text for i in items))
        # Replay can't change pending state or publish it.
        stale = await owner.click(action, msg)
        self.assertTrue(stale.answer.await_args.kwargs["show_alert"])
        self.assertEqual((await reviews.own_review(BUYER))[2],"pending")
        await owner.click("reviews:modlist:pending:0")
        show, mod = owner.find("reviews:mod:show:")
        await owner.click(show, mod)
        counts,total,items=await reviews.public_page()
        self.assertEqual((counts,total),({1:1,5:1},2))
        self.assertIn("My experience was poor", [i.text for i in items])
        self.assertEqual((await reviews.own_review(BUYER))[0],1)

    async def test_legacy_contact_guard_remains_effective_and_requires_user_fix(self):
        await self.purchase(BUYER)
        rid, revision = await self.save(BUYER, 1, "Activation incomplete")
        self.assertTrue(await reviews._moderate(OWNER, rid, revision, "show"))
        # Historical visibility can no longer be trusted if current privacy checks
        # reject the body. The text must not appear in the public view or queue for show.
        bad="Contact me at https://example.invalid"
        async with storage._db() as db:
            await db.execute("UPDATE premium_reviews SET body=? WHERE id=?", (bad,rid))
        own = await reviews.own_review(BUYER)
        self.assertEqual(own[2],"visible")
        self.assertFalse(reviews.text_is_public(own[1],own[2]))
        counts,total,items=await reviews.public_page()
        self.assertEqual((counts,total),({1:1},1))
        self.assertEqual(items[0].text,"")
        self.assertTrue(items[0].paid)
        buyer=Chat(BUYER)
        await buyer.click("reviews:mine")
        self.assertIn(reviews.COPY["en"]["status_blocked"], buyer.sent[-1].text)
        await buyer.click("reviews:edit_score")
        self.assertIn(reviews.COPY["en"]["score_text_recheck"], buyer.sent[-1].text)
        choice=next(b.callback_data for b in buttons(buyer.sent[-1].markup) if b.callback_data.endswith(":3"))
        await buyer.click(choice,buyer.sent[-1].message)
        self.assertFalse(any(b.callback_data.startswith("reviews:keep:") for b in buttons(buyer.sent[-1].markup)))
        self.assertIsNotNone(reviews.sessions.get(BUYER,"text"))

        owner=Chat(OWNER)
        await owner.click("reviews:modlist:visible:0")
        self.assertIn(reviews.COPY["en"]["owner_contact_blocked"], owner.sent[-1].text)
        hide,msg=owner.find("reviews:mod:hide:")
        await owner.click(hide,msg)
        await owner.click("reviews:modlist:hidden:0")
        self.assertFalse(any(b.callback_data.startswith("reviews:mod:queue:") for b in buttons(owner.sent[-1].markup)))
        self.assertFalse(await reviews._moderate(OWNER,rid,(await reviews.own_review(BUYER))[3],"queue"))
        # User had an older draft; moderation changed the revision, so it cannot overwrite it.
        skip,msg=buyer.find("reviews:skip:")
        await buyer.click(skip,msg)
        publish,msg=buyer.find("reviews:publish:")
        stale=await buyer.click(publish,msg)
        self.assertTrue(stale.answer.await_args.kwargs["show_alert"])
        self.assertEqual((await reviews.own_review(BUYER))[0],1)
        await buyer.click("reviews:edit_body")
        skip,msg=buyer.find("reviews:skip:")
        await buyer.click(skip,msg)
        publish,msg=buyer.find("reviews:publish:")
        await buyer.click(publish,msg)
        self.assertEqual((await reviews.own_review(BUYER))[:3],(1,"","none"))

    async def test_queue_counts_dates_languages_and_maximum_message_size(self):
        base=1735689600
        body="😀"*reviews.MAX_TEXT
        expected=[]
        for i in range(reviews.MOD_PAGE_SIZE+1):
            uid=BUYER+i+10
            await self.purchase(uid)
            rid,_=await self.save(uid,1+i%5,body,base+i*60)
            expected.append(rid)
        await self.purchase(SECOND)
        await self.save(SECOND,4,"",base)
        owner=Chat(OWNER)
        for lang,t in reviews.COPY.items():
            await owner.click("reviews:owner",lang=lang)
            self.assertIn(t["owner_rating_only"].format(count=1),owner.sent[-1].text)
            self.assertIn(t["owner_waiting_since"].format(date="2025-01-01 00:00"),owner.sent[-1].text)
            self.assertEqual(set(t),set(reviews.COPY["en"]))
            await owner.click("reviews:modlist:pending:0",lang=lang)
            page=owner.sent[-1]
            text=unescape(re.sub(r"<[^>]*>","",page.text))
            self.assertIn(t["owner_pending_order"],text)
            self.assertLessEqual(len(text.encode("utf-16-le"))//2,4096,lang)
            self.assertEqual(text.count("😀"),reviews.MAX_TEXT*reviews.MOD_PAGE_SIZE)
            choices={b.callback_data for b in buttons(page.markup)}
            self.assertTrue({"reviews:modlist:pending:0","reviews:modlist:visible:0","reviews:modlist:hidden:0"}<=choices)
            self.assertNotIn(f"#{expected[-1]} ·",text)
            self.assertTrue(all(len(data.encode())<=64 for data in choices))
        longest=f"reviews:mod:queue:{2**63-1}:{'a'*16}:h:{reviews.MAX_PAGE}"
        self.assertLessEqual(len(longest.encode()),64)

    async def test_noop_confirmation_does_not_bump_the_queue_or_invalidate_moderation(self):
        await self.purchase(BUYER)
        rid,revision=await self.save(BUYER,2,"A truthful experience",1735689600)
        baseline=(await storage._rows("SELECT revision,updated_at,text_state FROM premium_reviews WHERE id=?",rid))[0]
        self.assertTrue(await reviews._save_confirmed(BUYER,2,"A truthful experience",time.time(),
                                                       expected_revision=revision))
        self.assertEqual((await storage._rows("SELECT revision,updated_at,text_state FROM premium_reviews WHERE id=?",rid))[0],
                         baseline)
        self.assertTrue(await reviews._moderate(OWNER,rid,revision,"show"))
        current=(await reviews.own_review(BUYER))[3]
        self.assertFalse(await reviews._save_confirmed(BUYER,2,"A truthful experience",time.time(),
                                                        expected_revision=revision))
        self.assertTrue(await reviews._save_confirmed(BUYER,2,"A truthful experience",time.time(),
                                                        expected_revision=current))
        self.assertEqual((await reviews.own_review(BUYER))[2:4],("visible",current))
