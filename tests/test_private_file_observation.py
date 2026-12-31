"""Existing private scanner facts, a local SHA-256 copy fallback, and unchanged passive alerts."""
import hashlib
import io
import zipfile
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs,urlsplit

from aiogram.types import BusinessConnection,Chat,Document,Message,Update
import archive_scan
import checker
import file_context
import main
import storage
from test_night_routing import ALICE,BOB,GROUP,DispatcherFixture,actions

DIGEST=hashlib.sha256(b"local deterministic observation fixture").hexdigest()


class PrivateFileObservation(DispatcherFixture):
    @staticmethod
    def photo(calls):
        view,=[m for m in calls if m.__api_method__=="sendPhoto"]
        return view

    async def put_document(self, *, uid=ALICE, chat_id=None, size=1, business=None):
        chat_id=uid if chat_id is None else chat_id
        message=Message(message_id=self.session.allocate(),chat=Chat(id=chat_id,type="private" if chat_id>0 else "supergroup",
                                                                      first_name="Synthetic contact" if chat_id>0 else None),
                        from_user=self.user(uid),date=datetime.now(timezone.utc),business_connection_id=business,
                        document=Document(file_id="offline-doc",file_unique_id="offline-doc",file_name="local.zip",
                                          file_size=size,mime_type="application/zip"))
        start=len(self.session.calls)
        self.update_id+=1
        await main.dp.feed_update(self.bot,Update(update_id=self.update_id,**(
            {"business_message":message} if business else {"message":message})))
        return self.session.calls[start:]

    async def test_real_benign_archive_hash_matches_bytes_and_copy_uses_observed_digest(self):
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,"w") as archive:
            archive.writestr("note.txt","Local benign bytes.")
        data=payload.getvalue()
        expected=hashlib.sha256(data).hexdigest()
        async def offline_download(_id,*,destination):
            destination.write(data)
        with patch.object(main,"miniapp_url",None), patch.object(main,"VT_KEY",""), \
             patch.object(self.bot,"download",side_effect=offline_download) as download:
            view=self.photo(await self.put_document(size=len(data)))
        self.assertIn(f"SHA-256: <code>{expected}</code>",view.caption)
        self.assertIn("Scope: static inspection completed",view.caption)
        self.assertIn("SHA-256 reputation: no available information",view.caption)
        self.assertIn(main.TEXTS["en"]["safe"],view.caption)
        copy,=[b.copy_text for row in view.reply_markup.inline_keyboard for b in row if b.copy_text]
        self.assertEqual(copy.text,expected)
        self.assertLessEqual(len(view.reply_markup.inline_keyboard),3)
        download.assert_awaited_once()
        self.assertEqual(await storage.used_today(ALICE),1)

    async def test_observed_stats_only_never_invent_missing_zero_or_clean_verdict(self):
        result=checker.FileResult(name="local.zip",sha256=DIGEST,
                                   inspection=archive_scan.Inspection(issues={"archive_encrypted"}),
                                   vt_stats={"malicious":2,"suspicious":0,"harmless":True,
                                             "undetected":7,"timeout":-1,"phishing":100001})
        flags=[("warning","archive_encrypted",{}),("critical","vt_file",{"n":2})]
        result.flags=flags
        for lang,t in main.TEXTS.items():
            copy=t["file_observation"]
            caption=main.private_result_caption(lang,"danger",result,"<b>Risk fixture</b>")
            self.assertIn(copy["coverage"].format(scope=copy["partial"]),caption)
            self.assertIn(f"SHA-256: <code>{DIGEST}</code>",caption)
            self.assertIn(copy["reputation"].format(counts=" · ".join([
                f'{copy["malicious"]}: 2',f'{copy["suspicious"]}: 0',f'{copy["undetected"]}: 7'])),caption)
            self.assertNotIn(f'{copy["harmless"]}:',caption)
            self.assertNotIn(f'{copy["timeout"]}:',caption)
            self.assertNotIn(f'{copy["phishing"]}:',caption)
            self.assertIn(t["scan_next"]["incomplete_file"],caption)

    async def test_no_digest_no_reputation_claim_and_no_copy_button(self):
        for invalid in ("","bad-fingerprint","A"*64,"a"*63):
            item=checker.FileResult(name="local.zip",sha256=invalid,vt_stats={"malicious":9})
            copy=main.TEXTS["en"]["file_observation"]
            caption=main.private_result_caption("en","unknown",item,"Fixture")
            self.assertIn("Scope: metadata only",caption)
            self.assertIn(copy["hash_missing"],caption)
            self.assertNotIn("malicious: 9",caption)
            self.assertNotIn("SHA-256: <code>",caption)
            with patch.object(main,"miniapp_url",None):
                markup=main.result_navigation(ALICE,"en","unknown",False,item)
            self.assertFalse(any(b.copy_text for row in markup.inline_keyboard for b in row))

    async def test_hash_without_content_is_explicitly_hash_metadata_and_not_a_safety_promise(self):
        item=checker.FileResult(name="local.zip",sha256=DIGEST,vt_stats={"malicious":0,"undetected":5})
        caption=main.private_result_caption("en","unknown",item,"Incomplete fixture")
        self.assertIn("metadata and SHA-256; content not inspected",caption)
        self.assertIn("malicious: 0",caption)
        self.assertIn("undetected: 5",caption)
        self.assertIn(main.TEXTS["en"]["scan_next"]["incomplete_file"],caption)
        self.assertNotIn(main.TEXTS["en"]["scan_next"]["safe_scope"],caption)

    async def test_web_handoff_preserves_opaque_context_instead_of_duplicate_copy_button(self):
        item=checker.FileResult(name="private.zip",sha256=DIGEST)
        with patch.object(main,"miniapp_url","https://example.test/"), patch.object(file_context,"contexts",file_context.Contexts()):
            markup=main.result_navigation(ALICE,"en","unknown",False,item)
            web,=[b.web_app for row in markup.inline_keyboard for b in row if b.web_app]
            token=parse_qs(urlsplit(web.url).query)["file"][0]
            self.assertIsNotNone(file_context.contexts.get(ALICE,token))
            self.assertIsNone(file_context.contexts.get(BOB,token))
            self.assertNotIn(DIGEST,web.url)
            self.assertNotIn(item.name,web.url)
            self.assertFalse(any(b.copy_text for row in markup.inline_keyboard for b in row))

    async def test_near_caption_limit_never_removes_original_warnings_or_splits_html(self):
        item=checker.FileResult(name="local.zip",sha256=DIGEST)
        original="<b>"+"🚨"*507+"</b>"
        self.assertEqual(len(original.encode("utf-16-le"))//2,1021)
        self.assertEqual(main.private_result_caption("en","danger",item,original),original)
        with patch.object(main,"miniapp_url",None):
            markup=main.result_navigation(ALICE,"en","danger",True,item)
        self.assertTrue(any(b.copy_text and b.copy_text.text==DIGEST for row in markup.inline_keyboard for b in row))
        self.assertLessEqual(len(markup.inline_keyboard),3)

    async def test_group_and_business_file_alerts_never_include_new_private_hash_or_copy(self):
        result=checker.FileResult(name="local.zip",sha256=DIGEST,mime="application/zip",size=1,
                                  flags=[("critical","archive_finding_double_ext",{})])
        expected=main.format_file_result(result,"en")
        self.assertNotIn(DIGEST,expected)
        with patch.object(main,"check_file",AsyncMock(return_value=result)):
            view=self.photo(await self.put_document(chat_id=GROUP))
        self.assertEqual(view.caption,expected)
        self.assertIsNone(view.reply_markup)

        await storage.grant_premium(ALICE,1,"days")
        await storage.save_user(ALICE,"alert_mode","me")
        connection=BusinessConnection(id="offline-file-observe",user=self.user(ALICE),user_chat_id=ALICE,
                                      date=datetime.now(timezone.utc),is_enabled=True)
        main.cache_connection(connection)
        with patch.object(main,"check_file",AsyncMock(return_value=result)):
            alert=self.photo(await self.put_document(uid=BOB,business=connection.id))
        self.assertEqual(alert.caption,main.TEXTS["en"]["from_chat"].format(name="Synthetic contact")+"\n"+expected)
        self.assertIsNone(alert.reply_markup)
        self.assertNotIn(DIGEST,alert.caption)
