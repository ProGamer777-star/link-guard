"""Offline Premium review tests: real temporary SQLite, no Telegram/network calls."""
import tempfile
import time
import unittest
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
