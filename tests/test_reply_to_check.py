"""Recheck an explicitly selected own Telegram message, offline real dispatcher."""
import io
import zipfile
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram.types import Chat, Document, Message, PhotoSize, Update
import billing
import checker
import consent
import main
import menu_ui
import storage
from test_night_routing import ALICE, BOB, BOT_ID, GROUP, TARGET, DispatcherFixture, actions

URL = "https://synthetic.test/path"


def report(calls):
    sent=[m for m in calls if m.__api_method__ in {"sendPhoto","sendMessage"}]
    if len(sent)!=1:
        raise AssertionError(f"Expected one response, found {len(sent)}")
    view=sent[0]
    return getattr(view,"caption",None) or getattr(view,"text",""), view


class ReplyToCheck(DispatcherFixture):
    def source(self, *, uid=ALICE, chat_id=None, author=True, **kwargs):
        chat_id = uid if chat_id is None else chat_id
        message_id = kwargs.pop("message_id", self.session.allocate())
        return Message(message_id=message_id,chat=Chat(id=chat_id,type="private" if chat_id>0 else "supergroup"),
                       date=datetime.now(timezone.utc),from_user=self.user(uid) if author else None,**kwargs)

    async def command(self, source, *, uid=ALICE, chat_id=None, text="/check", business=False):
        chat_id=uid if chat_id is None else chat_id
        self.update_id+=1
        kwargs={"business_connection_id":"synthetic-connected-chat"} if business else {}
        msg=Message(message_id=self.session.allocate(),chat=Chat(id=chat_id,type="private" if chat_id>0 else "supergroup"),
                    from_user=self.user(uid),text=text,date=datetime.now(timezone.utc),reply_to_message=source,**kwargs)
        start=len(self.session.calls)
        await main.dp.feed_update(self.bot,Update(update_id=self.update_id,**({"business_message":msg} if business else {"message":msg})))
        return self.session.calls[start:]

    async def test_reply_to_real_benign_archive_checks_existing_file_once_without_resending_it(self):
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,"w") as archive:
            archive.writestr("notes.txt","Local benign test.")
        data=payload.getvalue()
        source=self.source(document=Document(file_id="offline-archive",file_unique_id="offline-archive",
                                             file_name="notes.zip",mime_type="application/zip",file_size=len(data)))
        async def offline_download(_id,*,destination):
            destination.write(data)
        await self.feed_message(ALICE,"/start")
        with patch.object(main,"VT_KEY",""), patch.object(self.bot,"download",side_effect=offline_download) as download:
            calls=await self.command(source)
            caption, view=report(calls)
            self.assertEqual(view.__api_method__,"sendPhoto")
            self.assertIn(main.TEXTS["en"]["safe"],caption)
            self.assertIn("notes.zip",caption)
            self.assertTrue({"screen:checks","menu_new"}<=actions(view))
            download.assert_awaited_once()
            self.assertEqual(download.await_args.args[0],"offline-archive")
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(await storage._rows("SELECT target,verdict,kind FROM checks WHERE user_id = ?",ALICE),
                         [("notes.zip","safe","file")])
        self.assertNotIn(source.message_id,[m.message_id for m in calls if m.__api_method__=="deleteMessage"])

    async def test_reply_to_large_document_remains_metadata_only_at_telegram_download_limit(self):
        size=checker.MAX_DOWNLOAD+1
        source=self.source(document=Document(file_id="offline-large",file_unique_id="offline-large",file_name="big.zip",
                                             mime_type="application/zip",file_size=size))
        with patch.object(self.bot,"download",AsyncMock()) as download, patch.object(main,"VT_KEY",""):
            caption, view=report(await self.command(source))
            download.assert_not_awaited()
        self.assertEqual(view.__api_method__,"sendMessage")
        self.assertIn(main.TEXTS["en"]["file_flags"]["incomplete_title"],caption)
        self.assertIn("screen:file_report_key",actions(view))
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(await storage._rows("SELECT kind,verdict FROM checks WHERE user_id = ?",ALICE),[("file","unknown")])

    async def test_reply_link_uses_original_url_once_and_has_exact_history_provenance(self):
        source=self.source(text=URL)
        result=checker.CheckResult("synthetic.test","synthetic.test","synthetic.test","synthetic.test",
                                   flags=[checker.Flag("warning","check_incomplete","Synthetic incomplete check")])
        with patch.object(main,"analyze_url",AsyncMock(return_value=result)) as analyze:
            caption,_=report(await self.command(source))
        self.assertIn("synthetic.test",caption)
        analyze.assert_awaited_once()
        self.assertEqual(analyze.await_args.args[0],URL)
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(await storage._rows("SELECT kind FROM checks WHERE user_id = ?",ALICE),[("link",)])

    async def test_reply_to_owned_photo_uses_existing_qr_decoder(self):
        source=self.source(photo=[PhotoSize(file_id="offline-qr",file_unique_id="offline-qr",width=100,height=100,file_size=10)])
        async def offline_download(_id,*,destination):
            destination.write(b"synthetic-photo")
        result=checker.CheckResult("synthetic.test","synthetic.test","synthetic.test","synthetic.test",
                                   flags=[checker.Flag("warning","check_incomplete","Synthetic incomplete check")])
        with patch.object(self.bot,"download",side_effect=offline_download) as download, \
             patch.object(main,"scan_qr",return_value=([URL],True)) as decode, \
             patch.object(main,"analyze_url",AsyncMock(return_value=result)) as analyze:
            caption,_=report(await self.command(source))
        self.assertIn("synthetic.test",caption)
        self.assertEqual(download.await_count,1)
        decode.assert_called_once()
        analyze.assert_awaited_once()
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(await storage._rows("SELECT kind FROM checks WHERE user_id = ?",ALICE),[("qr",)])

    async def test_foreign_bot_business_unsupported_and_malformed_replies_only_show_guidance(self):
        foreign=self.source(uid=BOB,chat_id=ALICE,text=URL)
        wrong_chat=self.source(uid=ALICE,chat_id=BOB,text=URL)
        source_bot=self.source(text=URL).model_copy(update={"from_user":self.session.identity})
        business=self.source(text=URL,business_connection_id="offline-business")
        group=self.source(uid=ALICE,chat_id=GROUP,text=URL)
        senderless=self.source(author=False,text=URL)
        paragraph=self.source(text="Ordinary unsupported text.")
        pure_scam=self.source(text="Пришли код подтверждения. Synthetic unsupported text.")
        bad_doc=self.source(document=Document(file_id="",file_unique_id="bad",file_name="bad.zip",file_size=10))
        bad_size=self.source(document=Document(file_id="offline",file_unique_id="bad-size",file_name="bad.zip",file_size=-1))
        bad_photo=self.source(photo=[PhotoSize(file_id=" ",file_unique_id="bad",width=100,height=100)],caption=URL)
        future=self.source(message_id=self.session.mid+10000,text=URL)
        zero=self.source(message_id=0,text=URL)
        with patch.object(billing,"take_check",AsyncMock()) as quota, \
             patch.object(main,"reports",side_effect=AssertionError("foreign/unsupported reply scanned")) as scan:
            for source in (foreign,wrong_chat,source_bot,business,group,senderless,paragraph,pure_scam,
                           bad_doc,bad_size,bad_photo,future,zero):
                caption, view=report(await self.command(source))
                self.assertIn(main.TEXTS["en"]["shortcuts"]["reply_hint"],caption)
                self.assertIn("screen:file",actions(view))
                self.assertNotIn("Synthetic unsupported",caption)
                self.assertNotIn("synthetic.test/path",caption)
            quota.assert_not_awaited()
            scan.assert_not_called()
        self.assertEqual(await storage.history(ALICE),({},[]))

    async def test_explicit_tool_arg_and_no_reply_preserve_original_shortcut_behavior(self):
        source=self.source(text=URL)
        with patch.object(billing,"take_check",AsyncMock()) as quota, \
             patch.object(main,"reports",side_effect=AssertionError("tool shortcut started a check")):
            caption,_=report(await self.command(source,text="/check file"))
            self.assertEqual(caption,main.screen("file","en")[1])
            caption,view=report(await self.command(None))
            self.assertEqual(caption,main.screen("checks","en")[1])
            self.assertIn("screen:qr",actions(view))
            quota.assert_not_awaited()

    async def test_gate_and_group_business_messages_cannot_recheck_an_attachment(self):
        source=self.source(uid=TARGET,text=URL)
        with patch.object(billing,"take_check",AsyncMock()) as quota, \
             patch.object(main,"reports",side_effect=AssertionError("onboarding or public recheck bypassed")):
            calls=await self.command(source,uid=TARGET)
            self.assertTrue(any(action.startswith("legal:") for m in calls for action in actions(m)))
            await consent.record_decision(TARGET,True)
            calls=await self.command(source,uid=TARGET)
            self.assertTrue(any(m.__api_method__=="sendPhoto" for m in calls))
            group_source=self.source(uid=ALICE,chat_id=GROUP,text=URL)
            self.assertEqual(await self.command(group_source,chat_id=GROUP),[])
            business_source=self.source(uid=ALICE,text=URL)
            self.assertEqual(await self.command(business_source,business=True),[])
            quota.assert_not_awaited()
        self.assertEqual(await storage.used_today(TARGET),0)

    async def test_recheck_failure_is_one_attempt_and_not_an_automatic_retry(self):
        source=self.source(text=URL)
        with patch.object(main,"analyze_url",AsyncMock(side_effect=RuntimeError("Synthetic outage"))) as analyze:
            caption,view=report(await self.command(source))
        self.assertEqual(view.__api_method__,"sendMessage")
        self.assertIn(main.TEXTS["en"]["check_failed"],caption)
        analyze.assert_awaited_once()
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(await storage.history(ALICE),({},[]))
