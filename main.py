# ============================================================
#  LINK GUARD — combined bot
# ============================================================

# ==== IMPORTS ====

import asyncio
import base64
import hashlib
import html
import io
import logging
import os
import random
import re
import secrets
import socket
import ssl
import time
from collections import defaultdict, deque
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import aiosqlite
import httpx
import tldextract
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ChatMemberStatus, ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.types import (
    BotCommand, BufferedInputFile, BusinessConnection, CallbackQuery, ChatMemberUpdated, FSInputFile,
    InputMediaPhoto,
    InlineKeyboardButton, InlineKeyboardMarkup,
    InlineQuery, InlineQueryResultArticle,
    InputTextMessageContent, Message,
)
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

from texts import TEXTS

# ==== CONFIG ====

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
SB_KEY = os.getenv("SAFE_BROWSING_KEY", "").strip()
VT_KEY = os.getenv("VIRUSTOTAL_KEY", "").strip()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ============================================================
#  CHECKER
# ============================================================

TIMEOUT = 12.0
USER_AGENT = "Mozilla/5.0 (compatible; LinkGuardBot/1.0)"
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

OFFICIAL_DOMAINS = {
    "t.me", "telegram.org", "telegram.me", "telegram.dog",
    "fragment.com", "tg.dev", "tx.me", "telegra.ph",
    "telesco.pe", "ton.org", "tonkeeper.com", "getgems.io",
    "opensea.io", "blur.io", "magiceden.io", "tonapi.io",
    "telegram-cdn.org", "cdn-telegram.org",
}

BRAND_KEYWORDS = [
    "telegram", "telegrarn", "telegran", "телеграм",
    "fragment", "toncoin", "tonkeeper", "getgems",
    "opensea", "blur", "magiceden", "tonweb", "tonapi",
]

SUSPICIOUS_TLDS = {
    ".tk", ".ml", ".ga", ".cf", ".gq", ".xyz", ".top",
    ".click", ".link", ".work", ".date", ".men", ".stream",
    ".download", ".bid", ".loan", ".win", ".review",
    ".accountant", ".science", ".party", ".racing", ".country",
}

SHORTENERS = {
    "bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "is.gd",
    "cutt.ly", "shorturl.at", "rb.gy", "clck.ru", "vk.cc",
    "did.li", "v.gd", "soo.gd", "s.id", "reurl.cc",
}


SHADY_DOMAIN_CODES = {
    "punycode", "mixed_script", "brand", "fresh_domain", "young_domain", "tld", "ip",
}


@dataclass
class Flag:
    level: str
    code: str
    text: str
    explanation: str = ""
    meta: dict = field(default_factory=dict)


@dataclass
class CheckResult:
    url: str
    final_url: str
    domain: str
    registered: str
    official: bool = False
    domain_age: Optional[int] = None
    ip: Optional[str] = None
    ssl_valid: Optional[bool] = None
    ssl_issuer: Optional[str] = None
    ssl_days_left: Optional[int] = None
    redirect_chain: list = field(default_factory=list)
    page: dict = field(default_factory=dict)
    reputation: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)
    risk_score: int = 0
    risk_level: str = "ok"
    threat_type: Optional[str] = None
    expanded_from: Optional[str] = None
    timestamp: float = 0.0


def extract_urls(text: str) -> list:
    return URL_RE.findall(text or "")


def escape(s: str) -> str:
    return html.escape(str(s), quote=False)


def _norm(d: str) -> str:
    return d.lower().removeprefix("www.")


def _is_official(domain: str) -> bool:
    d = _norm(domain)
    return any(d == o or d.endswith("." + o) for o in OFFICIAL_DOMAINS)


def _parts(domain: str):
    ext = tldextract.extract(domain)
    registered = ".".join(p for p in (ext.domain, ext.suffix) if p)
    return ext.subdomain, ext.domain, ext.suffix, registered


def _has_mixed_script(domain: str) -> bool:
    s = domain.lower()
    return any("a" <= c <= "z" for c in s) and any("а" <= c <= "я" for c in s)


def _looks_like_brand(domain: str) -> bool:
    if _is_official(domain):
        return False
    d = domain.lower()
    return any(k in d for k in BRAND_KEYWORDS)


def _is_ip(host: str) -> bool:
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


