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

    async def test_signed_web_username_is_only_first_private_lookup_candidate(self):
        async def open_session(uid, username):
            wire = signed(uid, user={"id": uid, "first_name": "Test", "username": username,
                                     "language_code": "ru"})
            return await self.request("/api/session", uid, json={}, headers={"Authorization": "tma "+wire})
        response, data = await open_session(ALICE, "First_Web")
        self.assertEqual(response.status, 200)
        self.assertEqual(data["user"], {"id": ALICE, "first_name": "Test", "lang": "ru"})
        self.assertEqual(await storage.user_id_by_username("First_Web"), ALICE)
        # A non-consenting account does not persist the optional display name.
        response, _ = await open_session(BOB, "Other_Web")
        self.assertEqual(response.status, 200)
        self.assertIsNone(await storage.user_id_by_username("Other_Web"))
        await consent.record_decision(BOB, True)
        response, _ = await open_session(BOB, "First_Web")
        self.assertEqual(response.status, 200)
        self.assertEqual(await storage.user_id_by_username("First_Web"), ALICE)
        # A newer private chat observation remains authoritative for the local
        # lookup candidate, even if an old signed web launch is replayed.
        await storage.record_user_identity(ALICE, "Current_Chat")
        response, _ = await open_session(ALICE, "First_Web")
        self.assertEqual(response.status, 200)
        self.assertEqual(await storage.user_id_by_username("Current_Chat"), ALICE)
        self.assertIsNone(await storage.user_id_by_username("First_Web"))
        self.bot.get_chat.assert_not_awaited()

    async def test_optional_web_identity_write_failure_does_not_block_known_account(self):
        import sqlite3
        wire = signed(ALICE, user={"id": ALICE, "first_name": "Test", "username": "Synthetic"})
        with patch.object(storage, "remember_web_identity_candidate", new=AsyncMock(side_effect=sqlite3.OperationalError("locked"))):
            response, data = await self.request("/api/session", json={}, headers={"Authorization": "tma "+wire})
        self.assertEqual(response.status, 200)
        self.assertEqual(data["user"]["id"], ALICE)
        self.assertTrue(data["verified"] and data["accepted"])

    async def test_web_legal_documents_require_explicit_version_bound_acceptance(self):
        uid=333
        before=await consent.has_accepted(uid)
        self.assertFalse(before)
        guest=await self.client.post("/api/legal/documents",json={})
        self.assertEqual(guest.status,401)
        response,data=await self.request("/api/legal/documents",uid=uid,json={"lang":"es"})
        self.assertEqual(response.status,200)
        self.assertEqual(data["version"],consent.legal.VERSION)
        self.assertEqual(data["lang"],"es")
        self.assertFalse(data["accepted"])
        self.assertTrue(data["documents"]["terms"] and data["documents"]["privacy"])
        self.assertNotIn("<b>",data["documents"]["terms"][0])
        self.assertFalse(await consent.has_accepted(uid))
        decision={"version":data["version"],"token":data["token"],"accepted":True,"confirm":True}
        response,_=await self.request("/api/legal/decision",uid=uid,json={**decision,"confirm":False})
        self.assertEqual(response.status,400)
        response,_=await self.request("/api/legal/decision",uid=uid,json={**decision,"version":"older"})
        self.assertEqual(response.status,409)
        self.assertFalse(await consent.has_accepted(uid))
        response,data=await self.request("/api/legal/decision",uid=uid,json=decision)
        self.assertEqual(response.status,200)
        self.assertTrue(data["accepted"])
        self.assertFalse(data["verified"])
        self.assertEqual((await storage.get_user(uid))[1],"es")
        self.assertFalse(await campaigns.has_news(uid))
        response,_=await self.request("/api/legal/decision",uid=uid,json=decision)
        self.assertEqual(response.status,409) # A stale preview cannot change consent again.
        response,_=await self.request("/api/check",uid=uid,json={"type":"text","value":"Ordinary text"})
        self.assertEqual(response.status,403) # The one-time CAPTCHA is still required.

    async def test_web_legal_preview_is_private_and_decline_does_not_change_premium(self):
        await storage.save_user(ALICE,"premium_until",time.time()+86400)
        await campaigns.set_news(ALICE,True)
        expiry=await storage.premium_until(ALICE)
        response,data=await self.request("/api/legal/documents",json={})
        self.assertEqual(response.status,200)
        decision={"version":data["version"],"token":data["token"],"accepted":False,"confirm":True}
        response,_=await self.request("/api/legal/decision",uid=BOB,json={**decision,"accepted":True})
        self.assertEqual(response.status,409)
        self.assertFalse(await consent.has_accepted(BOB))
        response,data=await self.request("/api/legal/decision",json=decision)
        self.assertEqual(response.status,200)
        self.assertFalse(data["accepted"])
        self.assertTrue(data["verified"])
        self.assertTrue(await campaigns.has_news(ALICE))
        self.assertEqual(await storage.premium_until(ALICE),expiry)
        response,data=await self.request("/api/legal/documents",json={})
        response,data=await self.request("/api/legal/decision",json={"version":data["version"],"token":data["token"],"accepted":True,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertTrue(data["accepted"] and data["verified"])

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

    async def test_static_app_compression_is_public_exact_and_respects_identity(self):
        compressed=await self.client.get("/",headers={"Accept-Encoding":"gzip"})
        self.assertEqual(compressed.status,200)
        self.assertEqual(compressed.headers.get("Content-Encoding"),"gzip")
        self.assertIn("Accept-Encoding",compressed.headers.get("Vary",""))
        self.assertEqual(compressed.headers.get("Cache-Control"),"no-store")
        self.assertEqual(await compressed.read(),miniapp.INDEX.read_bytes())
        identity=await self.client.get("/locale.js",headers={"Accept-Encoding":"identity"})
        self.assertEqual(identity.status,200)
        self.assertIsNone(identity.headers.get("Content-Encoding"))
        self.assertEqual(await identity.read(),miniapp.LOCALE_SCRIPT.read_bytes())
        signed_response,_=await self.request("/api/session",json={},headers={"Accept-Encoding":"gzip"})
        self.assertIsNone(signed_response.headers.get("Content-Encoding"))

    async def test_zip_inventory_worker_served_with_existing_security_headers(self):
        response=await self.client.get("/zip-inventory-worker.js")
        self.assertEqual(response.status,200)
        self.assertIn("javascript",response.headers.get("Content-Type",""))
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.assertIn("worker-src 'self'",response.headers["Content-Security-Policy"])
        self.assertIn("inspectZipInventory",await response.text())

    async def test_public_brand_and_safety_renderer_are_local_static_assets(self):
        response = await self.client.get("/favicon.svg", headers={"Accept-Encoding": "identity"})
        self.assertEqual(response.status, 200)
        self.assertIn("image/svg+xml", response.headers["Content-Type"])
        self.assertEqual(await response.read(), miniapp.FAVICON.read_bytes())
        response = await self.client.get("/safety-view.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(response.status, 200)
        self.assertIn("javascript", response.headers["Content-Type"])
        self.assertEqual(await response.read(), miniapp.SAFETY_VIEW_SCRIPT.read_bytes())
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    async def test_locale_asset_uses_same_origin_security_headers(self):
        response=await self.client.get("/locale.js")
        self.assertEqual(response.status,200)
        self.assertIn("javascript",response.headers.get("Content-Type",""))
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.assertIn("script-src 'self'",response.headers["Content-Security-Policy"])
        self.assertGreater(len(await response.text()),100)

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

    async def test_plan_kind_distinguishes_unlimited_service_access_from_premium(self):
        response,data=await self.request("/api/session",json={})
        self.assertEqual(response.status,200)
        self.assertEqual(data["account"]["plan_kind"],"free")
        self.assertFalse(data["account"]["premium"])
        await storage.save_user(ALICE,"premium_until",time.time()+86400)
        response,data=await self.request("/api/session",json={})
        self.assertEqual(data["account"]["plan_kind"],"premium")
        self.assertTrue(data["account"]["premium"])
        await storage.save_user(ALICE,"premium_until",time.time()-1)
        with patch.object(billing,"PRICE",0):
            response,data=await self.request("/api/session",json={})
            self.assertEqual(data["account"]["plan_kind"],"unlimited")
            self.assertTrue(data["account"]["premium"])
        await storage.save_user(999,"verified",1)
        await consent.record_decision(999,True)
        response,data=await self.request("/api/session",999,json={})
        self.assertEqual(data["account"]["plan_kind"],"unlimited")
        self.assertIsNone(data["account"]["remaining"])

    async def test_language_setting_is_validated_persisted_and_private(self):
        before=await storage.used_today(ALICE)
        for lang in ("en", "uk", "es", "ru"):
            response,data=await self.request("/api/settings",json={"lang":lang})
            self.assertEqual(response.status,200)
            self.assertEqual(data["lang"],lang)
            self.assertEqual((await storage.get_user(ALICE))[1],lang)
        response,data=await self.request("/api/settings",json={"lang":"es","news":True})
        self.assertEqual(response.status,200)
        self.assertTrue(data["settings"]["news"])
        response,data=await self.request("/api/session",json={})
        self.assertEqual(response.status,200)
        self.assertEqual(data["user"]["lang"],"es")
        self.assertEqual((await storage.get_user(BOB))[1],"ru")
        for body in ({"lang":"de","news":False},{"lang":True},{"lang":{}},{"lang":"ru","uid":BOB}):
            response,_=await self.request("/api/settings",json=body)
            # The preceding valid settings writes can exhaust the normal
            # control-lane burst. Respect actual admission before testing the
            # JSON validator; do not weaken the application's rate limit.
            if response.status == 429:
                import asyncio
                retry = int(response.headers["Retry-After"])
                self.assertGreaterEqual(retry, 1)
                await asyncio.sleep(retry+0.05)
                response,_=await self.request("/api/settings",json=body)
            self.assertEqual(response.status,400)
        self.assertTrue(await campaigns.has_news(ALICE))
        self.assertEqual((await storage.get_user(ALICE))[1],"es")
        response,_=await self.request("/api/settings",BOB,json={"lang":"en"})
        self.assertEqual(response.status,403)
        response=await self.client.post("/api/settings",json={"lang":"en"})
        self.assertEqual(response.status,401)
        self.assertEqual(await storage.used_today(ALICE),before)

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

    async def test_session_never_advertises_large_upload_above_available_storage(self):
        import large_upload
        from types import SimpleNamespace
        with patch.object(large_upload.shutil,"disk_usage",return_value=SimpleNamespace(free=large_upload.DISK_RESERVE+32*1024**2)):
            response,data=await self.request("/api/session",json={})
            self.assertEqual(response.status,200)
            self.assertEqual(data["file_content_limit"],32*1024**2)
        with patch.object(large_upload.shutil,"disk_usage",side_effect=OSError("unavailable")):
            response,data=await self.request("/api/session",json={})
            self.assertEqual(response.status,200)
            self.assertEqual(data["file_content_limit"],miniapp.FILE_UPLOAD_LIMIT)

    async def test_large_upload_status_checks_metadata_owner_and_exact_prefix_without_quota(self):
        import large_upload
        await consent.record_decision(BOB,True)
        before=await storage.used_today(ALICE)
        with patch.object(miniapp,"FILE_UPLOAD_LIMIT",1),patch.object(large_upload,"CHUNK_SIZE",4):
            metadata={"name":"note.txt","size":6,"mime":"text/plain"}
            response,data=await self.request("/api/file/large/start",json=metadata)
            self.assertEqual(response.status,200)
            token=data["token"]
            headers={"X-Upload-Token":token,"X-Upload-Offset":"0","Content-Type":"application/octet-stream"}
            response,_=await self.request("/api/file/large/chunk",headers=headers,data=b"1234")
            self.assertEqual(response.status,200)
            payload={**metadata,"token":token}
            response,_=await self.request("/api/file/large/status",BOB,json=payload)
            self.assertEqual(response.status,404)
            response,_=await self.request("/api/file/large/status",json={**payload,"name":"different.txt"})
            self.assertEqual(response.status,400)
            response,data=await self.request("/api/file/large/status",json=payload)
            self.assertEqual(response.status,200)
            self.assertEqual(data["received"],4)
            self.assertEqual(data["prefix_sha256"],hashlib.sha256(b"1234").hexdigest())
            self.assertEqual(data["chunk_size"],4)
            self.assertGreater(data["seconds_left"],0)
            self.assertLessEqual(data["seconds_left"],large_upload.IDLE_TTL)
            self.assertEqual(await storage.used_today(ALICE),before+1)
            headers["X-Upload-Offset"]="4"
            response,_=await self.request("/api/file/large/chunk",headers=headers,data=b"56")
            self.assertEqual(response.status,200)
            response,data=await self.request("/api/file/large/finish",json={"token":token})
            self.assertEqual(response.status,200)
            self.assertEqual(data["file"]["sha256"],hashlib.sha256(b"123456").hexdigest())
            self.assertEqual(await storage.used_today(ALICE),before+1)

    async def test_cancel_stalled_chunk_reader_releases_slot_without_disk_write(self):
        import asyncio, large_upload
        entered, stopped = asyncio.Event(), asyncio.Event()
        original_read = miniapp.read_body
        async def stalled_read(request, limit, *, timeout=15):
            if request.path != "/api/file/large/chunk":
                return await original_read(request, limit, timeout=timeout)
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        await consent.record_decision(BOB, True)
        with patch.object(miniapp, "FILE_UPLOAD_LIMIT", 1), patch.object(miniapp, "read_body", side_effect=stalled_read), \
             patch.object(large_upload.Uploads, "append") as write:
            response, data = await self.request("/api/file/large/start", json={"name":"note.txt","size":5,"mime":"text/plain"})
            self.assertEqual(response.status, 200)
            token = data["token"]
            chunk = asyncio.create_task(self.request("/api/file/large/chunk",
                headers={"X-Upload-Token":token,"X-Upload-Offset":"0","Content-Type":"application/octet-stream"},data=b"hello"))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                response, _ = await self.request("/api/file/large/cancel", BOB, json={"token":token})
                self.assertEqual(response.status, 404)
                self.assertFalse(stopped.is_set())
                response, data = await self.request("/api/file/large/cancel", json={"token":token})
                self.assertEqual(response.status, 200)
                self.assertTrue(data["pending_cleanup"])
                response, data = await asyncio.wait_for(chunk, 3)
                self.assertEqual(response.status, 409)
                self.assertEqual(data["error"], "upload_cancelled")
                self.assertTrue(stopped.is_set())
                write.assert_not_called()
                response, data = await self.request("/api/file/large/start", BOB,
                                                   json={"name":"next.txt","size":5,"mime":"text/plain"})
                self.assertEqual(response.status, 200)
                response, _ = await self.request("/api/file/large/cancel", BOB, json={"token":data["token"]})
                self.assertEqual(response.status, 200)
            finally:
                if not chunk.done():
                    chunk.cancel()
                    await asyncio.gather(chunk, return_exceptions=True)

    async def test_cancel_during_chunk_write_removes_temp_after_worker_stops(self):
        import asyncio, threading, large_upload
        started, release = threading.Event(), threading.Event()
        paths = []
        original = large_upload.Uploads.append
        def delayed(store, upload, offset, data):
            paths.append(upload.path)
            started.set()
            if not release.wait(5):
                raise TimeoutError("test worker was not released")
            self.assertTrue(upload.path.exists())
            return original(store, upload, offset, data)
        await consent.record_decision(BOB, True)
        with patch.object(miniapp,"FILE_UPLOAD_LIMIT",1),patch.object(large_upload.Uploads,"append",delayed):
            response, data = await self.request("/api/file/large/start", json={"name":"note.txt","size":5,"mime":"text/plain"})
            self.assertEqual(response.status,200)
            token=data["token"]
            task=asyncio.create_task(self.request("/api/file/large/chunk",headers={"X-Upload-Token":token,"X-Upload-Offset":"0","Content-Type":"application/octet-stream"},data=b"hello"))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait,3))
                response,_=await self.request("/api/file/large/cancel",BOB,json={"token":token})
                self.assertEqual(response.status,404)
                response,data=await self.request("/api/file/large/cancel",json={"token":token})
                self.assertEqual(response.status,200)
                self.assertTrue(data["cancelled"] and data["pending_cleanup"])
                self.assertTrue(paths[0].exists())
            finally:
                release.set()
            response,data=await asyncio.wait_for(task,5)
            self.assertEqual(response.status,409)
            self.assertEqual(data["error"],"upload_cancelled")
            self.assertFalse(paths[0].exists())
            response,_=await self.request("/api/file/large/cancel",json={"token":token})
            self.assertEqual(response.status,404)
            # The next user can immediately use the slot without waiting ten minutes.
            response,data=await self.request("/api/file/large/start",BOB,json={"name":"note.txt","size":5,"mime":"text/plain"})
            self.assertEqual(response.status,200)
            response,_=await self.request("/api/file/large/cancel",BOB,json={"token":data["token"]})
            self.assertEqual(response.status,200)

    async def test_localized_safety_guide_never_requires_personal_incident_data(self):
        uid=333
        before=await storage.get_user(uid)
        for lang in ("ru","en","uk","es"):
            response,data=await self.request("/api/safety/guide",uid=uid,json={"lang":lang})
            self.assertEqual(response.status,200)
            self.assertEqual(data["lang"],lang)
            guide=data["guide"]
            self.assertEqual(set(guide["plans"]),{"link","account","payment","device"})
            self.assertEqual(len(guide["triage"]["choices"]),5)
            self.assertEqual(len(guide["checkup"]["steps"]),6)
            self.assertEqual(set(guide["articles"]),{"results","files","evidence","data"})
            self.assertNotIn("<b>",json.dumps(data,ensure_ascii=False))
        response,_=await self.request("/api/safety/guide",uid=uid,json={"lang":"de"})
        self.assertEqual(response.status,400)
        response,_=await self.request("/api/safety/guide",uid=uid,json={"incident":"private text"})
        self.assertEqual(response.status,400)
        self.assertEqual(await storage.get_user(uid),before)
        self.assertFalse(await consent.has_accepted(uid))
        self.assertEqual(await storage.used_today(uid),0)

    async def test_support_preview_confirmation_is_actor_text_bound_and_idempotent(self):
        import support_tickets
        await support_tickets.init()
        await consent.record_decision(BOB,True)
        body={"kind":"new","ticket_id":None,"body":"  Private test support request.  "}
        response,data=await self.request("/api/support/preview",json=body)
        self.assertEqual(response.status,200)
        preview=data["preview"]
        self.assertEqual(preview["body"],body["body"].strip())
        self.assertEqual((await support_tickets._list_for(ALICE,0))[0],[])
        self.bot.send_message.assert_not_awaited()
        submission={key:preview[key] for key in ("kind","ticket_id","body","nonce","token")}
        response,_=await self.request("/api/support/confirm",json={**submission,"confirm":False})
        self.assertEqual(response.status,400)
        response,_=await self.request("/api/support/confirm",BOB,json={**submission,"confirm":True})
        self.assertEqual(response.status,409)
        response,_=await self.request("/api/support/confirm",json={**submission,"body":"Changed text","confirm":True})
        self.assertEqual(response.status,409)
        self.assertEqual((await support_tickets._list_for(ALICE,0))[0],[])
        response,data=await self.request("/api/support/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertTrue(data["saved"])
        self.assertFalse(data["duplicate"])
        ticket_id=data["ticket_id"]
        self.assertEqual((await support_tickets.ticket_for(ALICE,ticket_id)).body,submission["body"])
        self.bot.send_message.assert_awaited_once()
        sent=self.bot.send_message.await_args.args
        self.assertEqual(sent[0],999)
        self.assertNotIn(submission["body"],sent[1])
        response,data=await self.request("/api/support/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertTrue(data["duplicate"])
        self.assertEqual(data["ticket_id"],ticket_id)
        self.bot.send_message.assert_awaited_once()
        response,data=await self.request("/api/support/list",json={"page":0})
        self.assertEqual(response.status,200)
        self.assertEqual(data["items"][0]["id"],ticket_id)
        self.assertNotIn(submission["body"],json.dumps(data))
        self.assertEqual(data["limits"]["new_remaining"],2)

    async def test_support_thread_is_private_and_followup_requires_confirmation(self):
        import support_tickets
        await support_tickets.init()
        await consent.record_decision(BOB,True)
        ticket,_=await support_tickets.submit_ticket(ALICE,"ru","Alice initial fixture","unique-fixture-a")
        other,_=await support_tickets.submit_ticket(BOB,"ru","Bob private fixture","unique-fixture-b")
        await support_tickets.save_reply(999,ticket,"Owner answer fixture","owner-local-reply")
        response,data=await self.request("/api/support/thread",json={"ticket_id":ticket,"page":0})
        self.assertEqual(response.status,200)
        self.assertEqual([r["kind"] for r in data["items"]],["initial","reply"])
        self.assertNotIn("Bob private fixture",json.dumps(data))
        self.assertNotIn("notify_owner_id",json.dumps(data))
        response,_=await self.request("/api/support/thread",json={"ticket_id":other,"page":0})
        self.assertEqual(response.status,404)
        response,data=await self.request("/api/support/preview",json={"kind":"followup","ticket_id":ticket,"body":"Alice follow-up fixture"})
        self.assertEqual(response.status,200)
        preview=data["preview"]
        self.assertEqual((await support_tickets.ticket_for(ALICE,ticket)).thread_count,2)
        submission={key:preview[key] for key in ("kind","ticket_id","body","nonce","token")}
        response,data=await self.request("/api/support/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertEqual(data["ticket_id"],ticket)
        self.assertTrue(data["saved"])
        self.bot.send_message.assert_awaited_once()
        self.assertNotIn(submission["body"],self.bot.send_message.await_args.args[1])
        response,data=await self.request("/api/support/thread",json={"ticket_id":ticket,"page":0})
        self.assertEqual(response.status,200)
        self.assertEqual([r["kind"] for r in data["items"]],["initial","reply","followup"])
        self.assertTrue(data["ticket"]["waiting"])
        await support_tickets.close_ticket(999,ticket)
        response,_=await self.request("/api/support/preview",json={"kind":"followup","ticket_id":ticket,"body":"New note"})
        self.assertEqual(response.status,409)

    async def test_support_preview_expiry_and_onboarding_are_enforced(self):
        import support_tickets
        await support_tickets.init()
        request={"kind":"new","ticket_id":None,"body":"Expired test preview"}
        response=await self.client.post("/api/support/preview",json=request)
        self.assertEqual(response.status,401)
        response,_=await self.request("/api/support/preview",BOB,json=request)
        self.assertEqual(response.status,403)
        response,data=await self.request("/api/support/preview",json=request)
        self.assertEqual(response.status,200)
        preview=data["preview"]
        submission={key:preview[key] for key in ("kind","ticket_id","body","nonce","token")}
        issued=int(time.time())-miniapp.SUPPORT_PREVIEW_TTL-1
        fields=json.dumps([ALICE,"new",None,submission["body"],submission["nonce"],issued],ensure_ascii=False,separators=(",",":")).encode("utf-8")
        tag=hmac.new(TOKEN.encode(),b"AntiScam-support-preview-v1\0"+fields,hashlib.sha256).hexdigest()
        response,_=await self.request("/api/support/confirm",json={**submission,"token":f"{issued}.{tag}","confirm":True})
        self.assertEqual(response.status,409)
        self.assertEqual((await support_tickets._list_for(ALICE,0))[0],[])
        self.bot.send_message.assert_not_awaited()

    async def test_web_support_author_close_requires_confirmation_and_preserves_thread(self):
        import support_tickets
        await support_tickets.init()
        await consent.record_decision(BOB,True)
        ticket,_=await support_tickets.submit_ticket(ALICE,"ru","Original ticket fixture","close-local-a")
        response,_=await self.request("/api/support/close/preview",BOB,json={"ticket_id":ticket})
        self.assertEqual(response.status,404)
        response,data=await self.request("/api/support/close/preview",json={"ticket_id":ticket})
        self.assertEqual(response.status,200)
        preview=data["preview"]
        submission={key:preview[key] for key in ("ticket_id","nonce","token")}
        response,_=await self.request("/api/support/close/confirm",BOB,json={**submission,"confirm":True})
        self.assertEqual(response.status,409)
        response,_=await self.request("/api/support/close/confirm",json={**submission,"confirm":False})
        self.assertEqual(response.status,400)
        self.assertEqual((await support_tickets.ticket_for(ALICE,ticket)).status,"open")
        response,data=await self.request("/api/support/close/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertEqual(data,{"closed":True,"already_closed":False})
        response,data=await self.request("/api/support/close/confirm",json={**submission,"confirm":True})
        self.assertEqual(data,{"closed":True,"already_closed":True})
        self.assertIsNone(await support_tickets.save_followup(ALICE,ticket,"A later note","closed-local-followup"))
        row=await support_tickets.ticket_for(ALICE,ticket)
        self.assertEqual((row.status,row.body),("closed","Original ticket fixture"))
        self.bot.send_message.assert_not_awaited()

    async def test_web_review_delete_is_private_one_explicit_action_and_idempotent(self):
        import reviews
        await reviews.init()
        await consent.record_decision(BOB,True)
        await storage.add_payment("fixture-delete",ALICE,99)
        await reviews._save_confirmed(ALICE,4,"Delete this fixture.",time.time(),expected_revision="")
        response,data=await self.request("/api/reviews/delete/preview",json={})
        self.assertEqual(response.status,200)
        preview=data["preview"]
        submission={key:preview[key] for key in ("revision","nonce","token")}
        response,_=await self.request("/api/reviews/delete/confirm",BOB,json={**submission,"confirm":True})
        self.assertEqual(response.status,409)
        response,_=await self.request("/api/reviews/delete/confirm",json={**submission,"confirm":False})
        self.assertEqual(response.status,400)
        self.assertIsNotNone(await reviews.own_review(ALICE))
        response,data=await self.request("/api/reviews/delete/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertEqual(data,{"deleted":True,"already_absent":False})
        response,data=await self.request("/api/reviews/delete/confirm",json={**submission,"confirm":True})
        self.assertEqual(data,{"deleted":True,"already_absent":True})
        self.assertIsNone(await reviews.own_review(ALICE))
        self.bot.send_message.assert_not_awaited()

    async def test_web_stale_delete_cannot_remove_a_newer_review(self):
        import reviews
        await reviews.init()
        await storage.add_payment("fixture-delete-stale",ALICE,99)
        await reviews._save_confirmed(ALICE,4,"Old fixture.",time.time(),expected_revision="")
        response,data=await self.request("/api/reviews/delete/preview",json={})
        self.assertEqual(response.status,200)
        preview=data["preview"]
        self.assertTrue(await reviews._save_confirmed(ALICE,5,"New fixture.",time.time(),expected_revision=preview["revision"]))
        submission={key:preview[key] for key in ("revision","nonce","token")}
        response,_=await self.request("/api/reviews/delete/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,409)
        self.assertEqual((await reviews.own_review(ALICE))[:2],(5,"New fixture."))

    async def test_web_review_preview_is_bound_to_purchase_actor_and_exact_text(self):
        import reviews
        await reviews.init()
        await consent.record_decision(BOB,True)
        await storage.add_payment("fixture-review-alice",ALICE,99)
        request={"rating":4,"body":"Useful test review."}
        response,data=await self.request("/api/reviews/preview",json=request)
        self.assertEqual(response.status,200)
        preview=data["preview"]
        self.assertIsNone(await reviews.own_review(ALICE))
        submission={key:preview[key] for key in ("rating","body","revision","nonce","token")}
        response,_=await self.request("/api/reviews/confirm",BOB,json={**submission,"confirm":True})
        self.assertEqual(response.status,409)
        response,_=await self.request("/api/reviews/confirm",json={**submission,"rating":5,"confirm":True})
        self.assertEqual(response.status,409)
        response,_=await self.request("/api/reviews/confirm",json={**submission,"confirm":False})
        self.assertEqual(response.status,400)
        self.assertIsNone(await reviews.own_review(ALICE))
        response,data=await self.request("/api/reviews/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertFalse(data["already_current"])
        saved=await reviews.own_review(ALICE)
        self.assertEqual(saved[:3],(4,request["body"],"pending"))
        response,data=await self.request("/api/reviews/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,200)
        self.assertTrue(data["already_current"])
        self.assertEqual(await reviews.own_review(ALICE),saved)
        self.bot.send_message.assert_not_awaited()
        response,data=await self.request("/api/reviews/list",BOB,json={"page":0,"verified_only":False})
        self.assertEqual(response.status,200)
        self.assertEqual(data["counts"]["4"],1)
        self.assertEqual(data["items"],[{"rating":4,"text":"","verified":True}])
        self.assertNotIn(request["body"],json.dumps(data))
        self.assertIsNone(data["own"])

    async def test_web_review_list_separates_verified_receipts_refunds_and_own_text(self):
        import reviews
        await reviews.init()
        await consent.record_decision(BOB,True)
        await storage.add_payment("fixture-review-a",ALICE,99)
        await storage.add_payment("fixture-review-b",BOB,55)
        await reviews._save_confirmed(ALICE,5,"Approved public fixture.",time.time(),expected_revision="")
        own=await reviews.own_review(ALICE)
        # Only the test owner approves this clearly synthetic review; no external sends.
        rows=await storage._rows("SELECT id FROM premium_reviews WHERE user_id = ?",ALICE)
        self.assertTrue(await reviews._moderate(999,rows[0][0],own[3],"show"))
        await reviews._save_confirmed(BOB,1,"Private pending fixture.",time.time(),expected_revision="")
        rows=await storage._rows("SELECT rowid FROM payments WHERE user_id = ?",BOB)
        await storage.mark_refunded(rows[0][0])
        response,data=await self.request("/api/reviews/list",json={"page":0,"verified_only":False})
        self.assertEqual(response.status,200)
        self.assertEqual((data["total"],data["counts"]["1"],data["counts"]["5"]),(2,1,1))
        items={r["rating"]:r for r in data["items"]}
        self.assertEqual(items[1],{"rating":1,"text":"","verified":False})
        self.assertEqual(items[5],{"rating":5,"text":"Approved public fixture.","verified":True})
        self.assertNotIn("fixture-review-",json.dumps(data))
        response,data=await self.request("/api/reviews/list",BOB,json={"page":0,"verified_only":True})
        self.assertEqual(response.status,200)
        self.assertEqual(data["total"],1)
        self.assertEqual(data["own"]["body"],"Private pending fixture.")
        self.assertFalse(data["own"]["verified"])
        self.assertTrue(data["can_review"]) # Existing refunded reviewer can still edit, not gain a badge.
        self.assertNotIn("revision",data["own"])

    async def test_web_review_rejects_nonpayment_and_stale_preview(self):
        import reviews
        await reviews.init()
        await consent.record_decision(BOB,True)
        await storage.save_user(BOB,"premium_until",time.time()+86400)
        response,_=await self.request("/api/reviews/preview",BOB,json={"rating":5,"body":""})
        self.assertEqual(response.status,403) # A manual grant is not a recorded payment.
        await storage.add_payment("fixture-review-stale",ALICE,99)
        response,_=await self.request("/api/reviews/preview",json={"rating":1,"body":"test@example.test"})
        self.assertEqual(response.status,400)
        await reviews._save_confirmed(ALICE,3,"Previous fixture.",time.time(),expected_revision="")
        response,data=await self.request("/api/reviews/preview",json={"rating":2,"body":"Older preview fixture."})
        self.assertEqual(response.status,200)
        preview=data["preview"]
        submission={key:preview[key] for key in ("rating","body","revision","nonce","token")}
        self.assertTrue(await reviews._save_confirmed(ALICE,4,"Newer edit fixture.",time.time(),expected_revision=preview["revision"]))
        response,_=await self.request("/api/reviews/confirm",json={**submission,"confirm":True})
        self.assertEqual(response.status,409)
        self.assertEqual((await reviews.own_review(ALICE))[:2],(4,"Newer edit fixture."))

    async def test_history_source_kind_preserves_unknown_legacy_and_exact_new_file(self):
        # Legacy rows stay unknown, while a genuine private API file scan is typed.
        await storage.add_check(ALICE,"legacy.zip","warning")
        await storage.add_check(ALICE,"known.test","safe",kind="link")
        await storage.add_check(ALICE,"QR","unknown",kind="qr")
        response,data=await self.request("/api/upload",headers={"X-Scan-Type":"file","X-File-Name":"typed-note.txt","X-File-Mime":"text/plain","Content-Type":"application/octet-stream"},data=b"Plain data.")
        self.assertEqual(response.status,200)
        mapping={row["target"]:row["type"] for row in data["history"]}
        self.assertEqual(mapping["legacy.zip"],"unknown")
        self.assertEqual(mapping["known.test"],"link")
        self.assertEqual(mapping["typed-note.txt"],"file")
        self.assertIn("qr",mapping.values())
        _,rows=await storage.history(ALICE)
        self.assertTrue(all(len(row)==3 for row in rows))

    async def test_history_activity_is_bounded_to_signed_actor_and_never_charges(self):
        await consent.record_decision(BOB,True)
        await storage.add_check(ALICE,"alice.test","safe")
        await storage.add_check(ALICE,"hidden-alice.test","warning")
        await storage.add_check(BOB,"bob.test","danger")
        before=await storage.used_today(ALICE)
        for days in (7,30):
            response,data=await self.request("/api/history/activity",json={"days":days})
            self.assertEqual(response.status,200)
            result=data["activity"]
            self.assertEqual(result["days"],days)
            self.assertEqual(result["totals"].get("safe"),1)
            self.assertEqual(result["totals"].get("warning"),1)
            self.assertEqual(result["totals"].get("danger"),0)
            self.assertNotIn("alice.test",json.dumps(data))
            self.assertNotIn("bob.test",json.dumps(data))
        response,data=await self.request("/api/history/activity",BOB,json={"days":7})
        self.assertEqual(response.status,200)
        self.assertEqual(data["activity"]["totals"].get("danger"),1)
        self.assertEqual(data["activity"]["totals"].get("safe"),0)
        for body in ({"days":True},{"days":8},{"days":7,"uid":BOB}):
            response,_=await self.request("/api/history/activity",json=body)
            self.assertEqual(response.status,400)
        response=await self.client.post("/api/history/activity",json={"days":7})
        self.assertEqual(response.status,401)
        self.assertEqual(await storage.used_today(ALICE),before)

    async def test_activity_period_export_is_counts_only_and_actor_bound(self):
        await consent.record_decision(BOB, True)
        await storage.add_check(ALICE, "private-alice.test", "safe", kind="link")
        await storage.add_check(BOB, "private-bob.test", "danger", kind="file")
        before = await storage.used_today(ALICE)
        import history_export
        for days in (7, 30):
            response, data = await self.request("/api/history/activity/report", json={"days": days})
            self.assertEqual(response.status, 200)
            self.assertEqual(data["filename"], f"antiscam-activity-{days}d.txt")
            snapshot = await storage.history_activity(ALICE, days)
            self.assertEqual(data["text"], history_export.make_activity_export(snapshot, "ru").decode("utf-8"))
            self.assertNotIn("private-alice", data["text"])
            self.assertNotIn("private-bob", data["text"])
        response, data = await self.request("/api/history/activity/report", BOB, json={"days": 7})
        self.assertEqual(response.status, 200)
        self.assertEqual(data["text"], history_export.make_activity_export(await storage.history_activity(BOB, 7), "ru").decode("utf-8"))
        for body in ({"days": True}, {"days": 8}, {"days": 7, "uid": BOB}):
            response, _ = await self.request("/api/history/activity/report", json=body)
            self.assertEqual(response.status, 400)
        response = await self.client.post("/api/history/activity/report", json={"days": 7})
        self.assertEqual(response.status, 401)
        self.assertEqual(await storage.used_today(ALICE), before)

    async def test_history_report_uses_signed_account_and_redacted_projection(self):
        await consent.record_decision(BOB, True)
        await storage.add_check(ALICE,"https://example.test/secret?token=hidden","warning")
        await storage.add_check(ALICE,"sample.zip","safe")
        await storage.add_check(BOB,"private-bob.test","danger")
        before=await storage.used_today(ALICE)
        response,data=await self.request("/api/history/report",json={"format":"report"})
        self.assertEqual(response.status,200)
        self.assertEqual(data["filename"],"antiscam-history.txt")
        self.assertIn("example[.]test",data["text"])
        self.assertIn("sample",data["text"])
        for excluded in ("secret","token=hidden","private-bob"):
            self.assertNotIn(excluded,data["text"])
        response,data=await self.request("/api/history/report",json={"format":"summary"})
        self.assertEqual(response.status,200)
        self.assertEqual(data["filename"],"antiscam-summary.txt")
        self.assertNotIn("example",data["text"])
        self.assertNotIn("sample",data["text"])
        self.assertNotIn("private-bob",data["text"])
        self.assertEqual(await storage.used_today(ALICE),before)
        response,data=await self.request("/api/history/report",BOB,json={"format":"report"})
        self.assertEqual(response.status,200)
        self.assertNotIn("example",data["text"])
        self.assertIn("private-bob[.]test",data["text"])

    async def test_history_report_rejects_unsigned_and_unaccepted_users(self):
        for body in ({"format":"unknown"},{"format":"report","user_id":BOB}):
            response,_=await self.request("/api/history/report",json=body)
            self.assertEqual(response.status,400)
        response,_=await self.request("/api/history/report",BOB,json={"format":"report"})
        self.assertEqual(response.status,403)
        response=await self.client.post("/api/history/report",json={"format":"report"})
        self.assertEqual(response.status,401)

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
