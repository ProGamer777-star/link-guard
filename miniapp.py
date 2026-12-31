"""Authenticated Telegram Mini App API; shares the bot's SQLite and quota.

All endpoints derive the actor exclusively from Telegram-signed initData. No URL
visits, scripts, file execution or third-party uploads. The bearer is not stored.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import time
import unicodedata
from collections import OrderedDict
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, unquote, urlsplit

from aiohttp import web
from aiogram.types import LabeledPrice
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import admin_roles
import admin_overview
from abuse_guard import AbuseGuard, LaneLimits, Limit
from captcha_guard import CaptchaGuard, captcha_image
import billing
import campaigns
import checker
import consent
import extras
import history_export
import large_upload
import file_context
import payment_store
from premium_texts import COPY as PREMIUM_TEXTS
import reviews
import safety_center
import storage
import support_tickets
from texts import TEXTS
from web_assets import public_static, warm_assets

logger = logging.getLogger(__name__)
INDEX = Path(__file__).parent / "web" / "index.html"
AUTH_MAX_AGE = 3600
AUTH_LIMIT = 8192
JSON_LIMIT = 64 * 1024
UPLOAD_LIMIT = 10 * 1024 * 1024  # QR images
FILE_UPLOAD_LIMIT = checker.MAX_DOWNLOAD  # explicit static content inspection
HASH_FILE_LIMIT = 4 * 1024**3
HASH_WORKER = INDEX.parent / "sha256-worker.js"
ZIP_INVENTORY_WORKER = INDEX.parent / "zip-inventory-worker.js"
LOCALE_SCRIPT = INDEX.parent / "locale.js"
SAFETY_VIEW_SCRIPT = INDEX.parent / "safety-view.js"
FAVICON = INDEX.parent / "favicon.svg"
FUTURE_SKEW = 30
SUPPORT_PREVIEW_TTL = 600
REVIEW_PREVIEW_TTL = 600
LEGAL_PREVIEW_TTL = 20 * 60
LEGAL_PREVIEW_LIMIT = 2048
_LEGAL_TOKEN = re.compile(r"[A-Za-z0-9_-]{22}\Z")
_REVIEW_REVISION = re.compile(r"[A-Za-z0-9_-]{0,64}\Z")
_SUPPORT_NONCE = re.compile(r"[A-Za-z0-9_-]{32}\Z")
_SUPPORT_TOKEN = re.compile(r"([0-9]{1,12})\.([a-f0-9]{64})\Z")
_SUPPORT_FIELDS = frozenset({"kind", "ticket_id", "body"})
_BAD_PERCENT = re.compile(r"%(?![0-9a-fA-F]{2})")
_KEY = re.compile(r"[a-zA-Z0-9_]{1,48}\Z")
_HASH = re.compile(r"[a-f0-9]{64}\Z")
# Official production key: https://core.telegram.org/bots/webapps#validating-data-for-third-party-use
_TELEGRAM_PUBLIC_KEY = bytes.fromhex("e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d")
_SIGNATURE = re.compile(r"[A-Za-z0-9_-]{86}(?:==)?\Z")

_USER_NAME = re.compile(r"[A-Za-z0-9_]{5,32}\Z")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None):
        self.status, self.code, self.message = status, code, message
        self.retry_after = retry_after


def _unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def _no_constant(_value):
    raise ValueError("non-finite JSON")


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_no_constant)


def _telegram_signature_valid(fields: dict, token: str) -> bool:
    """Independent Telegram Ed25519 verification, bound to this bot's ID."""
    bot_id, _, _ = token.partition(":")
    signature = fields.get("signature", "")
    if not re.fullmatch(r"[1-9][0-9]{0,15}", bot_id) or not _SIGNATURE.fullmatch(signature):
        return False
    try:
        signature_bytes = base64.b64decode(signature.rstrip("=") + "==", altchars=b"-_", validate=True)
        if len(signature_bytes) != 64:
            return False
        message = bot_id + ":WebAppData\n" + "\n".join(
            f"{key}={value}" for key, value in sorted(fields.items()) if key != "signature")
        Ed25519PublicKey.from_public_bytes(_TELEGRAM_PUBLIC_KEY).verify(signature_bytes, message.encode("utf-8"))
        return True
    except (InvalidSignature, ValueError, binascii.Error):
        return False


def validate_init_data(init_data: str, token: str, *, now: float | None = None) -> dict:
    """HMAC per https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app."""
    invalid = ApiError(401, "invalid_auth", "Не удалось прочитать данные входа Telegram (A2).")
    try:
        if (not isinstance(init_data, str) or not 1 <= len(init_data) <= AUTH_LIMIT
                or not token or _BAD_PERCENT.search(init_data)):
            raise invalid
        pairs = parse_qsl(init_data, strict_parsing=True, keep_blank_values=True,
                          encoding="utf-8", errors="strict", max_num_fields=24)
        fields = _unique_pairs(pairs)
        if any(not _KEY.fullmatch(key) or "\n" in value or "\r" in value or "\x00" in value
               for key, value in fields.items()):
            raise invalid
        received_hash = fields.pop("hash", "")
        if not _HASH.fullmatch(received_hash):
            raise invalid
        check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(received_hash, expected) and not _telegram_signature_valid(fields, token):
            raise ApiError(401, "invalid_auth", "Telegram не подтвердил подпись сеанса (A3). Откройте Mini App заново.")
        value = fields.get("auth_date", "")
        if not re.fullmatch(r"[0-9]{1,12}", value):
            raise invalid
        auth_date, current = int(value), time.time() if now is None else now
        if auth_date > current + FUTURE_SKEW or current - auth_date > AUTH_MAX_AGE:
            raise ApiError(401, "expired_auth", "Сеанс истёк. Откройте приложение заново.")
        user = _json(fields.get("user", ""))
        if (not isinstance(user, dict) or type(user.get("id")) is not int
                or not 0 < user["id"] < 2**52 or user.get("is_bot", False) is not False):
            raise invalid
        name = user.get("first_name", "")
        # The signed numeric ID identifies the account; a cosmetic empty name is not an auth failure.
        sanitized = ("".join(c for c in name[:256] if not unicodedata.category(c).startswith("C"))[:64].strip()
                     if isinstance(name, str) else "") or "Telegram"
        lang = user.get("language_code", "")
        lang = lang.lower().split("-", 1)[0] if isinstance(lang, str) else ""
        actor = {"id": user["id"], "first_name": sanitized, "lang": lang if lang in TEXTS else "en"}
        username = user.get("username")
        # Signed optional display name is a local lookup candidate, not an
        # authorization identity. Do not send it back in the public session.
        if isinstance(username, str) and len(username) <= 32:
            candidate = storage.normalize_username(username)
            if candidate is not None:
                actor["_username_candidate"] = candidate
        return actor
    except ApiError:
        raise
    except (ValueError, UnicodeError, TypeError, RecursionError):
        raise invalid from None


@web.middleware
async def secure_response(request, handler):
    """No CORS, cookies, external redirects or credential-bearing access logs."""
    try:
        response = await handler(request)
    except ApiError as exc:
        response = web.json_response({"error": exc.code, "message": exc.message}, status=exc.status)
        if exc.retry_after is not None:
            response.headers["Retry-After"] = str(exc.retry_after)
    except large_upload.UploadError as exc:
        response = web.json_response({"error": exc.code, "message": exc.message}, status=exc.status)
    except web.HTTPException as exc:
        response = web.json_response({"error": "invalid_request", "message": "Запрос не поддерживается."}, status=exc.status)
    except Exception as exc:
        # Never log submitted URLs/text, auth material, or exception messages from providers.
        logger.warning("Mini App request failed (%s)", type(exc).__name__)
        response = web.json_response({"error": "service_unavailable", "message": "Сервис временно недоступен."}, status=503)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self' 'unsafe-inline' https://telegram.org; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; "
        "connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors https://web.telegram.org https://*.telegram.org https://t.me")
    return response