def _bar(score: int) -> str:
    n = min(score // 10, 10)
    return "▓" * n + "░" * (10 - n)


async def _expand_shortener(client, url: str) -> str:
    d = _norm(urlparse(url).netloc.split(":")[0])
    if d not in SHORTENERS:
        return url
    try:
        r = await client.get(url, follow_redirects=True, timeout=TIMEOUT)
        return str(r.url)
    except Exception:
        return url


async def _rdap_age(client, registered: str) -> Optional[int]:
    try:
        r = await client.get(
            f"https://rdap.org/domain/{registered}",
            timeout=TIMEOUT, follow_redirects=True,
        )
        if r.status_code != 200:
            return None
        for ev in r.json().get("events", []):
            if ev.get("eventAction") == "registration" and ev.get("eventDate"):
                dt = datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00"))
                return (datetime.now(timezone.utc) - dt).days
    except Exception:
        pass
    return None


async def _resolve_dns(host: str) -> Optional[str]:
    try:
        return await asyncio.to_thread(socket.gethostbyname, host)
    except Exception:
        return None


def _ssl_check_sync(host: str) -> Optional[dict]:
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=5) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as s:
                cert = s.getpeercert()
                if not cert:
                    return {"valid": False}
                issuer = dict(x[0] for x in cert.get("issuer", []))
                na = cert.get("notAfter")
                days = None
                if na:
                    exp = datetime.strptime(na, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
                    days = (exp - datetime.now(timezone.utc)).days
                return {
                    "valid": True,
                    "issuer": issuer.get("organizationName") or issuer.get("commonName"),
                    "days_left": days,
                }
    except ssl.SSLCertVerificationError:
        return {"valid": False}
    except Exception:
        return None


async def _ssl_check(host: str) -> Optional[dict]:
    try:
        return await asyncio.to_thread(_ssl_check_sync, host)
    except Exception:
        return None


async def _inspect_page(client, url: str) -> dict:
    info = {
        "reachable": False, "final_url": url, "final_domain": "",
        "asks_password": False, "asks_code": False,
        "has_qr": False, "mentions_telegram": False, "redirect_chain": [],
    }
    try:
        r = await client.get(url, follow_redirects=True, timeout=TIMEOUT)
        info["reachable"] = True
        info["final_url"] = str(r.url)
        info["final_domain"] = _norm(urlparse(str(r.url)).netloc.split(":")[0])
        info["redirect_chain"] = [str(h.url) for h in r.history]
        h = r.text.lower()
        info["asks_password"] = 'type="password"' in h or "type='password'" in h
        info["asks_code"] = any(k in h for k in [
            'name="code"', 'name="otp"', 'name="pin"',
            "код подтверждения", "enter code", "verify code", "confirmation code",
        ])
        info["has_qr"] = ("qr" in h and ("svg" in h or "canvas" in h)) or "qr-code" in h or "qr_code" in h
        info["mentions_telegram"] = any(k in h for k in ["telegram", "телеграм", "fragment", "toncoin"])
    except Exception:
        pass
    return info


async def _urlhaus_check(client, url: str) -> Optional[dict]:
    try:
        r = await client.post(
            "https://urlhaus-api.abuse.ch/v1/url/",
            data={"url": url}, timeout=TIMEOUT,
        )
        if r.status_code == 200:
            d = r.json()
            if d.get("query_status") == "is_listed":
                return {"listed": True, "threat": d.get("threat")}
            return {"listed": False}
    except Exception:
        pass
    return None


async def _urlscan_search(client, domain: str) -> Optional[dict]:
    try:
        r = await client.get(
            "https://urlscan.io/api/v1/search/",
            params={"q": f"domain:{domain}"}, timeout=TIMEOUT,
        )
        if r.status_code == 200:
            res = r.json().get("results", [])
            mal = sum(1 for x in res if x.get("verdicts", {}).get("overall", {}).get("malicious"))
            return {"total": len(res), "malicious": mal}
    except Exception:
        pass
    return None


async def _safe_browsing_check(client, url: str, key: str) -> Optional[dict]:
    try:
        r = await client.post(
            "https://safebrowsing.googleapis.com/v4/threatMatches:find",
            params={"key": key},
            json={
                "client": {"clientId": "link-guard", "clientVersion": "1.0"},
                "threatInfo": {
                    "threatTypes": ["MALWARE", "SOCIAL_ENGINEERING",
                                    "UNWANTED_SOFTWARE", "POTENTIALLY_HARMFUL_APPLICATION"],
                    "platformTypes": ["ANY_PLATFORM"],
                    "threatEntryTypes": ["URL"],
                    "threatEntries": [{"url": url}],
                },
            },
            timeout=TIMEOUT,
        )
        d = r.json()
        return {"matches": len(d.get("matches", []))}
    except Exception:
        return None


async def _virustotal_check(client, url: str, key: str) -> Optional[dict]:
    try:
        uid = base64.urlsafe_b64encode(url.encode()).decode().strip("=")
        r = await client.get(
            f"https://www.virustotal.com/api/v3/urls/{uid}",
            headers={"x-apikey": key}, timeout=TIMEOUT,
        )
        if r.status_code == 200:
            return r.json()["data"]["attributes"]["last_analysis_stats"]
    except Exception:
        pass
    return None


def _analyze_tme(url: str) -> dict:
    try:
        path = urlparse(url).path.strip("/")
        if path.startswith("+") or path.startswith("joinchat"):
            return {"is_invite": True}
        if "/" in path:
            return {"is_message": True}
        if path:
            return {"is_username": True}
    except Exception:
        pass
    return {}


def _calc_risk(flags: list) -> int:
    score = 0
    for f in flags:
        if f.level == "critical":
            score += 25
        elif f.level == "warning":
            score += 10
        elif f.level == "info":
            score += 2
    return min(score, 100)


def _risk_level(score: int) -> str:
    if score >= 80:
        return "critical"
    if score >= 60:
        return "high"
    if score >= 40:
        return "medium"
    if score >= 20:
        return "low"
    return "ok"


async def analyze_url(url: str, sb_key: str = "", vt_key: str = "") -> CheckResult:
    r = CheckResult(url=url, final_url=url, domain="", registered="", timestamp=time.time())

    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=False) as client:
        expanded = await _expand_shortener(client, url)
        if expanded != url:
            r.expanded_from = url
            r.final_url = expanded

        domain = _norm(urlparse(r.final_url).netloc.split(":")[0])
        r.domain = domain
        sub, dom, suffix, registered = _parts(domain)
        r.registered = registered

        if not registered:
            return r

        if _is_official(domain):
            r.official = True
            r.flags.append(Flag("ok", "official", "Официальный домен"))
            r.risk_level = "ok"
            return r

        if "xn--" in domain:
            r.flags.append(Flag("critical", "punycode", "Punycode в домене"))
        if _has_mixed_script(domain):
            r.flags.append(Flag("critical", "mixed_script", "Смешанные алфавиты"))
        if _looks_like_brand(domain):
            r.flags.append(Flag("critical", "brand", "Имитация бренда"))
        if suffix and ("." + suffix) in SUSPICIOUS_TLDS:
            r.flags.append(Flag("warning", "tld", f"Подозрительный TLD: .{suffix}",
                                meta={"suffix": suffix}))
        if _is_ip(dom):
            r.flags.append(Flag("warning", "ip", "Ссылка на IP-адрес"))
        if sub.count(".") >= 2:
            r.flags.append(Flag("warning", "subdomain", "Глубокий поддомен"))

        age = await _rdap_age(client, registered)
        if age is not None:
            r.domain_age = age
            if age <= 7:
                r.flags.append(Flag("critical", "fresh_domain",
                                    f"Домен создан {age} дн. назад",
                                    meta={"age": age}))
            elif age <= 30:
                r.flags.append(Flag("warning", "young_domain", f"Молодой домен ({age} дн.)",
                                    meta={"age": age}))

        r.ip = await _resolve_dns(domain)
        ssl_info = await _ssl_check(domain)
        if ssl_info:
            r.ssl_valid = ssl_info.get("valid")
            r.ssl_issuer = ssl_info.get("issuer")
            r.ssl_days_left = ssl_info.get("days_left")
            if ssl_info.get("valid") is False:
                r.flags.append(Flag("warning", "ssl", "Проблемы с SSL-сертификатом"))

        page = await _inspect_page(client, r.final_url)
        r.page = page
        r.final_url = page.get("final_url", r.final_url)
        r.redirect_chain = page.get("redirect_chain", [])

        fd = page.get("final_domain", "")
        if fd and fd != domain and not _is_official(fd):
            r.flags.append(Flag("warning", "redirect_cross",
                                f"Редирект на другой домен: {fd}", meta={"domain": fd}))
            if _looks_like_brand(fd) and not any(f.code == "brand" for f in r.flags):
                r.flags.append(Flag("critical", "brand", "Имитация бренда"))
            fd_suffix = _parts(fd)[2]
            if "." + fd_suffix in SUSPICIOUS_TLDS and not any(f.code == "tld" for f in r.flags):
                r.flags.append(Flag("warning", "tld", f"Подозрительный TLD: .{fd_suffix}",
                                    meta={"suffix": fd_suffix}))

        # Формы входа, QR и упоминания Telegram есть на множестве обычных сайтов:
        # тревожны они только вместе с сомнительным доменом
        shady = any(f.code in SHADY_DOMAIN_CODES for f in r.flags)
        for key, code, level, text in (
            ("asks_password", "form_password", "critical", "Форма ввода пароля"),
            ("asks_code", "form_code", "critical", "Запрос кода"),
            ("has_qr", "qr", "critical", "QR-код на странице"),
            ("mentions_telegram", "mentions_telegram", "warning", "Упоминает Telegram/Fragment"),
        ):
            if page.get(key) and not _is_official(fd or domain):
                r.flags.append(Flag(level if shady else "info", code, text))

        if domain == "t.me":
            tme = _analyze_tme(r.final_url)
            if tme.get("is_invite"):
                r.flags.append(Flag("info", "tme_invite", "Инвайт-ссылка Telegram"))
            elif tme.get("is_username"):
                r.flags.append(Flag("info", "tme_user", "Ссылка на пользователя/канал"))

        uh = await _urlhaus_check(client, r.final_url)
        if uh:
            r.reputation["urlhaus"] = uh
            if uh.get("listed"):
                r.flags.append(Flag("critical", "urlhaus", "URLhaus: в базе фишинга"))

        us = await _urlscan_search(client, domain)
        if us:
            r.reputation["urlscan"] = us
            if us.get("malicious", 0) > 0:
                r.flags.append(Flag("critical", "urlscan",
                                    f"urlscan.io: {us['malicious']} вредоносных сканов",
                                    meta={"n": us["malicious"]}))

        if sb_key:
            sb = await _safe_browsing_check(client, r.final_url, sb_key)
            if sb is not None:
                r.reputation["safe_browsing"] = sb
                if sb.get("matches", 0) > 0:
                    r.flags.append(Flag("critical", "gsb", "Google Safe Browsing: угроза"))

        if vt_key:
            vt = await _virustotal_check(client, r.final_url, vt_key)
            if vt is not None:
                r.reputation["virustotal"] = vt
                mal = vt.get("malicious", 0) + vt.get("phishing", 0)
                if mal > 0:
                    r.flags.append(Flag("critical", "vt", f"VirusTotal: {mal} детектов",
                                        meta={"n": mal}))

        crit_codes = {f.code for f in r.flags if f.level == "critical"}
        if crit_codes & {"form_code", "form_password", "qr", "mentions_telegram"}:
            r.threat_type = "кража Telegram-аккаунта"
        elif crit_codes & {"urlhaus", "urlscan", "gsb", "vt"}:
            r.threat_type = "фишинг / вредоносная ссылка"
        elif crit_codes:
            r.threat_type = "подозрительная ссылка"

        r.risk_score = _calc_risk(r.flags)
        r.risk_level = _risk_level(r.risk_score)

    return r


