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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import aiosqlite
import httpx
import tldextract
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ChatMemberStatus, ChatType, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand, CallbackQuery, ChatMemberUpdated,
    InlineKeyboardButton, InlineKeyboardMarkup,
    InlineQuery, InlineQueryResultArticle,
    InputTextMessageContent, Message,
)
from dotenv import load_dotenv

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

        if page.get("asks_password"):
            r.flags.append(Flag("critical", "form_password", "Форма ввода пароля"))
        if page.get("asks_code"):
            r.flags.append(Flag("critical", "form_code", "Запрос кода"))
        if page.get("has_qr") and not r.official:
            r.flags.append(Flag("critical", "qr", "QR-код на странице"))
        if page.get("mentions_telegram") and not r.official:
            r.flags.append(Flag("critical", "mentions_telegram", "Упоминает Telegram/Fragment"))

        fd = page.get("final_domain", "")
        if fd and fd != domain and not _is_official(fd):
            r.flags.append(Flag("warning", "redirect_cross",
                                f"Редирект на другой домен: {fd}", meta={"domain": fd}))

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

dp = Dispatcher()

HELP_TEXT = (
    "<b>Link Guard</b> проверяет ссылки и файлы.\n\n"
    "Пришлите ссылку или файл, либо используйте команду:\n"
    "/check https://example.com — проверить ссылку\n"
    "/help — эта справка"
)

FILE_FLAG_TEXTS = {
    "bad_ext": "Опасное расширение файла",
    "archive": "Архив: содержимое не проверяется",
    "download_fail": "Не удалось скачать файл",
    "too_big": "Файл больше 20 МБ, не скачивался",
    "vt_file": "VirusTotal нашёл угрозы",
    "vt_clean": "VirusTotal: угроз не найдено",
}


def _verdict(levels: set) -> str:
    if "critical" in levels:
        return "🔴 Опасно"
    if "warning" in levels:
        return "🟡 Осторожно"
    return "🟢 Явных угроз не найдено"


def format_url_result(r: CheckResult) -> str:
    lines = [f"<b>{_verdict({f.level for f in r.flags})}</b>",
             escape(r.domain or r.url)]
    if r.threat_type:
        lines.append(f"Тип угрозы: {r.threat_type}")
    lines += [f"• {escape(f.text)}" for f in r.flags]
    if r.final_url != r.url:
        lines.append(f"Ведёт на: {escape(r.final_url[:500])}")
    return "\n".join(lines)


def format_file_result(r: FileResult) -> str:
    lines = [f"<b>{_verdict({level for level, _, _ in r.flags})}</b>",
             escape(r.name)]
    lines += [f"• {FILE_FLAG_TEXTS[code]}" for _, code, _ in r.flags
              if code in FILE_FLAG_TEXTS]
    return "\n".join(lines)


async def reply_with_checks(message: Message, urls: list) -> None:
    private = message.chat.type == ChatType.PRIVATE
    for url in urls[:5]:
        url = url.rstrip(".,!?;:)")
        try:
            result = await analyze_url(url, SB_KEY, VT_KEY)
        except Exception:
            logger.exception("URL check failed")
            if private:
                await message.reply("Не удалось проверить ссылку.")
            continue
        # В группах отвечаем только на подозрительные ссылки
        if private or any(f.level in ("critical", "warning") for f in result.flags):
            await message.reply(format_url_result(result))


@dp.message(CommandStart())
@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@dp.message(Command("check"))
async def cmd_check(message: Message) -> None:
    urls = extract_urls(message.text)
    if not urls:
        await message.reply("Укажите ссылку: /check https://example.com")
        return
    await reply_with_checks(message, urls)


@dp.message(F.document | F.video | F.audio | F.voice | F.animation)
async def on_file(message: Message, bot: Bot) -> None:
    result = await check_file(bot, message, VT_KEY)
    if (message.chat.type == ChatType.PRIVATE
            or any(level in ("critical", "warning") for level, _, _ in result.flags)):
        await message.reply(format_file_result(result))


@dp.message(F.text | F.caption)
async def on_text(message: Message) -> None:
    urls = extract_urls(message.text or message.caption)
    if urls:
        await reply_with_checks(message, urls)
    elif message.chat.type == ChatType.PRIVATE:
        await message.answer(HELP_TEXT)


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is not set")
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.delete_webhook()
    await bot.set_my_commands([
        BotCommand(command="start", description="Начать"),
        BotCommand(command="check", description="Проверить ссылку"),
        BotCommand(command="help", description="Справка"),
    ])
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
