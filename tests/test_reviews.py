"""Offline Premium review tests: real temporary SQLite, no Telegram/network calls."""
import tempfile
import time
import unittest
import re
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType

import admin_roles
import billing
import payment_store
import reviews
import storage

OWNER=9012345
BUYER=8123456
SECOND=7123456
THIRD=6123456


def buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


class Chat:
    def __init__(self, uid):
        self.uid=uid
        self.serial=10
        self.sent=[]

    def message(self, *, number=None, text=None, uid=None, chat_id=None, chat_type=ChatType.PRIVATE, **kw):
        if number is None:
            self.serial+=1
            number=self.serial
        uid=self.uid if uid is None else uid
        chat_id=uid if chat_id is None else chat_id
        return SimpleNamespace(message_id=number,text=text,from_user=SimpleNamespace(id=uid,is_bot=False),
            chat=SimpleNamespace(id=chat_id,type=chat_type),answer=AsyncMock(side_effect=self.answer),**kw)

    async def answer(self,text,**kw):
        result=self.message()
        self.sent.append(SimpleNamespace(message=result,text=text,markup=kw.get("reply_markup")))
        return result

    def callback(self,data,message=None,uid=None):
        uid=self.uid if uid is None else uid
        return SimpleNamespace(data=data,message=message or self.message(),
                               from_user=SimpleNamespace(id=uid,is_bot=False),answer=AsyncMock())

    async def click(self,data,message=None,uid=None,lang="en"):
        event=self.callback(data,message,uid)
        await reviews.on_callback(event,lang)
        return event

    def find(self,prefix):
        result=self.sent[-1]
        button=next(b for b in buttons(result.markup) if b.callback_data.startswith(prefix))
        return button.callback_data,result.message


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp=tempfile.TemporaryDirectory(prefix="antiscam-review-test-")
        self.addCleanup(temp.cleanup)
        path_patch=patch.object(storage,"DB_PATH",Path(temp.name)/"reviews.db")
        owner_patch=patch.object(billing,"ADMIN_ID",OWNER)
        for p in (path_patch,owner_patch):
            p.start();self.addCleanup(p.stop)
        reviews.sessions.items.clear()
        self.addCleanup(reviews.sessions.items.clear)
        await storage.init();await payment_store.init();await admin_roles.init();await reviews.init()

    async def purchase(self,uid):
        quote=await payment_store.create_invoice(uid,1,100)
        self.assertTrue(await payment_store.approve_prepaid(quote,uid,100))
        self.assertIsNotNone(await payment_store.accept_prepaid(quote,uid,100,f"charge-{uid}"))

    async def test_real_receipts_only_and_refund_badge_recomputed(self):
        # Fake entitlements, unresolved successful events, and quotes are not receipts.
        await storage.grant_premium(BUYER,1,"days")
        await payment_store.create_invoice(BUYER,1,100)
        await payment_store.record_unverified("unmatched",BUYER,"XTR",100,"bad")
        self.assertFalse(await reviews.has_paid(BUYER))
        self.assertFalse(await reviews._save_confirmed(BUYER,5,"Great",time.time()))
        await self.purchase(BUYER)
        self.assertTrue(await reviews.has_paid(BUYER))
        self.assertTrue(await reviews._save_confirmed(BUYER,2,"Slow to credit",time.time()))
        counts,total,items=await reviews.public_page()
        self.assertEqual((counts,total),({2:1},1));self.assertTrue(items[0].paid)
        self.assertEqual(items[0].text,"")
        row=(await storage.recent_payments())[0]
        self.assertEqual(row[1],BUYER)
        self.assertTrue((await payment_store.refund_entitlement(row[0]))[0])
        self.assertFalse(await reviews.has_paid(BUYER))
        counts,total,items=await reviews.public_page()
        self.assertEqual((counts,total),({2:1},1));self.assertFalse(items[0].paid)
        # Existing reviewer may change their experience after refund, but cannot create a fresh row.
        self.assertTrue(await reviews._save_confirmed(BUYER,1,"Refund completed",time.time()))
        self.assertTrue(await reviews._delete_own(BUYER,(await reviews.own_review(BUYER))[3]))
        self.assertFalse(await reviews._save_confirmed(BUYER,5,"Another review",time.time()))

    async def test_moderation_never_filters_or_rewrites_ratings(self):
        for uid,rating,text in ((BUYER,1,"I had a problem"),(SECOND,3,"Middle result"),(THIRD,5,"Great experience")):
            await self.purchase(uid)
            self.assertTrue(await reviews._save_confirmed(uid,rating,text,time.time()))
        await admin_roles.grant_role(OWNER,SECOND)
        rows=await storage._rows("SELECT user_id,id,revision FROM premium_reviews ORDER BY rating")
        review_id,rev=rows[0][1:]
        self.assertFalse(await reviews._moderate(SECOND,review_id,rev,"show"))
        self.assertTrue(await reviews._moderate(OWNER,review_id,rev,"show"))
        self.assertFalse(await reviews._moderate(OWNER,review_id,rev,"hide")) # stale rev
        self.assertTrue(await reviews._moderate(OWNER,rows[2][1],rows[2][2],"hide"))
        counts,total,items=await reviews.public_page()
        self.assertEqual(counts,{1:1,3:1,5:1});self.assertEqual(total,3)
        lookup={item.rating:item for item in items}
        self.assertEqual(lookup[1].text,"I had a problem") # negative review is equally eligible
        self.assertEqual(lookup[3].text,"");self.assertEqual(lookup[5].text,"")
        for item in items:
            self.assertEqual(set(vars(item)),{"rating","text","paid"})
        self.assertTrue(await reviews._save_confirmed(BUYER,2,"Changed after update",time.time()))
        counts,total,items=await reviews.public_page()
        self.assertEqual(counts,{2:1,3:1,5:1});self.assertEqual(total,3)
        self.assertEqual(next(r for r in items if r.rating==2).text,"")
        await reviews.init()
        self.assertEqual((await reviews.public_page())[1],3)

    async def test_bound_private_consent_before_publication(self):
        await self.purchase(BUYER)
        chat=Chat(BUYER)
        await chat.click("reviews:write")
        rate,rate_msg=chat.find("reviews:rate:")
        self.assertTrue(rate.endswith(":1"))
        await chat.click(rate,rate_msg,uid=SECOND)
        self.assertEqual(len(chat.sent),1)
        foreign=Chat(SECOND)
        await foreign.click(rate,foreign.message(number=rate_msg.message_id))
        self.assertEqual(len(foreign.sent),0)
        await chat.click(rate,chat.message(number=rate_msg.message_id+20))
        self.assertEqual(len(chat.sent),1)
        await chat.click(rate,rate_msg)
        prompt=chat.sent[-1].message
        wrong_chat=chat.message(text="Cross chat",uid=BUYER,chat_id=-1,chat_type=ChatType.GROUP)
        self.assertFalse(await reviews.handle_input(wrong_chat,"en"))
        self.assertFalse(await reviews.handle_input(chat.message(text="Previous event",number=prompt.message_id-1),"en"))
        self.assertTrue(await reviews.handle_input(chat.message(text="My <b>Premium</b> worked"),"en"))
        self.assertIn("&lt;b&gt;Premium&lt;/b&gt;",chat.sent[-1].text)
        self.assertIsNone(await reviews.own_review(BUYER));self.assertEqual((await reviews.public_page())[1],0)
        data,consent=chat.find("reviews:publish:")
        self.assertLessEqual(len(data.encode()),64)
        await foreign.click(data,foreign.message(number=consent.message_id))
        await chat.click(data,chat.message(number=consent.message_id+1))
        self.assertIsNone(await reviews.own_review(BUYER))
        await chat.click(data,consent)
        self.assertEqual((await reviews.own_review(BUYER))[0],1)
        await chat.click(data,consent) # replay must not publish twice or change revision
        self.assertEqual((await reviews.public_page())[1],1)
        await foreign.click("reviews:home")
        text=foreign.sent[-1].text
        self.assertIn("Purchase verified",text);self.assertNotIn("Premium&lt;/b&gt;",text);self.assertNotIn(str(BUYER),text)
        rid,revision=(await storage._rows("SELECT id,revision FROM premium_reviews"))[0]
        self.assertTrue(await reviews._moderate(OWNER,rid,revision,"show"))
        await foreign.click("reviews:home")
        text=foreign.sent[-1].text
        self.assertIn("&lt;b&gt;Premium&lt;/b&gt;",text);self.assertNotIn(str(BUYER),text);self.assertNotIn("charge-",text)

    async def test_invalid_input_rebinds_skip_cancel_and_does_not_save(self):
        await self.purchase(BUYER)
        chat=Chat(BUYER)
        await chat.click("reviews:write")
        rate,rate_msg=chat.find("reviews:rate:")
        await chat.click(rate,rate_msg)
        oldskip,oldprompt=chat.find("reviews:skip:")
        self.assertTrue(await reviews.handle_input(chat.message(text="email me at user@example.com"),"en"))
        self.assertIn("Remove links",chat.sent[-1].text)
        skip,newprompt=chat.find("reviews:skip:")
        self.assertNotEqual(skip,oldskip)
        await chat.click(oldskip,oldprompt)
        self.assertEqual(chat.sent[-1].message.message_id,newprompt.message_id)
        await chat.click(skip,newprompt)
        publish,preview=chat.find("reviews:publish:")
        self.assertIn("No text",chat.sent[-1].text)
        reviews.cancel_input(BUYER)
        await chat.click(publish,preview)
        self.assertIsNone(await reviews.own_review(BUYER))

    async def test_owner_only_moderation_ui_and_delete_own_confirmation(self):
        await self.purchase(BUYER)
        await reviews._save_confirmed(BUYER,5,"Good experience",time.time())
        await admin_roles.grant_role(OWNER,SECOND)
        delegate=Chat(SECOND)
        call=await delegate.click("reviews:owner")
        call.answer.assert_awaited_once();self.assertEqual(delegate.sent,[])
        admin=Chat(OWNER)
        await admin.click("reviews:owner")
        pending,menu=admin.find("reviews:modlist:pending:")
        await admin.click(pending,menu)
        show,modmsg=admin.find("reviews:mod:show:")
        await delegate.click(show,delegate.message())
        self.assertEqual((await reviews.own_review(BUYER))[2],"pending")
        await admin.click(show,modmsg)
        self.assertEqual((await reviews.own_review(BUYER))[2],"visible")
        buyer=Chat(BUYER)
        await buyer.click("reviews:delete")
        erase,confirmation=buyer.find("reviews:erase:")
        await buyer.click(erase,buyer.message(number=confirmation.message_id+1));self.assertIsNotNone(await reviews.own_review(BUYER))
        await delegate.click(erase,delegate.message(number=confirmation.message_id));self.assertIsNotNone(await reviews.own_review(BUYER))
        await buyer.click(erase,confirmation)
        self.assertIsNone(await reviews.own_review(BUYER));self.assertEqual((await reviews.public_page())[1],0)
        await buyer.click(erase,confirmation)
        self.assertEqual((await reviews.public_page())[1],0)

    async def test_public_page_all_languages_and_no_purchase_button(self):
        outsider=Chat(SECOND)
        labels=set(reviews.COPY["en"])
        for lang,t in reviews.COPY.items():
            self.assertEqual(set(t),labels)
            await outsider.click("reviews:home",lang=lang)
            self.assertIn(t["title"],outsider.sent[-1].text)
            self.assertIn(t["need_paid"],outsider.sent[-1].text)
            self.assertNotIn("reviews:write",[b.callback_data for b in buttons(outsider.sent[-1].markup)])
        await outsider.click("reviews:write")
        self.assertIsNone(reviews.sessions.get(SECOND,"rate"))

    async def test_paginated_distribution_includes_pending_hidden_and_rating_only(self):
        base=time.time()
        for i in range(12):
            uid=BUYER+i
            await self.purchase(uid)
            rating=i%5+1
            body="Consented experience" if i%3 else ""
            self.assertTrue(await reviews._save_confirmed(uid,rating,body,base+i))
        rows=await storage._rows("SELECT user_id,id,revision FROM premium_reviews WHERE text_state='pending' ORDER BY updated_at")
        self.assertTrue(await reviews._moderate(OWNER,rows[0][1],rows[0][2],"show"))
        self.assertTrue(await reviews._moderate(OWNER,rows[-1][1],rows[-1][2],"hide"))
        combined=[]
        for page in range(3):
            counts,total,items=await reviews.public_page(page)
            self.assertEqual((counts,total),({1:3,2:3,3:2,4:2,5:2},12))
            combined.extend(item.rating for item in items)
            for item in items:
                self.assertEqual(set(vars(item)),{"rating","text","paid"})
        self.assertEqual(combined,[i%5+1 for i in reversed(range(12))])
        self.assertEqual((await reviews.public_page(reviews.MAX_PAGE))[2],[])
        public=Chat(9999999)
        for lang,t in reviews.COPY.items():
            # A stale or forged far-out page clamps to the actual last page before the SQL offset.
            await public.click(f"reviews:page:{reviews.MAX_PAGE}",lang=lang)
            msg=public.sent[-1]
            self.assertIn(t["page_info"].format(page=3,pages=3,first=11,last=12,total=12),msg.text)
            self.assertIn(t["order"],msg.text)
            self.assertIn("5★  ■■□□□□□□□□  2 (16.7%)",msg.text)
            self.assertIn("1★  ■■□□□□□□□□  3 (25.0%)",msg.text)
            self.assertIn(t["public_no_text"],msg.text)
            callbacks={b.callback_data for b in buttons(msg.markup)}
            self.assertIn("reviews:page:1",callbacks)
            self.assertNotIn("reviews:page:3",callbacks)
            self.assertNotIn(str(BUYER),msg.text)
        # Deleting the two rows on the last page must bring a stale page button back
        # to the new final page, instead of unexpectedly resetting to the beginning.
        for uid in (BUYER,BUYER+1):
            self.assertTrue(await reviews._delete_own(uid,(await reviews.own_review(uid))[3]))
        await public.click("reviews:page:2")
        self.assertIn("Page 2 of 2",public.sent[-1].text)

    async def test_private_my_review_and_keep_text_preserves_status(self):
        await self.purchase(BUYER)
        self.assertTrue(await reviews._save_confirmed(BUYER,1,"Initial experience",time.time()))
        rid,revision=(await storage._rows("SELECT id,revision FROM premium_reviews"))[0]
        self.assertTrue(await reviews._moderate(OWNER,rid,revision,"show"))
        chat=Chat(BUYER)
        outsider=Chat(SECOND)
        await chat.click("reviews:home")
        mine,home=chat.find("reviews:mine")
        await outsider.click(mine)
        self.assertNotIn(reviews.COPY["en"]["mine_title"],outsider.sent[-1].text)
        await chat.click(mine,home)
        self.assertIn("Your Premium review",chat.sent[-1].text)
        self.assertIn("Initial experience",chat.sent[-1].text)
        self.assertIn("Text published",chat.sent[-1].text)
        await chat.click("reviews:write")
        self.assertIn("Current rating: 1/5",chat.sent[-1].text)
        row=chat.sent[-1]
        rate=next(b.callback_data for b in buttons(row.markup) if b.callback_data.endswith(":4"))
        await chat.click(rate,row.message)
        self.assertIn("Initial experience",chat.sent[-1].text)
        keep,prompt=chat.find("reviews:keep:")
        await chat.click(keep,prompt)
        publish,preview=chat.find("reviews:publish:")
        self.assertIn("Initial experience",chat.sent[-1].text)
        self.assertEqual((await reviews.own_review(BUYER))[:3],(1,"Initial experience","visible"))
        await chat.click(publish,preview)
        self.assertEqual((await reviews.own_review(BUYER))[:3],(4,"Initial experience","visible"))
        self.assertIn("Review saved",chat.sent[-1].text)
        self.assertIn("Text published",chat.sent[-1].text)
        self.assertEqual((await reviews.public_page())[2][0].text,"Initial experience")
        # A changed text requires fresh moderation; a hidden text never becomes visible
        # just because the user changes their rating while retaining the same text.
        self.assertTrue(await reviews._save_confirmed(BUYER,4,"Edited experience",time.time()))
        self.assertEqual((await reviews.own_review(BUYER))[2],"pending")
        self.assertEqual((await reviews.public_page())[2][0].text,"")
        self.assertTrue(await reviews._moderate(OWNER,rid,(await reviews.own_review(BUYER))[3],"hide"))
        self.assertTrue(await reviews._save_confirmed(BUYER,2,"Edited experience",time.time()))
        self.assertEqual((await reviews.own_review(BUYER))[:3],(2,"Edited experience","hidden"))
        self.assertEqual((await reviews.public_page())[0],{2:1})
        self.assertTrue(await reviews._save_confirmed(BUYER,3,"",time.time()))
        await chat.click("reviews:mine")
        self.assertIn("Rating without text",chat.sent[-1].text)
        self.assertNotIn("Edited experience",chat.sent[-1].text)

    async def test_edit_preview_invalidated_by_moderation_or_deletion(self):
        await self.purchase(BUYER)
        self.assertTrue(await reviews._save_confirmed(BUYER,3,"Original experience",time.time()))
        chat=Chat(BUYER)
        await chat.click("reviews:write")
        rate,row=chat.find("reviews:rate:")
        await chat.click(rate,row)
        keep,row=chat.find("reviews:keep:")
        await chat.click(keep,row)
        publish,preview=chat.find("reviews:publish:")
        rid,revision=(await storage._rows("SELECT id,revision FROM premium_reviews"))[0]
        self.assertTrue(await reviews._moderate(OWNER,rid,revision,"hide"))
        call=await chat.click(publish,preview)
        self.assertTrue(call.answer.await_args.kwargs.get("show_alert"))
        self.assertEqual((await reviews.own_review(BUYER))[:3],(3,"Original experience","hidden"))
        # Deleted review is not resurrected by a previously issued edit/consent preview.
        await chat.click("reviews:write")
        rate,row=chat.find("reviews:rate:")
        await chat.click(rate,row)
        keep,row=chat.find("reviews:keep:")
        await chat.click(keep,row)
        publish,preview=chat.find("reviews:publish:")
        self.assertTrue(await reviews._delete_own(BUYER,(await reviews.own_review(BUYER))[3]))
        await chat.click(publish,preview)
        self.assertIsNone(await reviews.own_review(BUYER))
        self.assertEqual((await reviews.public_page())[1],0)

    async def test_full_page_fits_telegram_with_maximum_emoji_text(self):
        body="😀"*reviews.MAX_TEXT
        for i in range(reviews.PAGE_SIZE):
            uid=BUYER+i
            await self.purchase(uid)
            self.assertTrue(await reviews._save_confirmed(uid,5,body,time.time()))
            rid,revision=(await storage._rows("SELECT id,revision FROM premium_reviews WHERE user_id=?",uid))[0]
            self.assertTrue(await reviews._moderate(OWNER,rid,revision,"show"))
        buyer=Chat(BUYER)
        for lang,t in reviews.COPY.items():
            await buyer.click("reviews:home",lang=lang)
            result=buyer.sent[-1]
            # Telegram's message limit is applied after HTML parsing; astral code
            # points take two UTF-16 code units, so check the conservative size too.
            text=unescape(re.sub(r"<[^>]+>","",result.text))
            self.assertLessEqual(len(text.encode("utf-16-le"))//2,4096,lang)
            self.assertEqual(text.count("😀"),reviews.MAX_TEXT*reviews.PAGE_SIZE)
            self.assertTrue(all(len(b.callback_data.encode())<=64 for b in buttons(result.markup)))

    async def test_owner_queue_stays_on_current_page_after_moderating(self):
        base=time.time()
        for i in range(6):
            uid=BUYER+i
            await self.purchase(uid)
            self.assertTrue(await reviews._save_confirmed(uid,i%5+1,"Feedback for Premium",base+i))
        owner=Chat(OWNER)
        await owner.click("reviews:modlist:pending:1")
        current=owner.sent[-1]
        self.assertIn("Page 2 of 2",current.text)
        data,msg=owner.find("reviews:mod:show:")
        self.assertTrue(data.endswith(":p:1"));self.assertLessEqual(len(data.encode()),64)
        await owner.click(data,msg)
        self.assertIn("Page 2 of 2",owner.sent[-1].text)
        self.assertIn("Texts: 5",owner.sent[-1].text)
        hide,msg=owner.find("reviews:mod:hide:")
        await owner.click(hide,msg)
        # Last pending page disappeared after moderation, so return to final valid page.
        self.assertIn("Page 1 of 1",owner.sent[-1].text)
        self.assertIn("Texts: 4",owner.sent[-1].text)
        choices={b.callback_data for b in buttons(owner.sent[-1].markup)}
        self.assertTrue({"reviews:modlist:pending:0","reviews:modlist:visible:0","reviews:modlist:hidden:0"}<=choices)
        self.assertEqual((await reviews.public_page())[1],6)
        # Older already-issued buttons without navigation context still work.
        old_id,old_revision=(await storage._rows("SELECT id,revision FROM premium_reviews WHERE text_state='pending' LIMIT 1"))[0]
        await owner.click(f"reviews:mod:show:{old_id}:{old_revision}")
        self.assertEqual((await storage._rows("SELECT text_state FROM premium_reviews WHERE id=?",old_id))[0][0],"visible")
        max_callback=f"reviews:mod:show:{2**63-1}:{'a'*16}:p:{reviews.MAX_PAGE}"
        self.assertLessEqual(len(max_callback.encode()),64)


class ReviewValidation(unittest.TestCase):
    def test_bounds_and_contact_check(self):
        self.assertEqual(reviews.normalize_text("  Хорошо   работает 👍 "),"Хорошо работает 👍")
        self.assertEqual(reviews.normalize_text("Precio correcto, funcionó bien."),"Precio correcto, funcionó bien.")
        for text in ("", "x"*(reviews.MAX_TEXT+1),"https://example.com", "@someone", "x@x.org", "123-456-7890", "example.com", "ｅｘａｍｐｌｅ．ｃｏｍ", "hello\u202e world", "user\u200b@example.com"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    reviews.normalize_text(text)

    def test_sessions_expire_and_bind_once(self):
        ts=[0.0]
        s=reviews.Sessions(clock=lambda:ts[0]);draft=s.start(BUYER,"confirm",rating=5)
        self.assertIsNone(s.consume(BUYER,"confirm",draft.token,2))
        self.assertTrue(s.bind(BUYER,draft,2));self.assertFalse(s.bind(BUYER,draft,3))
        self.assertIsNone(s.consume(SECOND,"confirm",draft.token,2))
        self.assertIsNone(s.consume(BUYER,"confirm",draft.token,3))
        ts[0]+=reviews.SESSION_TTL+1
        self.assertIsNone(s.consume(BUYER,"confirm",draft.token,2))
        new=s.start(BUYER,"confirm",rating=5);self.assertTrue(s.bind(BUYER,new,4))
        self.assertIs(s.consume(BUYER,"confirm",new.token,4),new)
        self.assertIsNone(s.consume(BUYER,"confirm",new.token,4))


if __name__=="__main__":
    unittest.main()