# ============================================================
#  FILES
# ============================================================

FILE_TIMEOUT = 15.0
MAX_DOWNLOAD = 20 * 1024 * 1024

DANGEROUS_EXTS = {
    ".exe", ".scr", ".bat", ".cmd", ".com", ".pif", ".cpl", ".msi", ".msp",
    ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".hta", ".jar", ".apk", ".lnk", ".reg", ".inf", ".docm", ".xlsm", ".pptm",
    ".dotm", ".xlsb", ".iqy", ".slk", ".url", ".application", ".scf", ".sh",
    ".run", ".desktop", ".appimage", ".dll", ".sys", ".drv", ".ocx", ".cab",
    ".iso", ".img", ".vhd", ".vhdx", ".chm", ".hlp", ".ws", ".mrc", ".msc",
}

ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"}

MEDIA_EXTS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg",
    ".mp4", ".mov", ".avi", ".mkv", ".webm",
    ".mp3", ".wav", ".ogg", ".flac", ".m4a",
}

DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
            ".txt", ".rtf", ".odt"}


@dataclass
class FileResult:
    name: str
    size: int = 0
    ext: str = ""
    sha256: str = ""
    mime: str = ""
    flags: list = field(default_factory=list)
    risk_score: int = 0
    risk_level: str = "ok"
    threat_type: Optional[str] = None
    vt_stats: Optional[dict] = None
    downloaded: bool = False