class MiniApi:
    def __init__(self, bot, token: str, *, bot_username: str, sb_key: str, vt_key: str, captcha=None, on_referral=None):
        if not token:
            raise ValueError("Bot token required")
        if not isinstance(bot_username, str) or not _USER_NAME.fullmatch(bot_username):
            raise ValueError("Bot username required")
        self.bot, self.token = bot, token
        self.bot_link = f"https://t.me/{bot_username}"
        self.sb_key, self.vt_key = sb_key, vt_key
        self.captcha = captcha if captcha is not None else CaptchaGuard()
        self.on_referral = on_referral
        self.uploads = large_upload.Uploads()
        self.legal_previews = OrderedDict()  # ephemeral, actor-bound legal version/language only
        logger.info("Mini App large file content limit: %d bytes", self.uploads.limit)
        # Independent bounded lanes keep web bursts from exhausting the bot's own update slots.
        self.guard = AbuseGuard()
        # One anonymous/global budget per lane, not keyed to IP or caller-supplied forwarding
        # headers. This admits HMAC validation only; the verified-user guard holds the actual work.
        public_limits = {kind: LaneLimits(limit, limit, limit) for kind, limit in {
            "light": Limit(120, 60, 32), "heavy": Limit(48, 24, 12), "control": Limit(64, 32, 16)
        }.items()}
        self.public_guard = AbuseGuard(limits=public_limits, max_keys=4)

    def actor(self, request) -> dict:
        kind = ("heavy" if request.path in {"/api/check", "/api/upload", "/api/file/hash", "/api/file/large/start", "/api/file/large/finish"}
                else "light" if request.path in {"/api/session", "/api/file/large/chunk", "/api/file/large/status"} else "control")
        permit = self.public_guard.admit(None, None, kind=kind)
        if not permit.allowed:
            raise ApiError(429, "rate_limited", "Слишком много запросов. Подождите немного.",
                           retry_after=max(permit.retry_after, 1))
        with permit:
            return self._verified_actor(request)

    def _verified_actor(self, request) -> dict:
        headers = request.headers.getall("Authorization", [])
        telegram = request.headers.getall("X-Telegram-Init-Data", [])
        if (len(headers) > 1 or len(telegram) > 1 or
                (headers and not headers[0].startswith("tma ")) or
                (headers and telegram and headers[0][4:] != telegram[0])):
            raise ApiError(401, "invalid_auth", "Не удалось прочитать данные входа Telegram (A1).")
        data = telegram[0] if telegram else headers[0][4:] if headers else ""
        if not data:
            raise ApiError(401, "invalid_auth", "Данные входа Telegram не получены (A1).")
        return validate_init_data(data, self.token)

    def admit(self, actor, kind="light"):
        permit = self.guard.admit(actor["id"], actor["id"], kind=kind)
        if not permit.allowed:
            raise ApiError(429, "rate_limited", "Слишком много запросов. Подождите немного.",
                           retry_after=max(permit.retry_after, 1))
        return permit

    async def status(self, actor):
        verified, stored_lang = await storage.get_user(actor["id"])
        accepted = await consent.has_accepted(actor["id"])
        actor["lang"] = stored_lang if stored_lang in TEXTS else actor["lang"]
        return verified, accepted

    async def ready(self, actor):
        verified, accepted = await self.status(actor)
        if not (verified and accepted):
            raise ApiError(403, "onboarding_required", "Сначала примите документы и подтвердите аккаунт здесь или в личном чате бота.")

    async def account(self, uid):
        status = await billing.account_status(uid)
        # Owner/test-free operation may grant unlimited checks without any active
        # Premium term. Do not present it as a purchased subscription.
        if not status.premium:
            plan = "free"
        elif not billing.enabled() or billing.is_admin(uid):
            plan = "premium" if status.premium_until > time.time() else "unlimited"
        else:
            # In paid operation, a regular account was Premium at the same
            # snapshot used to compute its quota. Avoid a label race at expiry.
            plan = "premium"
        return {"premium": status.premium, "plan_kind": plan, "remaining": status.remaining,
                "free_daily": status.daily_limit, "premium_until": status.premium_until,
                "used_today": status.used_today, "reset_at": status.reset_at}

    async def history(self, uid, lang):
        rows = await storage.history_with_kind(uid, limit=storage.HISTORY_LIMIT)
        return [{"target": history_export.display_target(target, lang),
                 "verdict": verdict if verdict in history_export.VERDICTS else "unknown", "created": created,
                 "type": kind if kind in ("link","file","qr") else "unknown"}
                for target, verdict, created, kind in rows]

    async def settings(self, uid):
        mode = await storage.get_alert_mode(uid)
        return {"news": await campaigns.has_news(uid), "alert_mode": mode if mode in {"me", "chat"} else "chat"}

    async def session(self, request):
        actor = self.actor(request)
        with self.admit(actor):
            if request.can_read_body:
                await json_body(request, set())
            verified, accepted = await self.status(actor)
            result = {"user": {key: actor[key] for key in ("id", "first_name", "lang")},
                      "verified": verified, "accepted": accepted,
                      "account": None, "referral": None, "history": [], "plans": [], "settings": None,
                      "is_admin": False, "bot_link": self.bot_link, "file_content_limit": max(FILE_UPLOAD_LIMIT,self.uploads.available_limit)}
            if verified and accepted:
                uid = actor["id"]
                if actor.get("_username_candidate"):
                    try:
                        await storage.remember_web_identity_candidate(uid, actor["_username_candidate"])
                    except sqlite3.Error:
                        # Optional username lookup must not block an otherwise
                        # working signed session. Numeric identity is unchanged.
                        logger.debug("Mini App username lookup candidate could not be saved")
                referral = await storage.referral_progress(uid)
                result.update(account=await self.account(uid), history=await self.history(uid, actor["lang"]),
                              referral={"confirmed": referral.confirmed, "goal": billing.REFERRAL_GOAL,
                                        "progress": referral.progress, "earned_months": referral.earned_months,
                                        "link": f"{self.bot_link}?start=ref_{uid}"},
                              plans=[{"months": m, "stars": billing.plan_price(m)}
                                     for m in billing.TERMS if billing.plan_available(m)],
                              settings=await self.settings(uid), is_admin=await admin_roles.is_admin(uid))
            return web.json_response(result)

    async def legal_documents(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            data=await json_body(request,{"lang"},exact=False)
            _verified,accepted=await self.status(actor)
            lang=data.get("lang",actor["lang"])
            if not isinstance(lang,str) or lang not in TEXTS:
                raise invalid_request()
            # Use exactly the version and trusted local text delivered by the bot.
            # Return plain text, never executable HTML. Escaping in the Markdown
            # loader is reversed only for the browser to display as textContent.
            documents={}
            for kind in ("terms","privacy"):
                documents[kind]=[unescape(page.replace("<b>","").replace("</b>",""))
                                 for page in consent.legal.pages(kind,lang)]
            now=time.monotonic()
            while self.legal_previews and next(iter(self.legal_previews.values()))[1]<=now:
                self.legal_previews.popitem(last=False)
            token=secrets.token_urlsafe(16)
            self.legal_previews[actor["id"]]=(token,now+LEGAL_PREVIEW_TTL,consent.legal.VERSION,lang)
            self.legal_previews.move_to_end(actor["id"])
            while len(self.legal_previews)>LEGAL_PREVIEW_LIMIT:
                self.legal_previews.popitem(last=False)
            return web.json_response({"version":consent.legal.VERSION,"lang":lang,"accepted":accepted,
                                      "token":token,"copy":consent.COPY[lang],"documents":documents})

    async def legal_decision(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            data=await json_body(request,{"version","token","accepted","confirm"})
            token=data["token"]
            if (not isinstance(token,str) or not _LEGAL_TOKEN.fullmatch(token)
                    or type(data["accepted"]) is not bool or data["confirm"] is not True):
                raise invalid_request()
            uid=actor["id"]
            preview=self.legal_previews.get(uid)
            if (preview is None or preview[1]<=time.monotonic() or preview[2]!=consent.legal.VERSION
                    or data["version"]!=preview[2] or not hmac.compare_digest(token,preview[0])):
                raise ApiError(409,"legal_preview_expired","Редакция или окно согласия устарели. Откройте документы заново.")
            # Consume before awaits to prevent stale/replayed decisions; if it
            # fails, the user can load a fresh copy. No marketing subscription or
            # charge is created, and account verification remains a separate step.
            self.legal_previews.pop(uid,None)
            lang=preview[3]
            if data["accepted"]:
                await storage.save_user(uid,"lang",lang)
            await consent.record_decision(uid,data["accepted"])
            verified,accepted=await self.status(actor)
            return web.json_response({"accepted":accepted,"verified":verified,"lang":lang,"version":consent.legal.VERSION})

    async def issue_captcha(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await json_body(request, set())
            verified, accepted = await self.status(actor)
            if not accepted:
                raise ApiError(403, "onboarding_required", "Сначала примите документы здесь или в личном чате бота.")
            if verified:
                return web.json_response({"verified": True})
            uid = actor["id"]
            issued = self.captcha.issue(uid, web=True)
            if issued.status == "issued":
                challenge = issued.challenge
                try:
                    image = await asyncio.to_thread(captcha_image, challenge.code)
                    if not self.captcha.bind_web(uid, challenge.token, image):
                        raise ApiError(409, "captcha_expired", "Проверка устарела. Обнови картинку.")
                except BaseException:
                    self.captcha.abort(uid, challenge.token, web=True)
                    raise
            picture = self.captcha.web_picture(uid)
            if picture is None:
                seconds = 1 if issued.status == "active" else max(issued.retry_after, 1)
                raise ApiError(429, "captcha_wait", f"Подожди {seconds} сек. и обнови картинку.", retry_after=seconds)
            token, image = picture
            return web.json_response({"verified": False, "challenge": token,
                                      "image": base64.b64encode(image).decode("ascii")})

    async def verify_captcha(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            data = await json_body(request, {"challenge", "answer"})
            token, answer = data["challenge"], data["answer"]
            if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16}", token)
                    or not isinstance(answer, str) or len(answer) > 5):
                raise invalid_request()
            verified, accepted = await self.status(actor)
            if not accepted:
                raise ApiError(403, "onboarding_required", "Сначала примите документы здесь или в личном чате бота.")
            if verified:
                return web.json_response({"verified": True})
            uid = actor["id"]
            result = self.captcha.check_web(uid, token, answer)
            if result.status == "passed":
                # Both interfaces use the same durable transaction; referral awards remain idempotent.
                if not await consent.has_accepted(uid):
                    raise ApiError(403, "onboarding_required", "Сначала примите документы здесь или в личном чате бота.")
                referral = await storage.confirm_user_with_referral(uid)
                if self.on_referral is not None and referral is not None:
                    try:
                        await self.on_referral(self.bot, referral)
                    except Exception:
                        logger.warning("Mini App referral notification failed")
                return web.json_response({"verified": True})
            return web.json_response({"verified": False, "status": result.status,
                                      "retry_after": result.retry_after})

    async def reserve_quota(self, actor):
        if not await billing.take_check(actor["id"]):
            raise ApiError(429, "quota_exhausted", "Дневной лимит проверок исчерпан.")

    async def result(self, actor, flags, *, kind, target=None, details=None):
        # A lack of indicators in heuristic or passive checks is never proof of safety.
        levels = {flag["level"] for flag in flags}
        verdict = "danger" if "critical" in levels else "warning" if "warning" in levels else "unknown"
        lang = actor["lang"]
        messages = {
            "ru": {"danger": "Обнаружены серьёзные признаки угрозы", "warning": "Обнаружены признаки риска или проверка неполная",
                   "unknown": "Явных признаков не найдено. Безопасность не подтверждена.",
                   "description": "Оценка ограничена доступными признаками. Не открывайте сомнительные материалы и не вводите личные данные."},
            "en": {"danger": "Serious threat indicators found", "warning": "Risk indicators found or check incomplete",
                   "unknown": "No clear indicators found. Safety is not confirmed.",
                   "description": "The assessment is limited to available signals. Do not open suspicious material or enter personal data."},
            "uk": {"danger": "Виявлено серйозні ознаки загрози", "warning": "Виявлено ознаки ризику або перевірка неповна",
                   "unknown": "Явних ознак не виявлено. Безпека не підтверджена.",
                   "description": "Оцінка обмежена доступними ознаками. Не відкривайте підозрілі матеріали та не вводьте особисті дані."},
            "es": {"danger": "Se detectaron indicios graves", "warning": "Indicios de riesgo o revisión incompleta",
                   "unknown": "Sin indicios claros. La seguridad no está confirmada.",
                   "description": "La evaluación se limita a las señales disponibles. No abras material sospechoso ni introduzcas datos personales."},
        }[lang]
        if kind == "file" and details is not None and not details.get("risk_indicators"):
            if (details.get("inspection") or {}).get("complete"):
                verdict = "safe"
                messages["safe"] = messages["unknown"]
            else:
                verdict = "unknown"
                messages["unknown"] = TEXTS[lang]["file_flags"]["incomplete_title"]
        # Match chat privacy: dedicated text never enters history; QR raw contents never enter history.
        # Consent may have changed during a long scan; discard its result instead of saving it then.
        await self.ready(actor)
        if target is not None:
            await storage.add_check(actor["id"], target, verdict, kind=kind if kind in ("link","file","qr") else None)
        return web.json_response({"verdict": verdict, "title": messages[verdict], "description": messages["description"],
                                  "flags": flags[:32], "account": await self.account(actor["id"]),
                                  "history": await self.history(actor["id"], actor["lang"]), **({"file": details} if details is not None else {})})

    async def check(self, request):
        actor = self.actor(request)
        with self.admit(actor, "heavy"):
            await self.ready(actor)
            data = await json_body(request, {"type", "value"})
            mode, raw = data["type"], data["value"]
            if not isinstance(raw, str) or not raw.strip() or mode not in ("link", "text"):
                raise invalid_request()
            if len(raw) > (checker.MAX_URL_LENGTH if mode == "link" else extras.MAX_TEXT):
                raise invalid_request()
            if mode == "link":
                value = raw.strip()
                if not value.lower().startswith(("http://", "https://")):
                    # Respect existing bare-domain extraction without repairing ambiguous syntax.
                    matches = checker.extract_urls(value)
                    if len(matches) != 1 or matches[0].lower() != "https://" + value.lower():
                        raise invalid_request()
                    value = matches[0]
                await self.reserve_quota(actor)
                checked = await checker.analyze_url(value, self.sb_key, self.vt_key)
                target = checked.domain or TEXTS[actor["lang"]]["d_unknown"]
                return await self.result(actor, self.url_flags(checked, actor["lang"]), kind=mode, target=target)
            await self.reserve_quota(actor)
            lang = actor["lang"]
            texts = TEXTS[lang]["scam"]
            flags = [{"level": "warning", "text": texts.get(code, safety_center.COPY[lang]["scam_unknown"])}
                     for code in extras.scam_signs(raw)]
            return await self.result(actor, flags, kind=mode)

    @staticmethod
    def url_flags(result, lang):
        labels = TEXTS[lang]["url_flags"]
        flags = []
        for flag in sorted(result.flags, key=lambda x: {"critical": 0, "warning": 1}.get(x.level, 2))[:32]:
            template = labels.get(flag.code, flag.text)
            try:
                value = template.format(**flag.meta)
            except (KeyError, ValueError):
                value = flag.text
            flags.append({"level": flag.level, "text": value[:300]})
        return flags

    async def file_context(self, request):
        actor = self.actor(request)
        with self.admit(actor):
            await self.ready(actor)
            data = await json_body(request, {"token"})
            context = file_context.contexts.get(actor["id"], data["token"])
            if context is None:
                raise ApiError(404, "file_context_expired", "Отчёт недоступен. Отправьте файл боту ещё раз.")
            report = file_context.describe(context.result, actor["lang"])
            return web.json_response({"file": report, "followup_available": not context.claimed})

    async def check_file_hash(self, request):
        actor = self.actor(request)
        with self.admit(actor, "heavy"):
            await self.ready(actor)
            data = await json_body(request, {"name", "size", "mime", "sha256", "context"}, exact=False)
            if not {"name", "size", "mime", "sha256"} <= data.keys():
                raise invalid_request()
            name, size, mime, digest = (data[key] for key in ("name", "size", "mime", "sha256"))
            if (not isinstance(name, str) or not 1 <= len(name) <= 255
                    or any(unicodedata.category(c) in {"Cs", "Cc"} for c in name)
                    or type(size) is not int or not 0 <= size <= HASH_FILE_LIMIT
                    or not isinstance(mime, str) or len(mime) > 100
                    or not re.fullmatch(r"[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+", mime)
                    or not isinstance(digest, str) or not _HASH.fullmatch(digest)):
                raise invalid_request()
            context = None
            if "context" in data:
                context = file_context.contexts.get(actor["id"], data["context"])
                if context is None:
                    raise ApiError(404, "file_context_expired", "Отчёт недоступен. Отправьте файл боту ещё раз.")
                if not file_context.matches(context, name, size, digest):
                    raise ApiError(400, "file_mismatch", "Выбранный файл не совпадает с исходным отчётом по имени, размеру или хэшу.")
                if context.claimed:
                    raise ApiError(409, "file_context_used", "Подробная проверка уже начата. Для новой проверки выберите другой файл.")
                # The original private chat check already consumed quota. One follow-up
                # can complete it; claim synchronously before provider/network awaits.
                context.claimed = True
            else:
                await self.reserve_quota(actor)
            checked = context.result if context and context.result.inspection is not None else await checker.check_file_hash(name, size, mime.lower(), digest, self.vt_key)
            lang = actor["lang"]
            labels = TEXTS[lang]["file_flags"]
            flags = [{"level": level, "text": labels.get(code, code).format(**meta)}
                     for level, code, meta in checked.flags]
            info = {"ru": "SHA-256 рассчитан на устройстве; файл не загружался. Проверены метаданные и доступная репутация хэша.",
                    "en": "SHA-256 computed on your device; file not uploaded. Metadata and available hash reputation checked.",
                    "uk": "SHA-256 обчислено на пристрої; файл не завантажувався. Перевірено метадані й доступну репутацію хешу.",
                    "es": "SHA-256 calculado en tu dispositivo; el archivo no se subió. Se revisaron metadatos y reputación disponible del hash."}[lang]
            flags.append({"level": "info", "text": info})
            if not checked.vt_stats and checked.inspection is None:
                flags.append({"level": "info", "text": {"ru": "Репутация SHA-256 недоступна; проверка ограничена метаданными.",
                    "en": "SHA-256 reputation unavailable; only metadata could be evaluated.",
                    "uk": "Репутація SHA-256 недоступна; оцінено лише метадані.",
                    "es": "Reputación SHA-256 no disponible; solo se evaluaron metadatos."}[lang]})
            target, _kind = history_export.sanitize_target(name)
            response = await self.result(actor, flags, kind="file", target=target or TEXTS[lang]["d_unknown"],
                                         details=file_context.describe(checked, lang))
            if context is not None:
                context.result = checked
            return response

    async def large_start(self, request):
        actor=self.actor(request)
        with self.admit(actor,"heavy"):
            await self.ready(actor)
            data=await json_body(request,{"name","size","mime","context"},exact=False)
            if not {"name","size","mime"}<=data.keys(): raise invalid_request()
            name,size,mime=data["name"],data["size"],data["mime"]
            if (not isinstance(name,str) or not 1<=len(name)<=255 or any(unicodedata.category(c) in {"Cs","Cc"} for c in name)
                or type(size) is not int or size<=FILE_UPLOAD_LIMIT
                or not isinstance(mime,str) or len(mime)>100 or not re.fullmatch(r"[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+",mime)):
                raise invalid_request()
            context_token=data.get("context")
            context=None
            if "context" in data:
                context=file_context.contexts.get(actor["id"],context_token)
                if context is None: raise ApiError(404,"file_context_expired","Отчёт недоступен. Отправьте файл боту ещё раз.")
                if context.claimed: raise ApiError(409,"file_context_used","Подробная проверка уже начата.")
                if not file_context.matches(context,name,size,context.result.sha256):
                    raise ApiError(400,"file_mismatch","Файл не совпадает с исходным отчётом.")
            u=self.uploads.start(actor["id"],name,size,mime.lower(),context_token)
            u.context_snapshot=context
            u.busy=True
            try:
                if context_token is None: await self.reserve_quota(actor)
            except BaseException:
                self.uploads.remove(u); raise
            finally: u.busy=False
            return web.json_response({"token":u.token,"chunk_size":large_upload.CHUNK_SIZE,"size":u.size})

    async def large_chunk(self, request):
        actor=self.actor(request)
        with self.admit(actor,"light"):
            await self.ready(actor)
            token=request.headers.get("X-Upload-Token","")
            offset=request.headers.get("X-Upload-Offset","")
            if request.content_type!="application/octet-stream" or not re.fullmatch(r"[0-9]{1,10}",offset): raise invalid_request()
            u=self.uploads.get(actor["id"],token)
            if u.busy: raise ApiError(409,"upload_busy","Сканер уже обрабатывает часть файла.")
            u.busy=u.receiving=True
            try:
                data=await read_cancellable_chunk(request,u)
                if u.cancel_requested:
                    raise ApiError(409,"upload_cancelled","Загрузка отменена.")
                task=asyncio.create_task(asyncio.to_thread(self.uploads.append,u,int(offset),data))
                try: received=await asyncio.shield(task)
                except asyncio.CancelledError:
                    await task;raise
                if u.cancel_requested:
                    raise ApiError(409,"upload_cancelled","Загрузка отменена.")
                return web.json_response({"received":received})
            finally:
                u.receiving=u.busy=False
                if u.cancel_requested:
                    self.uploads.remove(u)

    async def large_status(self, request):
        actor=self.actor(request)
        with self.admit(actor,"light"):
            await self.ready(actor)
            data=await json_body(request,{"token","name","size","mime"})
            name,size,mime=data["name"],data["size"],data["mime"]
            if (not isinstance(name,str) or not 1<=len(name)<=255 or
                    type(size) is not int or size<=0 or not isinstance(mime,str) or len(mime)>100):
                raise invalid_request()
            u=self.uploads.get(actor["id"],data["token"])
            if u.busy:
                raise ApiError(409,"upload_busy","Подождите завершения текущей операции.")
            if name!=u.name or size!=u.size or mime.lower()!=u.mime:
                raise ApiError(400,"file_mismatch","Выберите исходный файл.")
            # The selected file's prefix must be verified client-side before
            # resuming from the server-committed offset. Do not retain bytes or
            # charge another check merely to ask for this owner-bound status.
            now=self.uploads.clock()
            remaining=int(min(large_upload.IDLE_TTL-(now-u.touched),large_upload.ABS_TTL-(now-u.created)))
            try:
                valid=u.path.is_file() and u.path.stat().st_size==u.received
            except OSError:
                valid=False
            if remaining<=0 or not valid:
                self.uploads.remove(u)
                raise ApiError(404,"upload_expired","Загрузка не найдена или устарела.")
            return web.json_response({"received":u.received,"chunk_size":large_upload.CHUNK_SIZE,
                                      "prefix_sha256":u.digest.hexdigest(),"seconds_left":remaining})

    async def large_cancel(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            data=await json_body(request,{"token"})
            u=self.uploads.get(actor["id"],data["token"])
            if u.busy:
                if not u.receiving:
                    raise ApiError(409,"upload_busy","Подождите завершения текущей операции.")
                # A cancelled browser request may still be unwinding on the server.
                # Mark the active chunk for removal after its reader/writer has stopped;
                # never remove a file while its worker is using it.
                u.cancel_requested=True
                u.cancel_event.set()
                return web.json_response({"cancelled":True,"pending_cleanup":True})
            self.uploads.remove(u)
            return web.json_response({"cancelled":True})

    async def large_finish(self, request):
        actor=self.actor(request)
        with self.admit(actor,"heavy"):
            await self.ready(actor)
            data=await json_body(request,{"token"})
            u=self.uploads.get(actor["id"],data["token"])
            if u.busy or u.received!=u.size: raise ApiError(409,"upload_incomplete","Загрузка ещё не завершена.")
            u.busy=True
            try:
                digest=u.digest.hexdigest()
                context=None
                if u.context:
                    # The linked private report was authorized at upload start. A slow
                    # upload may outlive its menu token, but not its owner-bound job.
                    context=u.context_snapshot
                    if context is None: raise ApiError(404,"file_context_expired","Отчёт недоступен. Отправьте файл боту ещё раз.")
                    if context.claimed: raise ApiError(409,"file_context_used","Подробная проверка уже начата.")
                    if not file_context.matches(context,u.name,u.size,digest): raise ApiError(400,"file_mismatch","Файл не совпадает с исходным отчётом.")
                    context.claimed=True
                checked=checker._file_metadata(u.name,u.size,u.mime)
                checked.sha256=digest;checked.downloaded=True
                async with checker._FILE_GATE:
                    task=asyncio.create_task(asyncio.to_thread(checker.inspect_file_path,checked,u.path,self.uploads.disk_budget))
                    try: await asyncio.shield(task)
                    except asyncio.CancelledError:
                        await task;raise
                # Delete all transient input and nested spools before external hash lookup.
                self.uploads.remove(u)
                await checker._apply_file_hash_reputation(checked,self.vt_key)
                checked=checker._finish_file(checked)
                lang=actor["lang"]
                labels=TEXTS[lang]["file_flags"]
                flags=[{"level":level,"text":labels.get(code,code).format(**meta)} for level,code,meta in checked.flags]
                target,_kind=history_export.sanitize_target(u.name)
                response=await self.result(actor,flags,kind="file",target=target or TEXTS[lang]["d_unknown"],details=file_context.describe(checked,lang))
                if context is not None: context.result=checked
                return response
            finally:
                self.uploads.remove(u)

    async def upload(self, request):
        actor = self.actor(request)
        with self.admit(actor, "heavy"):
            await self.ready(actor)
            mode = request.headers.get("X-Scan-Type", "")
            name = request.headers.get("X-File-Name", "")
            mime = request.headers.get("X-File-Mime", "application/octet-stream")
            if (mode not in {"file", "qr"} or request.content_type != "application/octet-stream"
                    or not 1 <= len(name) <= 1024 or _BAD_PERCENT.search(name) or len(mime) > 100
                    or not re.fullmatch(r"[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+", mime)):
                raise invalid_request()
            try:
                name = unquote(name, encoding="utf-8", errors="strict")
            except UnicodeError:
                raise invalid_request() from None
            if not 1 <= len(name) <= 255 or any(unicodedata.category(c) in {"Cs", "Cc"} for c in name):
                raise invalid_request()
            data = await read_body(request, FILE_UPLOAD_LIMIT if mode == "file" else UPLOAD_LIMIT)
            if not data and mode == "qr":
                raise invalid_request()
            context = None
            if mode == "file" and request.headers.get("X-File-Context"):
                context = file_context.contexts.get(actor["id"], request.headers["X-File-Context"])
                if context is None:
                    raise ApiError(404, "file_context_expired", "Отчёт недоступен. Отправьте файл боту ещё раз.")
                if not file_context.matches(context, name, len(data), hashlib.sha256(data).hexdigest()):
                    raise ApiError(400, "file_mismatch", "Файл не совпадает с исходным отчётом.")
                if context.claimed:
                    raise ApiError(409, "file_context_used", "Подробная проверка уже начата.")
                context.claimed = True
            else:
                await self.reserve_quota(actor)
            lang = actor["lang"]
            if mode == "file":
                # Explicit user upload, bounded temporary memory only.
                class UploadedFile:
                    async def download(self, _file_id, *, destination):
                        destination.write(data)
                message = SimpleNamespace(document=SimpleNamespace(file_name=name, file_size=len(data),
                                                                    mime_type=mime, file_id="upload"))
                checked = await checker.check_file(UploadedFile(), message, self.vt_key, inspect_content=True)
                labels = TEXTS[lang]["file_flags"]
                flags = [{"level": level, "text": labels.get(code, code).format(**meta)}
                         for level, code, meta in checked.flags]
                # Store only a recognised printable basename, never a path/untrusted raw name.
                target, _kind = history_export.sanitize_target(name)
                response = await self.result(actor, flags, kind=mode, target=target or TEXTS[lang]["d_unknown"], details=file_context.describe(checked, lang))
                if context is not None:
                    context.result = checked
                return response
            codes, complete = await asyncio.to_thread(extras.scan_qr, data)
            flags = []
            for code in codes[:3]:
                if code.lower().startswith("tg://login"):
                    flags.append({"level": "critical", "text": TEXTS[lang]["tg_login"]})
                elif code.lower().startswith(("http://", "https://")):
                    flags.extend(self.url_flags(await checker.analyze_url(code, self.sb_key, self.vt_key), lang))
                else:
                    flags.append({"level": "warning", "text": {"ru": "Содержимое QR скрыто; тип данных не проверен.",
                        "en": "QR content hidden; data type not verified.", "uk": "Вміст QR приховано; тип даних не перевірено.",
                        "es": "Contenido QR oculto; tipo no verificado."}[lang]})
            if not complete or len(codes) > 3 or not codes:
                flags.append({"level": "warning", "text": {"ru": "QR не найден или распознан не полностью.",
                    "en": "No QR found or decoding incomplete.", "uk": "QR не знайдено або розпізнано не повністю.",
                    "es": "QR no encontrado o decodificación incompleta."}[lang]})
            # Always generic QR marker; decoded address or non-web payload never stored.
            return await self.result(actor, flags, kind=mode, target="QR")

    async def change_settings(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"news", "alert_mode", "lang"}, exact=False)
            if not data or ("news" in data and type(data["news"]) is not bool) or (
                    "alert_mode" in data and data["alert_mode"] not in ("me", "chat")) or (
                    "lang" in data and (not isinstance(data["lang"], str) or data["lang"] not in TEXTS)):
                raise invalid_request()
            if "news" in data:
                await campaigns.set_news(actor["id"], data["news"])
            if "alert_mode" in data:
                await storage.save_user(actor["id"], "alert_mode", data["alert_mode"])
            if "lang" in data:
                await storage.save_user(actor["id"], "lang", data["lang"])
                actor["lang"] = data["lang"]
            result = {"settings": await self.settings(actor["id"])}
            if "lang" in data:
                result["lang"] = actor["lang"]
            return web.json_response(result)

    @staticmethod
    def _support_page(value):
        if type(value) is not int or not 0 <= value <= 10000:
            raise invalid_request()
        return value

    @staticmethod
    def _support_ticket_id(value):
        if type(value) is not int or not 0 < value < 2**53:
            raise invalid_request()
        return value

    @classmethod
    def _support_input(cls, data):
        kind, ticket_id, body = data["kind"], data["ticket_id"], data["body"]
        if kind not in ("new", "followup") or not isinstance(body, str):
            raise invalid_request()
        if kind == "new":
            if ticket_id is not None:
                raise invalid_request()
        else:
            ticket_id = cls._support_ticket_id(ticket_id)
        if not support_tickets._bounded(body):
            raise invalid_request()
        return kind, ticket_id, body.strip()

    def _support_tag(self, uid, kind, ticket_id, body, nonce, issued):
        # Distinct signed scope from Telegram initData; bind the exact normalized
        # text and actor to the one preview without storing a server-side draft.
        fields = json.dumps([uid, kind, ticket_id, body, nonce, issued], ensure_ascii=False,
                            separators=(",", ":")).encode("utf-8")
        return hmac.new(self.token.encode("utf-8"), b"AntiScam-support-preview-v1\0" + fields,
                        hashlib.sha256).hexdigest()

    async def safety_guide(self, request):
        actor=self.actor(request)
        with self.admit(actor,"light"):
            data=await json_body(request,{"lang"},exact=False)
            await self.status(actor)
            lang=data.get("lang",actor["lang"])
            if not isinstance(lang,str) or lang not in TEXTS:
                raise invalid_request()
            # Static, localized educational copy. No incident details are requested,
            # no checklist state is stored, and this is not account diagnostics.
            return web.json_response({"lang":lang,"guide":safety_center.web_guide(lang)})

    async def support_list(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"page"})
            page, uid = self._support_page(data["page"]), actor["id"]
            rows, more = await support_tickets._list_for(uid, page)
            return web.json_response({"items": [{"id": tid, "status": status, "activity_at": activity,
                                                 "answered": bool(answered)}
                                                for tid, status, activity, answered in rows],
                                      "page": page, "more": more, "limits": await support_tickets.limits_for_user(uid)})

    async def support_thread(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"ticket_id", "page"})
            ticket_id = self._support_ticket_id(data["ticket_id"])
            page = self._support_page(data["page"])
            uid = actor["id"]
            ticket = await support_tickets.ticket_for(uid, ticket_id)
            if ticket is None:
                raise ApiError(404, "support_ticket_not_found", "Обращение не найдено.")
            last_page = min(10000, max(0, (ticket.thread_count-1)//support_tickets.PAGE))
            page = min(page, last_page)
            rows, more = await support_tickets._conversation_page(uid, ticket_id, page)
            return web.json_response({"ticket": {"id": ticket.id, "status": ticket.status, "created": ticket.created,
                                                  "waiting": ticket.status == "open" and ticket.waiting_since is not None,
                                                  "thread_count": ticket.thread_count, "closed_at": ticket.closed_at},
                                      "items": [{"kind": kind, "created": created, "body": body}
                                                for kind, _id, created, body, _state in rows],
                                      "page": page, "more": more, "last_page": last_page})

    async def support_preview(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, _SUPPORT_FIELDS)
            kind, ticket_id, body = self._support_input(data)
            uid = actor["id"]
            limits = await support_tickets.limits_for_user(uid)
            if not limits["available"]:
                raise ApiError(503, "support_unavailable", "Поддержка временно недоступна.")
            if kind == "followup":
                ticket = await support_tickets.ticket_for(uid, ticket_id)
                if ticket is None:
                    raise ApiError(404, "support_ticket_not_found", "Обращение не найдено.")
                if ticket.status != "open":
                    raise ApiError(409, "support_closed", "Обращение уже закрыто.")
            if not limits["new_remaining" if kind == "new" else "followup_remaining"]:
                raise ApiError(429, "support_limit", "Достигнут лимит обращений за 24 часа.")
            nonce, issued = secrets.token_urlsafe(24), int(time.time())
            tag = self._support_tag(uid, kind, ticket_id, body, nonce, issued)
            return web.json_response({"preview": {"kind": kind, "ticket_id": ticket_id, "body": body,
                                                   "nonce": nonce, "token": f"{issued}.{tag}",
                                                   "expires_in": SUPPORT_PREVIEW_TTL}})

    async def support_confirm(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, _SUPPORT_FIELDS | {"nonce", "token", "confirm"})
            kind,ticket_id,body = self._support_input(data)
            token,nonce = data["token"],data["nonce"]
            if (data["confirm"] is not True or not isinstance(nonce,str) or not _SUPPORT_NONCE.fullmatch(nonce)
                    or not isinstance(token,str)):
                raise invalid_request()
            match=_SUPPORT_TOKEN.fullmatch(token)
            if not match:
                raise invalid_request()
            uid,issued = actor["id"],int(match[1])
            now=int(time.time())
            if (issued>now+5 or now-issued>=SUPPORT_PREVIEW_TTL or
                    not hmac.compare_digest(match[2],self._support_tag(uid,kind,ticket_id,body,nonce,issued))):
                raise ApiError(409,"support_preview_expired","Предпросмотр устарел или изменён. Проверьте текст заново.")
            if not billing.ADMIN_ID:
                raise ApiError(503,"support_unavailable","Поддержка временно недоступна.")
            # The server-generated nonce is already bound to this actor, exact
            # action and body. Existing transactions enforce rate + ownership and
            # are idempotent, including on a lost response after saving.
            nonce="web:"+nonce
            if kind == "new":
                stored=await support_tickets.submit_ticket(uid,actor["lang"],body,nonce)
                if not stored:
                    raise ApiError(429,"support_limit","Достигнут лимит обращений за 24 часа.")
                entry_id,created=stored
                ticket_id=entry_id
                if created:
                    await support_tickets._deliver_notification(self.bot,ticket_id)
            else:
                stored=await support_tickets.save_followup(uid,ticket_id,body,nonce)
                if not stored:
                    ticket=await support_tickets.ticket_for(uid,ticket_id)
                    if ticket is None:
                        raise ApiError(404,"support_ticket_not_found","Обращение не найдено.")
                    if ticket.status!="open":
                        raise ApiError(409,"support_closed","Обращение уже закрыто.")
                    raise ApiError(429,"support_limit","Достигнут лимит дополнений за 24 часа.")
                entry_id,created=stored
                if created:
                    await support_tickets._deliver_followup(self.bot,entry_id)
            # This confirms storage, not that the owner has read the notification.
            return web.json_response({"saved": True,"ticket_id": ticket_id,"entry_id": entry_id,"duplicate": not created})

    @staticmethod
    def _review_input(data):
        rating, body = data["rating"], data["body"]
        if type(rating) is not int or not 1 <= rating <= 5 or not isinstance(body,str):
            raise invalid_request()
        if len(body)>reviews.MAX_TEXT:
            raise ApiError(400,"review_text_invalid","Текст отзыва должен быть не длиннее 300 символов.")
        try:
            body=reviews.normalize_text(body) if body.strip() else ""
        except ValueError:
            raise ApiError(400,"review_text_invalid","Уберите контакты, ссылки и личные данные из отзыва.") from None
        return rating,body

    def _review_tag(self, uid, rating, body, revision, nonce, issued):
        fields=json.dumps([uid,rating,body,revision,nonce,issued],ensure_ascii=False,
                          separators=(",",":")).encode("utf-8")
        return hmac.new(self.token.encode("utf-8"),b"AntiScam-purchase-review-preview-v1\0"+fields,
                        hashlib.sha256).hexdigest()

    def _confirmed_action_tag(self, scope, uid, object_key, nonce, issued):
        fields=json.dumps([scope,uid,object_key,nonce,issued],ensure_ascii=False,
                          separators=(",",":")).encode("utf-8")
        return hmac.new(self.token.encode("utf-8"),b"AntiScam-user-action-preview-v1\0"+fields,
                        hashlib.sha256).hexdigest()

    def _confirmed_action_preview(self, scope, uid, object_key):
        nonce,issued=secrets.token_urlsafe(24),int(time.time())
        return {"nonce":nonce,"token":f"{issued}.{self._confirmed_action_tag(scope,uid,object_key,nonce,issued)}",
                "expires_in":600}

    def _require_confirmed_action(self, data, scope, uid, object_key):
        nonce,token=data["nonce"],data["token"]
        if (data["confirm"] is not True or not isinstance(nonce,str) or not _SUPPORT_NONCE.fullmatch(nonce)
                or not isinstance(token,str)):
            raise invalid_request()
        match=_SUPPORT_TOKEN.fullmatch(token)
        if not match:
            raise invalid_request()
        issued=int(match[1]);now=int(time.time())
        if (issued>now+5 or now-issued>=600 or not hmac.compare_digest(
                match[2],self._confirmed_action_tag(scope,uid,object_key,nonce,issued))):
            raise ApiError(409,"action_preview_expired","Подтверждение устарело. Откройте действие заново.")

    async def support_close_preview(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            data=await json_body(request,{"ticket_id"})
            uid,ticket_id=actor["id"],self._support_ticket_id(data["ticket_id"])
            ticket=await support_tickets.ticket_for(uid,ticket_id)
            if ticket is None:
                raise ApiError(404,"support_ticket_not_found","Обращение не найдено.")
            if ticket.status!="open":
                raise ApiError(409,"support_closed","Обращение уже закрыто.")
            return web.json_response({"preview":{"ticket_id":ticket_id,**self._confirmed_action_preview("support-close",uid,ticket_id)}})

    async def support_close_confirm(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            data=await json_body(request,{"ticket_id","nonce","token","confirm"})
            uid,ticket_id=actor["id"],self._support_ticket_id(data["ticket_id"])
            self._require_confirmed_action(data,"support-close",uid,ticket_id)
            ticket=await support_tickets.ticket_for(uid,ticket_id)
            if ticket is None:
                raise ApiError(404,"support_ticket_not_found","Обращение не найдено.")
            if ticket.status!="open":
                return web.json_response({"closed":True,"already_closed":True})
            changed=await support_tickets.close_own_ticket(uid,ticket_id)
            if not changed:
                ticket=await support_tickets.ticket_for(uid,ticket_id)
                if ticket is not None and ticket.status=="closed":
                    return web.json_response({"closed":True,"already_closed":True})
                raise ApiError(409,"support_changed","Обращение изменилось. Обновите список.")
            return web.json_response({"closed":True,"already_closed":False})

    async def reviews_list(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            data=await json_body(request,{"page","verified_only"})
            page=self._support_page(data["page"])
            verified_only=data["verified_only"]
            if type(verified_only) is not bool:
                raise invalid_request()
            counts,total,rows,page=await reviews._public_data(page,clamp=True,verified_only=verified_only)
            own=await reviews.own_review(actor["id"])
            paid=await reviews.has_paid(actor["id"])
            return web.json_response({"counts":{str(rating):counts.get(rating,0) for rating in range(1,6)},
                                      "total":total,"page":page,"more":page<reviews._last_page(total,reviews.PAGE_SIZE),
                                      "items":[{"rating":r.rating,"text":r.text,"verified":r.paid} for r in rows],
                                      "own":None if own is None else {"rating":own[0],"body":own[1],"text_state":own[2],"verified":paid,
                                                                      "text_displayed":reviews.text_is_public(own[1],own[2])},
                                      "can_review":own is not None or paid})

    async def reviews_preview(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            data=await json_body(request,{"rating","body"})
            rating,body=self._review_input(data)
            uid=actor["id"]
            own=await reviews.own_review(uid)
            if own is None and not await reviews.has_paid(uid):
                raise ApiError(403,"review_not_eligible","Отзыв можно оставить после подтверждённой оплаты Premium.")
            revision=own[3] if own else ""
            if not isinstance(revision,str) or not _REVIEW_REVISION.fullmatch(revision):
                raise ApiError(409,"review_changed","Отзыв недоступен. Обновите список.")
            nonce,issued=secrets.token_urlsafe(24),int(time.time())
            tag=self._review_tag(uid,rating,body,revision,nonce,issued)
            return web.json_response({"preview":{"rating":rating,"body":body,"revision":revision,"nonce":nonce,
                                                 "token":f"{issued}.{tag}","expires_in":REVIEW_PREVIEW_TTL}})

    async def reviews_confirm(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            data=await json_body(request,{"rating","body","revision","nonce","token","confirm"})
            rating,body=self._review_input(data)
            revision,nonce,token=data["revision"],data["nonce"],data["token"]
            if (data["confirm"] is not True or not isinstance(revision,str) or not _REVIEW_REVISION.fullmatch(revision)
                    or not isinstance(nonce,str) or not _SUPPORT_NONCE.fullmatch(nonce) or not isinstance(token,str)):
                raise invalid_request()
            match=_SUPPORT_TOKEN.fullmatch(token)
            if not match:
                raise invalid_request()
            uid,issued=actor["id"],int(match[1]);now=int(time.time())
            if (issued>now+5 or now-issued>=REVIEW_PREVIEW_TTL or not hmac.compare_digest(
                    match[2],self._review_tag(uid,rating,body,revision,nonce,issued))):
                raise ApiError(409,"review_preview_expired","Предпросмотр устарел или изменён. Проверьте отзыв заново.")
            # Idempotent desired state: a repeated request after a lost response
            # must not overwrite moderation or generate another revision.
            own=await reviews.own_review(uid)
            if own and own[0]==rating and own[1]==body:
                return web.json_response({"saved":True,"already_current":True})
            saved=await reviews._save_confirmed(uid,rating,body,time.time(),expected_revision=revision)
            if not saved:
                own=await reviews.own_review(uid)
                if own and own[0]==rating and own[1]==body:
                    return web.json_response({"saved":True,"already_current":True})
                if own is None and not await reviews.has_paid(uid):
                    raise ApiError(403,"review_not_eligible","Отзыв можно оставить после подтверждённой оплаты Premium.")
                raise ApiError(409,"review_changed","Отзыв уже изменился. Обновите список и проверьте текст заново.")
            return web.json_response({"saved":True,"already_current":False})

    async def reviews_delete_preview(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            await json_body(request,set())
            uid=actor["id"];own=await reviews.own_review(uid)
            if own is None:
                raise ApiError(404,"review_not_found","Отзыв не найден.")
            revision=own[3]
            if not isinstance(revision,str) or not _REVIEW_REVISION.fullmatch(revision):
                raise ApiError(409,"review_changed","Отзыв недоступен. Обновите список.")
            return web.json_response({"preview":{"rating":own[0],"revision":revision,
                                                 **self._confirmed_action_preview("review-delete",uid,revision)}})

    async def reviews_delete_confirm(self, request):
        actor=self.actor(request)
        with self.admit(actor,"control"):
            await self.ready(actor)
            data=await json_body(request,{"revision","nonce","token","confirm"})
            uid,revision=actor["id"],data["revision"]
            if not isinstance(revision,str) or not _REVIEW_REVISION.fullmatch(revision):
                raise invalid_request()
            self._require_confirmed_action(data,"review-delete",uid,revision)
            own=await reviews.own_review(uid)
            if own is None:
                return web.json_response({"deleted":True,"already_absent":True})
            if own[3]!=revision:
                raise ApiError(409,"review_changed","Отзыв уже изменился. Обновите список.")
            deleted=await reviews._delete_own(uid,revision)
            if not deleted:
                if await reviews.own_review(uid) is None:
                    return web.json_response({"deleted":True,"already_absent":True})
                raise ApiError(409,"review_changed","Отзыв уже изменился. Обновите список.")
            return web.json_response({"deleted":True,"already_absent":False})

    async def history_activity(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"days"})
            days = data["days"]
            if type(days) is not int or days not in (7, 30):
                raise invalid_request()
            # Only bounded, retained rows of the verified actor. No target data is read.
            result = await storage.history_activity(actor["id"], days)
            return web.json_response({"activity": result})

    async def history_report(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"format"})
            mode = data["format"]
            if mode not in ("report", "summary"):
                raise invalid_request()
            uid, lang = actor["id"], actor["lang"]
            if mode == "summary":
                # Query only aggregates, never target names or dates.
                counts = await storage.history_verdict_counts(uid)
                report = history_export.make_summary(counts, lang)
                filename = "antiscam-summary.txt"
            else:
                _, rows = await storage.history(uid, limit=storage.HISTORY_LIMIT)
                report = history_export.make_report(rows, lang)
                filename = "antiscam-history.txt"
            return web.json_response({"text": report.decode("utf-8"), "filename": filename})

    async def history_activity_report(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"days"})
            days = data["days"]
            if type(days) is not int or days not in (7, 30):
                raise invalid_request()
            activity = await storage.history_activity(actor["id"], days)
            report = history_export.make_activity_export(activity, actor["lang"])
            return web.json_response({"text": report.decode("utf-8"),
                                      "filename": f"antiscam-activity-{days}d.txt"})

    async def clear_history(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"confirm"})
            if data["confirm"] is not True:
                raise invalid_request()
            await storage.clear_history(actor["id"])
            return web.json_response({"history": []})

    async def invoice(self, request):
        actor = self.actor(request)
        with self.admit(actor, "control"):
            await self.ready(actor)
            data = await json_body(request, {"months"})
            months = data["months"]
            if type(months) is not int or not billing.plan_available(months):
                raise invalid_request()
            uid, stars = actor["id"], billing.plan_price(months)
            try:
                storage.premium_expiry(max(time.time(), await storage.premium_until(uid)), months, "months")
            except ValueError:
                raise invalid_request() from None
            payload = await payment_store.create_invoice(uid, months, stars)
            copy = PREMIUM_TEXTS[actor["lang"]]
            term = copy["terms"][months]
            url = await self.bot.create_invoice_link(title="AntiScam Premium", description=copy["description"].format(term=term),
                payload=payload, currency="XTR", provider_token="", prices=[LabeledPrice(label=f"Premium · {term}", amount=stars)])
            parsed = urlsplit(url)
            if parsed.scheme != "https" or parsed.hostname != "t.me" or parsed.username or parsed.password:
                raise ApiError(503, "service_unavailable", "Telegram не подтвердил счёт.")
            return web.json_response({"url": url})


def invalid_request():
    return ApiError(400, "invalid_request", "Проверьте параметры запроса.")


async def read_body(request, limit, *, timeout=15):
    if request.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise invalid_request()
    if request.content_length is not None and request.content_length > limit:
        raise ApiError(413, "too_large", "Материал превышает допустимый размер.")
    result = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async for chunk in request.content.iter_chunked(64 * 1024):
                if len(result) + len(chunk) > limit:
                    raise ApiError(413, "too_large", "Материал превышает допустимый размер.")
                result.extend(chunk)
    except TimeoutError:
        raise ApiError(408, "request_timeout", "Загрузка заняла слишком много времени.") from None
    return bytes(result)


async def read_cancellable_chunk(request, upload):
    """Release a cancelled upload even when the network body is stalled.

    Only the body reader is interrupted; once a disk writer starts, the
    caller still waits for the shielded write before removing the file.
    """
    reader = asyncio.create_task(read_body(request, large_upload.CHUNK_SIZE, timeout=90))
    cancel = asyncio.create_task(upload.cancel_event.wait())
    try:
        done, _ = await asyncio.wait((reader, cancel), return_when=asyncio.FIRST_COMPLETED)
        if cancel in done:
            raise ApiError(409, "upload_cancelled", "Загрузка отменена.")
        return reader.result()
    finally:
        for task in (reader, cancel):
            if not task.done():
                task.cancel()
        await asyncio.gather(reader, cancel, return_exceptions=True)


async def json_body(request, keys, *, exact=True):
    if request.content_type != "application/json":
        raise invalid_request()
    raw = await read_body(request, JSON_LIMIT)
    try:
        data = _json(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise invalid_request() from None
    if not isinstance(data, dict) or (data.keys() != keys if exact else not data.keys() <= keys):
        raise invalid_request()
    return data


async def index(request):
    response = await public_static(request,INDEX,"text/html; charset=utf-8")
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


async def hash_worker(request):
    return await public_static(request,HASH_WORKER,"application/javascript")


async def zip_inventory_worker(request):
    return await public_static(request,ZIP_INVENTORY_WORKER,"application/javascript")


async def locale_script(request):
    return await public_static(request,LOCALE_SCRIPT,"application/javascript")


async def safety_view_script(request):
    return await public_static(request,SAFETY_VIEW_SCRIPT,"application/javascript")


async def favicon(request):
    return await public_static(request,FAVICON,"image/svg+xml")


async def health(_request):
    return web.json_response({"status": "ok"})


def create_app(bot, token, *, bot_username="AntiScaming22_bot", sb_key="", vt_key="", captcha=None, on_referral=None) -> web.Application:
    api = MiniApi(bot, token, bot_username=bot_username, sb_key=sb_key, vt_key=vt_key, captcha=captcha, on_referral=on_referral)
    app = web.Application(client_max_size=FILE_UPLOAD_LIMIT, middlewares=[secure_response])
    async def prewarm_public_assets(_app):
        await warm_assets((INDEX, HASH_WORKER, ZIP_INVENTORY_WORKER, LOCALE_SCRIPT, SAFETY_VIEW_SCRIPT, FAVICON))
    app.on_startup.append(prewarm_public_assets)
    app.router.add_get("/", index)
    app.router.add_get("/healthz", health)
    app.router.add_get("/sha256-worker.js", hash_worker)
    app.router.add_get("/zip-inventory-worker.js", zip_inventory_worker)
    app.router.add_get("/locale.js", locale_script)
    app.router.add_get("/safety-view.js", safety_view_script)
    app.router.add_get("/favicon.svg", favicon)
    app.router.add_post("/api/session", api.session)
    app.router.add_post("/api/legal/documents", api.legal_documents)
    app.router.add_post("/api/legal/decision", api.legal_decision)
    app.router.add_post("/api/captcha/issue", api.issue_captcha)
    app.router.add_post("/api/captcha/verify", api.verify_captcha)
    app.router.add_post("/api/check", api.check)
    app.router.add_post("/api/upload", api.upload)
    app.router.add_post("/api/file/hash", api.check_file_hash)
    app.router.add_post("/api/file/large/start", api.large_start)
    app.router.add_post("/api/file/large/chunk", api.large_chunk)
    app.router.add_post("/api/file/large/status", api.large_status)
    app.router.add_post("/api/file/large/finish", api.large_finish)
    app.router.add_post("/api/file/large/cancel", api.large_cancel)
    async def uploads_lifecycle(_app):
        unregister = admin_overview.register_upload_status(api.uploads.diagnostics)
        task=asyncio.create_task(api.uploads.janitor())
        try: yield
        finally:
            unregister()
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
            if api.uploads.current and not api.uploads.current.busy: api.uploads.remove(api.uploads.current)
    app.cleanup_ctx.append(uploads_lifecycle)
    app.router.add_post("/api/file/context", api.file_context)
    app.router.add_post("/api/settings", api.change_settings)
    app.router.add_post("/api/safety/guide", api.safety_guide)
    app.router.add_post("/api/support/list", api.support_list)
    app.router.add_post("/api/support/thread", api.support_thread)
    app.router.add_post("/api/support/preview", api.support_preview)
    app.router.add_post("/api/support/confirm", api.support_confirm)
    app.router.add_post("/api/support/close/preview", api.support_close_preview)
    app.router.add_post("/api/support/close/confirm", api.support_close_confirm)
    app.router.add_post("/api/reviews/list", api.reviews_list)
    app.router.add_post("/api/reviews/preview", api.reviews_preview)
    app.router.add_post("/api/reviews/confirm", api.reviews_confirm)
    app.router.add_post("/api/reviews/delete/preview", api.reviews_delete_preview)
    app.router.add_post("/api/reviews/delete/confirm", api.reviews_delete_confirm)
    app.router.add_post("/api/history/activity", api.history_activity)
    app.router.add_post("/api/history/activity/report", api.history_activity_report)
    app.router.add_post("/api/history/report", api.history_report)
    app.router.add_post("/api/history/clear", api.clear_history)
    app.router.add_post("/api/invoice", api.invoice)
    return app


async def start_miniapp(bot, token, host="0.0.0.0", port=8080, *, bot_username="AntiScaming22_bot", sb_key="", vt_key="", captcha=None, on_referral=None) -> web.AppRunner:
    runner = web.AppRunner(create_app(bot, token, bot_username=bot_username, sb_key=sb_key, vt_key=vt_key, captcha=captcha, on_referral=on_referral),
                           access_log=None, shutdown_timeout=2, auto_decompress=False, max_field_size=AUTH_LIMIT + 16)
    try:
        await runner.setup()
        await web.TCPSite(runner, host=host, port=port).start()
    except BaseException:
        await runner.cleanup()
        raise
    return runner
