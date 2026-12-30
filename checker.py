"""Проверка ссылок и файлов."""
import asyncio
import base64
import hashlib
import html
import io
import ipaddress
import re
import socket
import ssl
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import tldextract

# ============================================================
#  CHECKER
# ============================================================

TIMEOUT = 12.0
USER_AGENT = "Mozilla/5.0 (compatible; LinkGuardBot/1.0)"
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

OFFICIAL_DOMAINS = {
    "t.me", "telegram.org", "telegram.me", "telegram.dog",
    "fragment.com", "tg.dev", "tx.me",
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
    "typosquat", "userinfo",
}


# сайты, под которые чаще всего подделываются адреса с опечаткой
POPULAR_DOMAINS = {
    "steamcommunity.com", "steampowered.com", "paypal.com", "google.com", "telegram.org",
    "instagram.com", "facebook.com", "whatsapp.com", "apple.com", "microsoft.com", "amazon.com",
    "youtube.com", "netflix.com", "discord.com", "roblox.com", "binance.com", "github.com",
    "sberbank.ru", "tinkoff.ru", "gosuslugi.ru", "avito.ru", "yandex.ru", "privatbank.ua",
}
MAX_PAGE = 1_000_000  # байт страницы достаточно для поиска форм
CACHE_TTL = 600
_cache: dict = {}


def _plain(label: str) -> str:
    """Убирает визуальные подмены: rn вместо m, цифры вместо букв."""
    return label.replace("rn", "m").replace("vv", "w").translate(str.maketrans("015", "ols"))


def _one_typo(a: str, b: str) -> bool:
    """Одна замена, вставка, пропуск или перестановка соседних букв."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) != len(b):
        short, long = sorted((a, b), key=len)
        return short[i:] == long[i + 1:]
    swapped = a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]
    return a[i + 1:] == b[i + 1:] or swapped


def typosquat_of(registered: str) -> Optional[str]:
    """Настоящий домен, под который подделан registered."""
    if registered in POPULAR_DOMAINS:
        return None
    label = registered.split(".")[0]
    for real in sorted(POPULAR_DOMAINS):
        name = real.split(".")[0]
        if label != name and (_plain(label) == name or (len(name) >= 6 and _one_typo(label, name))):
            return real
    return None


def _host(url: str) -> str:
    # hostname, а не netloc: в https://telegram.org:443@evil.com сайт — evil.com
    return _norm(urlparse(url).hostname or "")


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


async def is_public_host(host: str) -> bool:
    """False для localhost и внутренних адресов: бот не должен в них ходить."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return True  # не резолвится — запрос всё равно не состоится
    return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


async def _block_private(request: httpx.Request) -> None:
    # срабатывает и на каждом редиректе
    if not await is_public_host(request.url.host):
        raise httpx.RequestError("private address blocked", request=request)


async def _expand_shortener(client, url: str) -> str:
    d = _host(url)
    if d not in SHORTENERS:
        return url
    try:
        async with client.stream("GET", url, follow_redirects=True, timeout=TIMEOUT) as r:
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
        body = bytearray()
        async with client.stream("GET", url, follow_redirects=True, timeout=TIMEOUT) as r:
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) >= MAX_PAGE:
                    break
        info["reachable"] = True
        info["final_url"] = str(r.url)
        info["final_domain"] = _host(str(r.url))
        info["redirect_chain"] = [str(h.url) for h in r.history]
        h = body.decode(r.encoding or "utf-8", errors="replace").lower()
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
            score += 50
        elif f.level == "warning":
            score += 20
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
    """Проверка ссылки; повторные запросы того же адреса берутся из кэша."""
    cached = _cache.get(url)
    if cached and time.time() - cached.timestamp < CACHE_TTL:
        return cached
    result = await _analyze_url(url, sb_key, vt_key)
    if len(_cache) >= 500:
        _cache.clear()
    _cache[url] = result
    return result


async def _none():
    return None


async def _analyze_url(url: str, sb_key: str, vt_key: str) -> CheckResult:
    r = CheckResult(url=url, final_url=url, domain="", registered="", timestamp=time.time())

    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=False,
                                 event_hooks={"request": [_block_private]}) as client:
        expanded = await _expand_shortener(client, url)
        if expanded != url:
            r.expanded_from = url
            r.final_url = expanded

        domain = _host(r.final_url)
        r.domain = domain
        sub, dom, suffix, registered = _parts(domain)
        r.registered = registered

        if not await is_public_host(domain):
            r.flags.append(Flag("warning", "private_address", "Адрес внутренней сети"))
            r.risk_score = _calc_risk(r.flags)
            r.risk_level = _risk_level(r.risk_score)
            return r

        if not registered:
            return r

        userinfo = urlparse(r.final_url).username is not None
        if _is_official(domain) and not userinfo:
            r.official = True
            r.flags.append(Flag("ok", "official", "Официальный домен"))
            r.risk_level = "ok"
            return r

        if userinfo:
            r.flags.append(Flag("critical", "userinfo", "Настоящий адрес спрятан после @"))
        real = typosquat_of(registered)
        if real:
            r.flags.append(Flag("critical", "typosquat", f"Похоже на {real}, но это не он",
                                meta={"real": real}))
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

        # сетевые проверки идут параллельно: так ответ приходит в разы быстрее
        age, r.ip, ssl_info, page = await asyncio.gather(
            _rdap_age(client, registered), _resolve_dns(domain),
            _ssl_check(domain), _inspect_page(client, r.final_url))
        if age is not None:
            r.domain_age = age
            if age <= 7:
                r.flags.append(Flag("critical", "fresh_domain",
                                    f"Домен создан {age} дн. назад",
                                    meta={"age": age}))
            elif age <= 30:
                r.flags.append(Flag("warning", "young_domain", f"Молодой домен ({age} дн.)",
                                    meta={"age": age}))

        if ssl_info:
            r.ssl_valid = ssl_info.get("valid")
            r.ssl_issuer = ssl_info.get("issuer")
            r.ssl_days_left = ssl_info.get("days_left")
            if ssl_info.get("valid") is False:
                r.flags.append(Flag("warning", "ssl", "Проблемы с SSL-сертификатом"))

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

        uh, us, sb, vt = await asyncio.gather(
            _urlhaus_check(client, r.final_url), _urlscan_search(client, domain),
            _safe_browsing_check(client, r.final_url, sb_key) if sb_key else _none(),
            _virustotal_check(client, r.final_url, vt_key) if vt_key else _none())
        if uh:
            r.reputation["urlhaus"] = uh
            if uh.get("listed"):
                r.flags.append(Flag("critical", "urlhaus", "URLhaus: в базе фишинга"))

        if us:
            r.reputation["urlscan"] = us
            if us.get("malicious", 0) > 0:
                r.flags.append(Flag("critical", "urlscan",
                                    f"urlscan.io: {us['malicious']} вредоносных сканов",
                                    meta={"n": us["malicious"]}))

        if sb_key:
            if sb is not None:
                r.reputation["safe_browsing"] = sb
                if sb.get("matches", 0) > 0:
                    r.flags.append(Flag("critical", "gsb", "Google Safe Browsing: угроза"))

        if vt_key:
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