async def _vt_hash(client, sha256: str, key: str) -> Optional[dict]:
    try:
        r = await client.get(
            f"https://www.virustotal.com/api/v3/files/{sha256}",
            headers={"x-apikey": key}, timeout=FILE_TIMEOUT,
        )
        if r.status_code == 200:
            return r.json()["data"]["attributes"]["last_analysis_stats"]
    except Exception:
        pass
    return None


async def check_file(bot, message, vt_key: str = "") -> FileResult:
    doc = (message.document or message.video or message.audio
           or message.voice or message.animation)
    if not doc:
        return FileResult(name="", flags=[("warning", "doc", {})])

    name = getattr(doc, "file_name", None) or "unknown"
    size = getattr(doc, "file_size", 0) or 0
    mime = getattr(doc, "mime_type", "") or ""
    ext = Path(name).suffix.lower()

    result = FileResult(name=name, size=size, ext=ext, mime=mime)

    if ext in DANGEROUS_EXTS:
        result.flags.append(("critical", "bad_ext", {"ext": ext}))
    if ext in ARCHIVE_EXTS:
        result.flags.append(("warning", "archive", {}))
    if ext in MEDIA_EXTS:
        result.flags.append(("info", "media", {}))
    if ext in DOC_EXTS:
        result.flags.append(("info", "doc", {}))

    if size <= MAX_DOWNLOAD:
        try:
            buf = io.BytesIO()
            await bot.download(doc.file_id, destination=buf)
            data = buf.getvalue()
            result.sha256 = hashlib.sha256(data).hexdigest()
            result.downloaded = True
        except Exception as e:
            result.flags.append(("warning", "download_fail", {"err": str(e)}))
    else:
        result.flags.append(("warning", "too_big", {}))

    if result.sha256 and vt_key:
        async with httpx.AsyncClient() as client:
            vt = await _vt_hash(client, result.sha256, vt_key)
            if vt:
                result.vt_stats = vt
                mal = vt.get("malicious", 0) + vt.get("suspicious", 0)
                if mal > 0:
                    result.flags.append(("critical", "vt_file", {"n": mal}))
                else:
                    result.flags.append(("ok", "vt_clean", {}))

    levels = [Flag(level, code, "") for level, code, _ in result.flags]
    result.risk_score = _calc_risk(levels)
    result.risk_level = _risk_level(result.risk_score)
    return result


