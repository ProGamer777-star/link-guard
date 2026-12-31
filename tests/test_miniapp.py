"""Offline Mini App tests: HMAC, shared SQLite consent, quotas, and HTTP routing."""
import hashlib
import base64
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import admin_roles
import billing
import campaigns
import checker
import consent
import miniapp
from abuse_guard import AbuseGuard, LaneLimits, Limit
import payment_store
import storage

TOKEN = "123456789:synthetic_test_token_not_valid_for_network"
ALICE, BOB = 111, 222


def signed(uid=ALICE, *, auth_date=None, user=None, extra=None):
    fields = {"auth_date": str(int(time.time()) if auth_date is None else auth_date),
              "query_id": "synthetic-query", "user": json.dumps(user or {"id": uid, "first_name": "Test", "language_code": "ru"},
                                                                  separators=(",", ":"), ensure_ascii=False)}
    if extra:
        fields.update(extra)
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, "\n".join(f"{k}={v}" for k,v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class MiniAuthTests(unittest.TestCase):
    def test_signed_actor_and_signature_integrity(self):
        data = signed(extra={"signature": "test_optional_ed25519_signature"})
        self.assertEqual(miniapp.validate_init_data(data,TOKEN)["id"], ALICE)
        for bad in (data+"&user=x", data+"&hash=x", data.replace("synthetic-query", "changed"),
                    "hash=no&user={}", signed()+"&new=%XY"):
            with self.assertRaises(miniapp.ApiError):
                miniapp.validate_init_data(bad,TOKEN)

    def test_independent_ed25519_verifies_bot_id_and_freshness(self):
        private = Ed25519PrivateKey.generate()
        bot_id = TOKEN.split(":")[0]
        def wire(uid=ALICE, when=None, signing_bot=bot_id):
            fields = {"user": json.dumps({"id": uid, "first_name": "Test"}),
                      "auth_date": str(int(time.time()) if when is None else when), "query_id": "test"}
            msg = signing_bot + ":WebAppData\n" + "\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
            fields["signature"] = base64.urlsafe_b64encode(private.sign(msg.encode())).decode().rstrip("=")
            fields["hash"] = "0"*64  # intentionally incompatible HMAC; Telegram signature is independent
            return urlencode(fields)
        with patch.object(miniapp,"_TELEGRAM_PUBLIC_KEY",private.public_key().public_bytes_raw()):
            self.assertEqual(miniapp.validate_init_data(wire(),TOKEN)["id"],ALICE)
            for bad in (wire(signing_bot="987654"), wire(when=int(time.time())-7200),
                        wire().replace("Test","Changed"), wire().replace("query_id=test","query_id=wrong")):
                with self.assertRaises(miniapp.ApiError):
                    miniapp.validate_init_data(bad,TOKEN)

    def test_cosmetic_names_do_not_prevent_verified_id_login(self):
        self.assertEqual(miniapp.validate_init_data(signed(user={"id": ALICE,"first_name":"\u200b"}),TOKEN)["first_name"],"Telegram")

    def test_expired_future_and_invalid_signed_users_are_rejected(self):
        now = int(time.time())
        for data in (signed(auth_date=now-miniapp.AUTH_MAX_AGE-60), signed(auth_date=now+120),
                     signed(user={"id": True,"first_name":"Test"}), signed(user={"id": 0,"first_name":"Test"}),
                     signed(user={"id": 2**52,"first_name":"Test"}), signed(user={"id":1,"is_bot":True,"first_name":"Test"})):
            with self.assertRaises(miniapp.ApiError):
                miniapp.validate_init_data(data,TOKEN,now=now)


class MiniApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = patch.object(storage,"DB_PATH",Path(self.tmp.name)/"test.sqlite")
        self.db.start(); self.addCleanup(self.db.stop)
        self.price = patch.object(billing,"PRICE",99)
        self.price.start(); self.addCleanup(self.price.stop)
        self.owner = patch.object(billing,"ADMIN_ID",999)
        self.owner.start(); self.addCleanup(self.owner.stop)
        await storage.init(); await consent.init(); await campaigns.init(); await payment_store.init(); await admin_roles.init()
        for uid in (ALICE,BOB):
            await storage.save_user(uid,"verified",1)
            await storage.save_user(uid,"lang","ru")
        await consent.record_decision(ALICE,True)
        self.bot = AsyncMock()
        self.bot.create_invoice_link.return_value = "https://t.me/$synthetic"
        self.client = TestClient(TestServer(miniapp.create_app(self.bot,TOKEN)))
        await self.client.start_server(); self.addAsyncCleanup(self.client.close)

    async def request(self,path,uid=ALICE,**kwargs):
        headers={"Authorization":"tma "+signed(uid)}
        headers.update(kwargs.pop("headers",{}))
        resp=await self.client.post(path,headers=headers,**kwargs)
        return resp,await resp.json()

    async def test_web_captcha_requires_consent_and_verifies_same_account_once(self):
        uid = 333
        unauth = await self.client.post("/api/captcha/issue",json={})
        self.assertEqual(unauth.status,401)
        resp,_ = await self.request("/api/captcha/issue",uid=uid,json={})
        self.assertEqual(resp.status,403)
        await consent.record_decision(uid,True)
        rendered=[]
        def render(code):
            rendered.append(code)
            return b"synthetic-png"
        with patch.object(miniapp,"captcha_image",side_effect=render):
            resp,challenge=await self.request("/api/captcha/issue",uid=uid,json={})
            self.assertEqual(resp.status,200)
            self.assertEqual(set(challenge),{"verified","challenge","image"})
            self.assertFalse(challenge["verified"])
            self.assertEqual(len(rendered),1)
            resp,second=await self.request("/api/captcha/issue",uid=uid,json={})
            self.assertEqual(challenge,second)
            self.assertEqual(len(rendered),1)
        token=challenge["challenge"]
        resp,result=await self.request("/api/captcha/verify",uid=ALICE,json={"challenge":token,"answer":rendered[0]})
        self.assertEqual(resp.status,200)
        # Another account was already verified and cannot consume this user's challenge.
        self.assertTrue(result["verified"])
        self.assertFalse((await storage.get_user(uid))[0])
        other=444
        await consent.record_decision(other,True)
        resp,result=await self.request("/api/captcha/verify",uid=other,json={"challenge":token,"answer":rendered[0]})
        self.assertEqual(result["status"],"stale")
        self.assertFalse((await storage.get_user(other))[0])
        resp,result=await self.request("/api/captcha/verify",uid=uid,json={"challenge":token,"answer":rendered[0]})
        self.assertEqual(resp.status,200)
        self.assertTrue(result["verified"])
        self.assertTrue((await storage.get_user(uid))[0])
        resp,result=await self.request("/api/captcha/issue",uid=uid,json={})
        self.assertEqual(result,{"verified":True})
        resp,result=await self.request("/api/session",uid=uid,json={})
        self.assertTrue(result["verified"])
        self.assertIsNotNone(result["account"])

    async def test_health_and_no_auth_session(self):
        health=await self.client.get("/healthz")
        self.assertEqual(await health.json(),{"status":"ok"})
        self.assertEqual(health.headers["Cache-Control"],"no-store")
        self.assertIn("telegram.org",health.headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin",health.headers)
        resp=await self.client.post("/api/session")
        self.assertEqual(resp.status,401)
        self.assertEqual((await resp.json())["error"],"invalid_auth")

    async def test_alternate_transport_requires_same_signed_identity(self):
        for headers in ({"X-Telegram-Init-Data": signed()},
                        {"Authorization":"tma "+signed(),"X-Telegram-Init-Data":signed()}):
            resp=await self.client.post("/api/session",headers=headers,json={})
            self.assertEqual(resp.status,200)
            self.assertEqual((await resp.json())["user"]["id"],ALICE)
        for headers in ({"X-Telegram-Init-Data":"not-signed"},
                        {"Authorization":"tma "+signed(),"X-Telegram-Init-Data":signed(BOB)}):
            resp=await self.client.post("/api/session",headers=headers,json={})
            self.assertEqual(resp.status,401)

    async def test_public_admission_is_bounded_before_auth_and_does_not_trust_forwarding_headers(self):
        api = miniapp.MiniApi(self.bot,TOKEN,bot_username="AntiScaming22_bot",sb_key="",vt_key="")
        limit = Limit(1,0.01,1)
        api.public_guard = AbuseGuard(limits={"light":LaneLimits(limit,limit,limit)},clock=lambda:0)
        from types import SimpleNamespace
        from multidict import CIMultiDict
        first=SimpleNamespace(path="/api/session",headers=CIMultiDict({"X-Forwarded-For":"1.0.0.1"}))
        second=SimpleNamespace(path="/api/session",headers=CIMultiDict({"X-Forwarded-For":"1.0.0.2"}))
        with self.assertRaises(miniapp.ApiError) as first_error:
            api.actor(first)
        self.assertEqual(first_error.exception.status,401)
        with self.assertRaises(miniapp.ApiError) as second_error:
            api.actor(second)
        self.assertEqual(second_error.exception.status,429)

    async def test_session_gates_existing_data_and_cross_user(self):
        await storage.add_check(ALICE,"https://example.test/secret?token=hidden","warning")
        await storage.add_check(BOB,"private.test","danger")
        resp,data=await self.request("/api/session")
        self.assertEqual(resp.status,200)
        self.assertEqual(data["user"]["id"],ALICE)
        self.assertEqual(data["history"][0]["target"],"example.test")
        self.assertNotIn("secret",json.dumps(data))
        self.assertNotIn("private.test",json.dumps(data))
        self.assertEqual(data["account"]["remaining"],billing.FREE_DAILY)
        self.assertEqual(data["plans"][0],{"months":1,"stars":99})
        resp,data=await self.request("/api/session",BOB)
        self.assertEqual(resp.status,200)
        self.assertTrue(data["verified"])
        self.assertFalse(data["accepted"])
        self.assertIsNone(data["account"])
        self.assertEqual(data["history"],[])
        resp,data=await self.request("/api/check",BOB,json={"type":"text","value":"Test"})
        self.assertEqual(resp.status,403)
        self.assertEqual(await storage.used_today(BOB),0)

    async def test_text_check_never_retains_or_echoes_input(self):
        value="Сообщи пароль секрет-2026"
        resp,data=await self.request("/api/check",json={"type":"text","value":value})
        self.assertEqual(resp.status,200)
        self.assertEqual(data["verdict"],"warning")
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(await storage.history(ALICE),({},[]))
        self.assertNotIn("секрет",json.dumps(data,ensure_ascii=False))

    async def test_link_check_uses_existing_passive_checker_and_sanitizes_history(self):
        result=checker.CheckResult(url="example.test",final_url="example.test",domain="example.test",registered="example.test",
                                  flags=[checker.Flag("warning","check_incomplete","Not fully checked")])
        with patch.object(checker,"analyze_url",AsyncMock(return_value=result)) as analyze:
            resp,data=await self.request("/api/check",json={"type":"link","value":"https://example.test/private?key=secret"})
        self.assertEqual(resp.status,200)
        analyze.assert_awaited_once()
        self.assertEqual(data["history"][0]["target"],"example.test")
        self.assertNotIn("secret",json.dumps(data))
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual(len((await storage.history(ALICE))[1]),1)

    async def test_quota_and_invalid_target_id_fields(self):
        with patch.object(billing,"FREE_DAILY",1):
            resp,_=await self.request("/api/check",json={"type":"text","value":"hello"})
            self.assertEqual(resp.status,200)
            resp,data=await self.request("/api/check",json={"type":"text","value":"again"})
            self.assertEqual(resp.status,429)
            self.assertEqual(data["error"],"quota_exhausted")
        resp,_=await self.request("/api/settings",json={"news":True,"user_id":BOB})
        self.assertEqual(resp.status,400)
        self.assertFalse(await campaigns.has_news(BOB))

    async def test_settings_and_invoice_are_bound_to_signed_actor(self):
        resp,data=await self.request("/api/settings",json={"news":True,"alert_mode":"me"})
        self.assertEqual(resp.status,200)
        self.assertTrue(data["settings"]["news"])
        self.assertEqual(await storage.get_alert_mode(ALICE),"me")
        self.assertFalse(await campaigns.has_news(BOB))
        resp,data=await self.request("/api/invoice",json={"months":3})
        self.assertEqual(resp.status,200)
        self.assertEqual(data["url"],"https://t.me/$synthetic")
        args=self.bot.create_invoice_link.await_args.kwargs
        self.assertEqual(args["currency"],"XTR")
        self.assertEqual(await payment_store.invoice(args["payload"]),(ALICE,3,297))
        self.assertEqual(await storage.premium_until(ALICE),0)

    async def test_upload_file_metadata_and_qr_does_not_expose_raw_qr(self):
        headers={"X-Scan-Type":"file","X-File-Name":"notice.pdf","X-File-Mime":"application/pdf","Content-Type":"application/octet-stream"}
        resp,data=await self.request("/api/upload",headers=headers,data=b"synthetic content")
        self.assertEqual(resp.status,200)
        self.assertEqual(data["verdict"],"warning")
        self.assertNotIn("synthetic content",json.dumps(data))
        headers["X-Scan-Type"]="qr"
        with patch.object(miniapp.extras,"scan_qr",return_value=(["local secret hidden"],True)):
            resp,data=await self.request("/api/upload",headers=headers,data=b"synthetic image")
        self.assertEqual(resp.status,200)
        self.assertNotIn("local secret",json.dumps(data))
        self.assertEqual(await storage.used_today(ALICE),2)

    async def test_upload_archive_reads_members_and_preserves_owned_followup(self):
        import io, zipfile, file_context
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("hello.txt", "ordinary text")
            z.writestr("data.csv", "a,b")
        payload = buf.getvalue()
        headers = {"X-Scan-Type":"file","X-File-Name":"sample.zip","X-File-Mime":"application/zip","Content-Type":"application/octet-stream"}
        with patch.object(file_context,"contexts",file_context.Contexts()):
            token=file_context.contexts.put(ALICE, checker.FileResult(name="sample.zip",size=len(payload),ext=".zip",sha256=hashlib.sha256(payload).hexdigest()))
            headers["X-File-Context"]=token
            await consent.record_decision(BOB,True)
            resp,_=await self.request("/api/upload",BOB,headers=headers,data=payload)
            self.assertEqual(resp.status,404)
            resp,data=await self.request("/api/upload",headers=headers,data=payload)
            self.assertEqual(resp.status,200)
            self.assertEqual(data["verdict"],"safe")
            self.assertTrue(data["file"]["inspection"]["complete"])
            self.assertEqual(data["file"]["inspection"]["files"],2)
            self.assertEqual(await storage.used_today(ALICE),0)
            self.assertNotIn("ordinary text",json.dumps(data))
            resp,_=await self.request("/api/upload",headers=headers,data=payload)
            self.assertEqual(resp.status,409)

    async def test_large_upload_signed_owner_chunks_report_and_delete(self):
        import io, zipfile, large_upload, file_context
        # Real archive data larger than the original 20 MiB content cutoff.
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            with z.open("data.txt","w") as f:
                for _ in range(21): f.write(b"A"*1024**2)
        content=buf.getvalue()
        await consent.record_decision(BOB,True)
        with patch.object(file_context,"contexts",file_context.Contexts()):
            token=file_context.contexts.put(ALICE,checker.FileResult(name="big.zip",size=len(content),ext=".zip",sha256=hashlib.sha256(content).hexdigest()))
            resp,data=await self.request("/api/file/large/start",json={"name":"big.zip","size":len(content),"mime":"application/zip","context":token})
            self.assertEqual(resp.status,200,data);up=data["token"]
            headers={"X-Upload-Token":up,"X-Upload-Offset":"0","Content-Type":"application/octet-stream"}
            resp,_=await self.request("/api/file/large/chunk",BOB,headers=headers,data=content[:large_upload.CHUNK_SIZE])
            self.assertEqual(resp.status,404)
            for i in range(0,len(content),large_upload.CHUNK_SIZE):
                headers["X-Upload-Offset"]=str(i)
                block=content[i:i+large_upload.CHUNK_SIZE]
                resp,data=await self.request("/api/file/large/chunk",headers=headers,data=block)
                self.assertEqual(resp.status,200,data);self.assertEqual(data["received"],i+len(block))
            resp,data=await self.request("/api/file/large/finish",json={"token":up})
            self.assertEqual(resp.status,200,data);self.assertEqual(data["verdict"],"safe")
            self.assertEqual(data["file"]["sha256"],hashlib.sha256(content).hexdigest())
            self.assertEqual(data["file"]["inspection"]["files"],1)
            self.assertTrue(data["file"]["inspection"]["complete"])
            self.assertEqual(await storage.used_today(ALICE),0)
            resp,_=await self.request("/api/file/large/cancel",json={"token":up})
            self.assertEqual(resp.status,404)

    async def test_large_scan_keeps_session_responsive(self):
        import asyncio, threading
        started,release=threading.Event(),threading.Event()
        original=checker.inspect_file_path
        def delayed(*args):
            started.set();release.wait(5);return original(*args)
        with patch.object(miniapp,"FILE_UPLOAD_LIMIT",1),patch.object(checker,"inspect_file_path",delayed):
            resp,data=await self.request("/api/file/large/start",json={"name":"note.txt","size":5,"mime":"text/plain"})
            self.assertEqual(resp.status,200);token=data["token"]
            resp,_=await self.request("/api/file/large/chunk",headers={"X-Upload-Token":token,"X-Upload-Offset":"0","Content-Type":"application/octet-stream"},data=b"hello")
            self.assertEqual(resp.status,200)
            task=asyncio.create_task(self.request("/api/file/large/finish",json={"token":token}))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait,3))
                resp,data=await asyncio.wait_for(self.request("/api/session",json={}),timeout=2)
                self.assertEqual(resp.status,200);self.assertTrue(data["verified"])
            finally:release.set()
            resp,data=await task;self.assertEqual(resp.status,200);self.assertEqual(data["verdict"],"safe")

    async def test_clear_requires_explicit_true_and_never_touches_other_account(self):
        await storage.add_check(ALICE,"example.test","warning")
        await storage.add_check(BOB,"example.test","danger")
        resp,_=await self.request("/api/history/clear",json={"confirm":False})
        self.assertEqual(resp.status,400)
        self.assertEqual(len((await storage.history(ALICE))[1]),1)
        resp,data=await self.request("/api/history/clear",json={"confirm":True})
        self.assertEqual(resp.status,200)
        self.assertEqual(data["history"],[])
        self.assertEqual(len((await storage.history(BOB))[1]),1)

    async def test_hash_only_accepts_large_files_without_upload_and_rejects_over_limit(self):
        digest = hashlib.sha256(b"synthetic").hexdigest()
        body = {"name":"archive.zip","size":miniapp.HASH_FILE_LIMIT,"mime":"application/zip","sha256":digest}
        resp,data = await self.request("/api/file/hash",json=body)
        self.assertEqual(resp.status,200)
        self.assertEqual(data["verdict"],"unknown")
        self.assertIn("неполная",data["title"].lower())
        self.assertEqual(await storage.used_today(ALICE),1)
        self.assertEqual((await storage.history(ALICE))[1][0][0],"archive.zip")
        self.assertEqual(data["file"]["sha256"],digest)
        self.assertNotIn(digest,json.dumps(data["history"]))
        oversized={**body,"size":miniapp.HASH_FILE_LIMIT+1}
        resp,_=await self.request("/api/file/hash",json=oversized)
        self.assertEqual(resp.status,400)
        resp,_=await self.request("/api/file/hash",json={**body,"sha256":"bad"})
        self.assertEqual(resp.status,400)
        self.assertEqual(await storage.used_today(ALICE),1)
        resp,_=await self.request("/api/file/hash",BOB,json=body)
        self.assertEqual(resp.status,403)
        self.assertEqual(await storage.used_today(BOB),0)

    async def test_hash_only_uses_exact_digest_for_reputation(self):
        digest=hashlib.sha256(b"offline fixture").hexdigest()
        body={"name":"document.txt","size":2*1024**3,"mime":"text/plain","sha256":digest}
        bot=AsyncMock()
        async with TestClient(TestServer(miniapp.create_app(bot,TOKEN,vt_key="synthetic-key"))) as client:
            with patch.object(checker.httpx,"AsyncClient",return_value=AsyncMock()), patch.object(checker,"_vt_hash",AsyncMock(return_value={"malicious":2,"suspicious":0,"phishing":0})) as lookup:
                r=await client.post("/api/file/hash",headers={"Authorization":"tma "+signed()},json=body)
                self.assertEqual(r.status,200)
                data=await r.json()
            self.assertEqual(data["verdict"],"danger")
            self.assertEqual(lookup.await_args.args[1],digest)
            self.assertFalse(bot.download.called)
            self.assertEqual(data["file"]["sha256"],digest)
            self.assertNotIn(digest,json.dumps(data["history"]))
        self.assertEqual(await storage.used_today(ALICE),1)

    async def test_hash_worker_is_served_with_worker_csp(self):
        response=await self.client.get("/sha256-worker.js")
        self.assertEqual(response.status,200)
        self.assertIn("javascript",response.headers["Content-Type"])
        self.assertIn("worker-src 'self'",response.headers["Content-Security-Policy"])
        self.assertGreater(len(await response.read()),1000)

    async def test_chat_file_context_is_private_and_view_does_not_consume_quota(self):
        import file_context
        digest = hashlib.sha256(b"synthetic").hexdigest()
        result = checker.FileResult(name="notice.pdf",size=9,mime="application/pdf",ext=".pdf",
                                    sha256=digest,flags=[("warning","file_unverified",{})])
        with patch.object(file_context,"contexts",file_context.Contexts()):
            await billing.take_check(ALICE)
            token = file_context.contexts.put(ALICE,result)
            resp,data = await self.request("/api/file/context",json={"token":token})
            self.assertEqual(resp.status,200)
            self.assertEqual(data["file"]["sha256"],digest)
            self.assertFalse(data["file"]["requires_selection"])
            self.assertEqual(await storage.used_today(ALICE),1)
            await consent.record_decision(BOB,True)
            resp,data = await self.request("/api/file/context",BOB,json={"token":token})
            self.assertEqual(resp.status,404)
            self.assertNotIn("notice.pdf",json.dumps(data))
            body={"name":"notice.pdf","size":9,"mime":"application/pdf","sha256":"0"*64,"context":token}
            resp,_=await self.request("/api/file/hash",json=body)
            self.assertEqual(resp.status,400)
            self.assertEqual(await storage.used_today(ALICE),1)
            resp,data=await self.request("/api/file/hash",json={**body,"sha256":digest})
            self.assertEqual(resp.status,200)
            self.assertEqual(data["file"]["sha256"],digest)
            self.assertEqual(await storage.used_today(ALICE),1)
            resp,_=await self.request("/api/file/hash",json={**body,"sha256":digest})
            self.assertEqual(resp.status,409)

    async def test_large_chat_context_checks_name_and_size_before_quota(self):
        import file_context
        with patch.object(file_context,"contexts",file_context.Contexts()):
            result=checker.FileResult(name="large.zip",size=2*1024**3,mime="application/zip",
                                      ext=".zip",flags=[("warning","too_big",{})])
            await billing.take_check(ALICE)
            token=file_context.contexts.put(ALICE,result)
            resp,data=await self.request("/api/file/context",json={"token":token})
            self.assertEqual(resp.status,200)
            self.assertTrue(data["file"]["requires_selection"])
            body={"name":"different.zip","size":result.size,"mime":"application/zip","sha256":"a"*64,"context":token}
            resp,_=await self.request("/api/file/hash",json=body)
            self.assertEqual(resp.status,400)
            self.assertEqual(await storage.used_today(ALICE),1)
            resp,data=await self.request("/api/file/hash",json={**body,"name":result.name})
            self.assertEqual(resp.status,200)
            self.assertEqual(data["file"]["size"],result.size)
