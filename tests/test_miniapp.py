"""Offline Mini App tests: HMAC, shared SQLite consent, quotas, and HTTP routing."""
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer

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

    async def test_health_and_no_auth_session(self):
        health=await self.client.get("/healthz")
        self.assertEqual(await health.json(),{"status":"ok"})
        self.assertEqual(health.headers["Cache-Control"],"no-store")
        self.assertIn("telegram.org",health.headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin",health.headers)
        resp=await self.client.post("/api/session")
        self.assertEqual(resp.status,401)
        self.assertEqual((await resp.json())["error"],"invalid_auth")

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