# ============================================================
#  BOT
# ============================================================

ASSETS = Path(__file__).parent / "assets"
# С Railway Volume настройки пользователей переживают редеплой
DB_PATH = Path(os.getenv("RAILWAY_VOLUME_MOUNT_PATH") or ".") / "linkguard.db"
CAPTCHA_ALPHABET = "ACDEFHJKMNPRTUVWXY34679"
CAPTCHA_TRIES = 3
CAPTCHA_BLOCK = 60  # секунд

dp = Dispatcher()
captchas: dict = {}   # user_id -> {"code": str, "fails": int, "blocked_until": float}
file_ids: dict = {}   # имя картинки -> file_id в Telegram
connections: dict = {}  # business_connection_id -> BusinessConnection
bot_username = ""


# ---------- настройки пользователей ----------

async def db_init() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("CREATE TABLE IF NOT EXISTS users "
                         "(id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0, lang TEXT)")
        with suppress(aiosqlite.OperationalError):  # колонка уже есть
            await db.execute("ALTER TABLE users ADD COLUMN alert_mode TEXT")
        await db.commit()


async def get_user(user_id: int) -> tuple:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT verified, lang FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    return (bool(row[0]), row[1]) if row else (False, None)


async def get_alert_mode(user_id: int) -> str:
    """'chat' — предупреждать в самом чате, 'me' — только владельца."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT alert_mode FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    return (row and row[0]) or "chat"


async def save_user(user_id: int, column: str, value) -> None:
    assert column in ("verified", "lang", "alert_mode")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"INSERT INTO users (id, {column}) VALUES (?, ?) "
                         f"ON CONFLICT(id) DO UPDATE SET {column} = excluded.{column}",
                         (user_id, value))
        await db.commit()


# ---------- клавиатуры и экраны ----------

def keyboard(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, url=data) if data.startswith("https://")
         else InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
        for row in rows
    ])


def menu_kb(lang: str) -> InlineKeyboardMarkup:
    t = TEXTS[lang]
    return keyboard([(t["btn_connect"], "screen:connect")],
                    [(t["btn_link"], "screen:link"), (t["btn_file"], "screen:file")],
                    [(t["btn_help"], "screen:help"), (t["btn_lang"], "screen:lang")])


def screen(name: str, lang: str, mode: str = "chat") -> tuple:
    """(картинка, подпись, кнопки) для экрана."""
    t = TEXTS[lang]
    if name == "menu":
        return "menu", t["menu"], menu_kb(lang)
    if name == "connect":
        return "connect", t["connect"].format(bot=bot_username), keyboard(
            [(t["btn_group"], f"https://t.me/{bot_username}?startgroup=true")],
            [(t[f"btn_mode_{mode}"], "mode")],
            [(t["btn_back"], "screen:menu")])
    if name == "lang":
        return "lang", t["choose_lang"], keyboard(
            [("🇷🇺 Русский", "lang:ru"), ("🇬🇧 English", "lang:en")])
    return name, t[name], keyboard([(t["btn_back"], "screen:menu")])


async def send_picture(send, name: str, caption: str, markup=None) -> None:
    """send — message.answer_photo, message.reply_photo или bot.send_photo с chat_id."""
    photo = file_ids.get(name) or FSInputFile(ASSETS / f"{name}.jpg")
    sent = await send(photo=photo, caption=caption, reply_markup=markup)
    if sent.photo:
        file_ids[name] = sent.photo[-1].file_id


async def send_screen(message: Message, name: str, lang: str) -> None:
    await send_picture(message.answer_photo, *screen(name, lang))


async def edit_screen(message: Message, name: str, lang: str, mode: str = "chat") -> None:
    picture, caption, markup = screen(name, lang, mode)
    photo = file_ids.get(picture) or FSInputFile(ASSETS / f"{picture}.jpg")
    try:
        edited = await message.edit_media(
            InputMediaPhoto(media=photo, caption=caption, parse_mode=ParseMode.HTML),
            reply_markup=markup)
    except (TelegramBadRequest, AttributeError):  # старое сообщение или тот же экран
        await send_picture(message.answer_photo, picture, caption, markup)
        return
    if getattr(edited, "photo", None):
        file_ids[picture] = edited.photo[-1].file_id


# ---------- капча ----------

def captcha_image(code: str) -> bytes:
    rnd = random.SystemRandom()
    img = Image.new("RGB", (640, 320), (17, 24, 42))
    draw = ImageDraw.Draw(img)

    def color():
        return tuple(rnd.randint(90, 255) for _ in range(3))

    for _ in range(900):
        x, y = rnd.randrange(640), rnd.randrange(320)
        draw.ellipse((x, y, x + 3, y + 3), fill=color())
    font = ImageFont.load_default(size=110)
    for i, char in enumerate(code):
        glyph = Image.new("RGBA", (150, 150))
        ImageDraw.Draw(glyph).text((75, 75), char, font=font, fill=color(), anchor="mm")
        glyph = glyph.rotate(rnd.randint(-28, 28), resample=Image.BICUBIC)
        img.paste(glyph, (20 + i * 112 + rnd.randint(-8, 8), rnd.randint(55, 115)), glyph)
    for _ in range(7):
        draw.line([(rnd.randrange(640), rnd.randrange(320)) for _ in range(2)],
                  fill=color(), width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def send_captcha(message: Message, user_id: int, note: str = "") -> None:
    state = captchas.setdefault(user_id, {"code": "", "fails": 0, "blocked_until": 0})
    if time.time() < state["blocked_until"]:
        await message.answer(TEXTS["ru"]["blocked"] + "\n" + TEXTS["en"]["blocked"])
        return
    codes = set()
    while len(codes) < 6:
        codes.add("".join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(5)))
    options = list(codes)
    random.SystemRandom().shuffle(options)
    state["code"] = secrets.choice(options)
    caption = f"{TEXTS['ru']['captcha']}\n{TEXTS['en']['captcha']}"
    await message.answer_photo(
        BufferedInputFile(captcha_image(state["code"]), "captcha.png"),
        caption=f"{note}\n\n{caption}" if note else caption,
        reply_markup=keyboard(*[[(c, f"captcha:{c}") for c in options[i:i + 3]]
                                for i in (0, 3)]))


@dp.callback_query(F.data.startswith("captcha:"))
async def on_captcha(call: CallbackQuery) -> None:
    await call.answer()
    user_id = call.from_user.id
    verified, lang = await get_user(user_id)
    if verified:
        return
    state = captchas.get(user_id)
    answer = call.data.split(":", 1)[1]
    with suppress(TelegramBadRequest):
        await call.message.delete()
    if state and state["code"] and answer == state["code"]:
        captchas.pop(user_id)
        await save_user(user_id, "verified", 1)
        await send_screen(call.message, "lang" if not lang else "menu", lang or "ru")
        return
    note = ""
    if state:
        state["code"] = ""
        state["fails"] += 1
        if state["fails"] >= CAPTCHA_TRIES:
            state.update(fails=0, blocked_until=time.time() + CAPTCHA_BLOCK)
        note = f"{TEXTS['ru']['wrong']} / {TEXTS['en']['wrong']}"
    await send_captcha(call.message, user_id, note)


@dp.message.outer_middleware()
@dp.callback_query.outer_middleware()
async def require_captcha(handler, event, data):
    """В личке до прохождения капчи доступна только сама капча."""
    message = event.message if isinstance(event, CallbackQuery) else event
    user = event.from_user
    private = message.chat.type == ChatType.PRIVATE
    verified, lang = await get_user(user.id) if user else (False, None)
    data["lang"] = lang or "ru"
    is_answer = isinstance(event, CallbackQuery) and (event.data or "").startswith("captcha:")
    if private and not verified and not is_answer:
        if isinstance(event, CallbackQuery):
            await event.answer()
        await send_captcha(message, user.id)
        return None
    return await handler(event, data)


# ---------- проверки ----------

def _verdict(levels: set) -> str:
    """Имя картинки и ключ текста вердикта."""
    if "critical" in levels:
        return "danger"
    if "warning" in levels:
        return "warning"
    return "safe"


def url_is_suspicious(r: CheckResult) -> bool:
    """Стоит ли вмешиваться в чужой разговор. Один редирект — ещё не повод."""
    return any(f.level == "critical" or (f.level == "warning" and f.code != "redirect_cross")
               for f in r.flags)


def file_is_suspicious(r: FileResult) -> bool:
    return any(level == "critical" or code == "archive" for level, code, _ in r.flags)


def build_caption(head: list, reasons: list, tail: list) -> str:
    """Подпись к фото в Telegram не длиннее 1024 символов: лишние причины отбрасываются."""
    lines = list(head)
    size = len("\n".join(head + tail))
    for reason in reasons:
        size += len(reason) + 1
        if size > 1000:
            break
        lines.append(reason)
    return "\n".join(lines + tail)


def reason_line(t: dict, title: str, code: str) -> str:
    why = t["why"].get(code)
    return f"• <b>{escape(title)}</b>" + (f"\n<i>{escape(why)}</i>" if why else "")


def format_url_result(r: CheckResult, lang: str) -> str:
    t = TEXTS[lang]
    head = [f"<b>{t[_verdict({f.level for f in r.flags})]}</b>",
            f"<code>{escape(r.domain[:100] or r.url[:100])}</code>"]
    if r.threat_type:
        head.append(f"{t['threat']}: {t['threats'].get(r.threat_type, r.threat_type)}")
    order = {"critical": 0, "warning": 1}
    reasons = [reason_line(t, t["url_flags"].get(f.code, f.text).format(**f.meta), f.code)
               for f in sorted(r.flags, key=lambda f: order.get(f.level, 2))]
    tail = []
    if r.final_url != r.url:
        tail.append(f"{t['leads_to']}: {escape(r.final_url[:200])}")
    return build_caption(head, reasons, tail)


def format_file_result(r: FileResult, lang: str) -> str:
    t = TEXTS[lang]
    head = [f"<b>{t[_verdict({level for level, _, _ in r.flags})]}</b>",
            f"<code>{escape(r.name[:100])}</code>"]
    reasons = [reason_line(t, t["file_flags"][code], code) for _, code, _ in r.flags
               if code in t["file_flags"]]
    return build_caption(head, reasons, [])


def message_urls(message: Message) -> list:
    """Ссылки из текста, включая спрятанные под словами и написанные без http://."""
    text = message.text or message.caption or ""
    found = []
    for entity in message.entities or message.caption_entities or []:
        if entity.type == "text_link":
            found.append(entity.url)
        elif entity.type == "url":
            url = entity.extract_from(text)
            found.append(url if "://" in url else f"https://{url}")
    found += [u.rstrip(".,!?;:)") for u in extract_urls(text)]
    return list(dict.fromkeys(u for u in found if u.lower().startswith(("http://", "https://"))))


async def send_result(message: Message, verdict: str, text: str, lang: str) -> None:
    markup = None
    if message.chat.type == ChatType.PRIVATE:
        markup = keyboard([(TEXTS[lang]["btn_menu"], "menu_new")])
    await send_picture(message.answer_photo, verdict, text, markup)


# ---------- личные чаты, подключённые через Chat Automation ----------

async def get_connection(bot: Bot, connection_id: str):
    if connection_id not in connections:  # после перезапуска спрашиваем у Telegram
        connections[connection_id] = await bot.get_business_connection(connection_id)
    return connections[connection_id]


@dp.business_connection()
async def on_connection(connection: BusinessConnection, bot: Bot) -> None:
    connections[connection.id] = connection
    _, lang = await get_user(connection.user.id)
    key = "connected" if connection.is_enabled else "disconnected"
    with suppress(TelegramAPIError):
        await bot.send_message(connection.user_chat_id, TEXTS[lang or "ru"][key])


async def alert(bot: Bot, message: Message, connection, verdict: str, text: str, lang: str) -> None:
    rights = connection.rights
    can_reply = rights.can_reply if rights else connection.can_reply
    if can_reply and await get_alert_mode(connection.user.id) == "chat":
        try:
            await send_picture(message.reply_photo, verdict, text)
            return
        except TelegramAPIError:
            logger.warning("Cannot reply in a connected chat, alerting the owner")
    sender = escape(message.chat.full_name[:60])
    header = TEXTS[lang]["from_chat"].format(name=sender)
    # подпись не должна превысить лимит вместе с заголовком
    while len(header) + len(text) > 1020 and "\n" in text:
        text = text.rsplit("\n", 1)[0]
    await send_picture(partial(bot.send_photo, connection.user_chat_id),
                       verdict, f"{header}\n{text}")


@dp.business_message()
async def on_business_message(message: Message, bot: Bot) -> None:
    connection = await get_connection(bot, message.business_connection_id)
    owner = connection.user.id
    # проверяем только то, что присылают владельцу
    if (not connection.is_enabled or message.chat.id == bot.id
            or message.sender_business_bot
            or (message.from_user and message.from_user.id == owner)):
        return
    _, lang = await get_user(owner)
    lang = lang or "ru"
    if message.document or message.video or message.audio or message.voice or message.animation:
        result = await check_file(bot, message, VT_KEY)
        if file_is_suspicious(result):
            verdict = _verdict({level for level, _, _ in result.flags})
            await alert(bot, message, connection, verdict, format_file_result(result, lang), lang)
    for url in message_urls(message)[:5]:
        try:
            result = await analyze_url(url, SB_KEY, VT_KEY)
        except Exception:
            logger.exception("URL check failed")
            continue
        if url_is_suspicious(result):
            verdict = _verdict({f.level for f in result.flags})
            await alert(bot, message, connection, verdict, format_url_result(result, lang), lang)


@dp.message(CommandStart())
async def cmd_start(message: Message, lang: str) -> None:
    if message.chat.type == ChatType.PRIVATE:
        await send_screen(message, "menu", lang)


@dp.callback_query(F.data.startswith("screen:"))
async def on_screen(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    mode = await get_alert_mode(call.from_user.id)
    await edit_screen(call.message, call.data.split(":", 1)[1], lang, mode)


@dp.callback_query(F.data == "mode")
async def on_mode(call: CallbackQuery, lang: str) -> None:
    mode = "me" if await get_alert_mode(call.from_user.id) == "chat" else "chat"
    await save_user(call.from_user.id, "alert_mode", mode)
    await call.answer()
    await edit_screen(call.message, "connect", lang, mode)


@dp.callback_query(F.data == "menu_new")
async def on_menu_new(call: CallbackQuery, lang: str) -> None:
    # новое сообщение, чтобы результат проверки остался в чате
    await call.answer()
    await send_screen(call.message, "menu", lang)


@dp.callback_query(F.data.startswith("lang:"))
async def on_lang(call: CallbackQuery) -> None:
    lang = "en" if call.data == "lang:en" else "ru"
    await save_user(call.from_user.id, "lang", lang)
    await call.answer(TEXTS[lang]["lang_saved"])
    await edit_screen(call.message, "menu", lang)


@dp.message(F.document | F.video | F.audio | F.voice | F.animation)
async def on_file(message: Message, bot: Bot, lang: str) -> None:
    private = message.chat.type == ChatType.PRIVATE
    if private:
        await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    result = await check_file(bot, message, VT_KEY)
    verdict = _verdict({level for level, _, _ in result.flags})
    if private or file_is_suspicious(result):
        await send_result(message, verdict, format_file_result(result, lang), lang)


@dp.message()
async def on_message(message: Message, bot: Bot, lang: str) -> None:
    private = message.chat.type == ChatType.PRIVATE
    urls = message_urls(message)
    if not urls:
        if private:
            await send_screen(message, "menu", lang)
        return
    for url in urls[:5]:
        try:
            if private:
                await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
            result = await analyze_url(url, SB_KEY, VT_KEY)
        except Exception:
            logger.exception("URL check failed")
            if private:
                await message.reply(TEXTS[lang]["check_failed"])
            continue
        verdict = _verdict({f.level for f in result.flags})
        # В группах отвечаем только на подозрительные ссылки
        if private or url_is_suspicious(result):
            await send_result(message, verdict, format_url_result(result, lang), lang)


async def main() -> None:
    global bot_username
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is not set")
    await db_init()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.delete_webhook()
    me = await bot.get_me()
    bot_username = me.username
    if not me.can_connect_to_business:
        logger.warning("Secretary Mode is off in @BotFather: private chats cannot be connected")
    if not me.can_read_all_group_messages:
        logger.warning("Group privacy is on in @BotFather: the bot does not see group messages")
    await bot.set_my_commands([BotCommand(command="start", description="Start / Начать")])
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
