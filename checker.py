"""Defensive link/file triage, not a sandbox or proof of safety.

Never connect to submitted URLs or resolve their hosts. Only fixed reputation
providers can be queried, with the public registrable domain or its root URL.
File content is never executed or uploaded: optional VirusTotal lookup uses a
bounded Telegram download for static inspection and a SHA-256 hash.
"""
import asyncio
import base64
import copy
import hashlib
import html
import io
import json
import os
import subprocess
import sys
import ipaddress
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional
from urllib.parse import urlsplit

import httpx
import tldextract
import archive_scan

TIMEOUT = 8.0
USER_AGENT = "AntiScamBot/2.0"
MAX_URL_LENGTH = 4096
MAX_EXTRACT_TEXT = 16_384
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
# Do not auto-download a public suffix list at runtime, or probe a user's host.
_EXTRACT = tldextract.TLDExtract(cache_dir=None, suffix_list_urls=(), include_psl_private_domains=True)
_BARE_RE = re.compile(r"(?<![\w@./:\-\u00ad\u200b\u200c\u200d\u2060\ufeff])(?:[\w-]+\.)+[\w-]{2,63}(?::[0-9]{1,5})?(?:[/?#][^\s<>\"']*)?", re.UNICODE)
_EMAIL_RE = re.compile(r"(?<![\w.!#$%&'*+/=?^_`{|}~-])[\w.!#$%&'*+/=?^_`{|}~-]+@(?:[\w-]+\.)+[\w-]+", re.UNICODE)
_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_HIDDEN = _BIDI | frozenset("\u00ad\u034f\u180e\u200b\u200c\u200d\u2060\ufeff")
_NONSTANDARD_DOTS = frozenset("\u3002\uff0e\uff61")
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z", re.IGNORECASE)
_TOKEN_PATH = re.compile(r"(?:^|/)(?:reset[-_]?password|oauth|sso|verify[-_]?email|magic[-_]?link|token|invites?)(?:/|$)", re.IGNORECASE)

# Recognition of a base domain is an identity hint, not trust in its content.
# User-generated content and redirects may be unsafe even on familiar services.
OFFICIAL_DOMAINS = {"t.me", "telegram.org", "telegram.me", "telegram.dog", "fragment.com"}
POPULAR_DOMAINS = {
    "steamcommunity.com", "steampowered.com", "paypal.com", "google.com", "telegram.org",
    "instagram.com", "facebook.com", "whatsapp.com", "apple.com", "microsoft.com", "amazon.com",
    "youtube.com", "netflix.com", "discord.com", "roblox.com", "binance.com", "github.com",
    "sberbank.ru", "tinkoff.ru", "gosuslugi.ru", "avito.ru", "yandex.ru", "privatbank.ua",
}
# Distinctive identifiers only. Common words by themselves are not a scam signal.
BRAND_KEYWORDS = {"telegram", "telegrarn", "telegran", "телеграм", "tonkeeper", "steamcommunity", "steampowered", "paypal", "roblox", "gosuslugi", "privatbank"}
SUSPICIOUS_TLDS = {
    ".tk", ".ml", ".ga", ".cf", ".gq", ".xyz", ".top", ".click", ".link", ".work", ".date",
    ".men", ".stream", ".download", ".bid", ".loan", ".win", ".review", ".accountant",
    ".science", ".party", ".racing", ".country",
}
SHORTENERS = {
    "bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "is.gd", "cutt.ly", "shorturl.at",
    "rb.gy", "clck.ru", "vk.cc", "did.li", "v.gd", "soo.gd", "s.id", "reurl.cc",
}
SHADY_DOMAIN_CODES = {"punycode", "mixed_script", "brand", "fresh_domain", "young_domain", "tld", "ip", "typosquat", "userinfo", "url_visibility", "encoded_authority"}
_NO_PROVIDER_SUFFIX = {"local", "localhost", "internal", "invalid", "test", "example", "onion", "home", "lan"}
# Bounded cache contains only public-domain reputation summaries, never submitted URLs or credentials.
CACHE_TTL = 600
_cache: dict = {}


def _invisible(value: str) -> bool:
    return any(char in _HIDDEN or unicodedata.category(char) in {"Cc", "Cf"} for char in value)


def escape(s: str) -> str:
    # Prevent control characters from visually reordering the host/file name in Telegram reports.
    visible = "".join(f"[U+{ord(c):04X}]" if c in _HIDDEN or (unicodedata.category(c) in {"Cc", "Cf"} and c not in "\n\t") else c for c in str(s))
    return html.escape(visible, quote=False)


def _norm(domain: str) -> str:
    return domain.lower().rstrip(".")


def _host(url: str) -> str:
    try:
        return _norm(urlsplit(url).hostname or "")
    except (ValueError, UnicodeError):
        return ""


def _is_official(domain: str) -> bool:
    d = _norm(domain)
    return any(d == o or d.endswith("." + o) for o in OFFICIAL_DOMAINS | POPULAR_DOMAINS)


def _parts(domain: str):
    ext = _EXTRACT(domain)
    registered = getattr(ext, "top_domain_under_public_suffix", None) or ".".join(p for p in (ext.domain, ext.suffix) if p)
    return ext.subdomain, ext.domain, ext.suffix, registered


def _scripts(label: str) -> set[str]:
    return {name.split(" ", 1)[0] for c in label for name in [unicodedata.name(c, "")] if c.isalpha() and name.startswith(("LATIN ", "CYRILLIC ", "GREEK "))}


def _has_mixed_script(domain: str) -> bool:
    return any(len(_scripts(label)) > 1 for label in domain.split("."))


def _decoded_host(domain: str) -> str:
    try:
        return ".".join(label.encode("ascii").decode("idna") if label.startswith("xn--") else label for label in domain.split("."))
    except (UnicodeError, ValueError):
        return domain


def _plain(label: str) -> str:
    label = unicodedata.normalize("NFKC", label).casefold()
    return label.replace("rn", "m").replace("vv", "w").translate(str.maketrans("015", "ols"))


def _one_typo(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) != len(b):
        short, long = sorted((a, b), key=len)
        return short[i:] == long[i + 1:]
    return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def typosquat_of(registered: str) -> Optional[str]:
    if registered in POPULAR_DOMAINS or registered in OFFICIAL_DOMAINS:
        return None
    label = _decoded_host(registered.split(".")[0])
    for real in sorted(POPULAR_DOMAINS):
        name = real.split(".")[0]
        if label == name or (_plain(label) == _plain(name)) or (len(name) >= 6 and _one_typo(label, name)):
            return real
    return None


def _looks_like_brand(domain: str) -> bool:
    if _is_official(domain):
        return False
    labels = re.split(r"[.-]", _decoded_host(domain).lower())
    # Exact domain embedded under an unrelated suffix, or a distinctive brand token.
    return any(x in BRAND_KEYWORDS for x in labels) or any(f".{name}." in f".{domain}." for name in POPULAR_DOMAINS | OFFICIAL_DOMAINS)


def _ip(host: str):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _is_ip(host: str) -> bool:
    return _ip(host) is not None


def _numeric_like(host: str) -> bool:
    # Reject ambiguous all-numeric authority names rather than interpreting them.
    return bool(re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)(?:\.(?:[0-9]+|0x[0-9a-f]+))*", host, re.IGNORECASE))


def _ascii_host(host: str) -> str:
    if not host or _invisible(host) or any(c in _NONSTANDARD_DOTS for c in host):
        return ""
    try:
        ascii_host = _norm(host.encode("idna").decode("ascii"))
    except (UnicodeError, ValueError):
        return ""
    if len(ascii_host) > 253 or not all(_DNS_LABEL.fullmatch(label) for label in ascii_host.split(".")):
        return ""
    return ascii_host


async def is_public_host(host: str) -> bool:
    """Syntactic public-address eligibility, NOT a DNS or connectivity check."""
    address = _ip(host)
    if address is not None:
        return address.is_global
    ascii_host = _ascii_host(host)
    if not ascii_host or _numeric_like(ascii_host):
        return False
    ext = _EXTRACT(ascii_host)
    return bool(ext.suffix and ext.domain and ascii_host.rsplit(".", 1)[-1] not in _NO_PROVIDER_SUFFIX)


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
    risk_level: str = "unknown"
    threat_type: Optional[str] = None
    expanded_from: Optional[str] = None
    timestamp: float = 0.0


def extract_urls(text: str) -> list:
    """Extract explicit and ordinary bare links, without repairing hidden/ambiguous syntax."""
    text = str(text or "")
    truncated = len(text) > MAX_EXTRACT_TEXT
    text = text[:MAX_EXTRACT_TEXT]
    explicit = [(m.start(), m.end(), m.group()) for m in URL_RE.finditer(text)]
    emails = [(m.start(), m.end()) for m in _EMAIL_RE.finditer(text)]
    found = [(start, end, value) for start, end, value in explicit if not truncated or end < len(text)]
    # Even a clipped explicit URL owns its span: no inner query token becomes a separate link.
    occupied = [(start, end) for start, end, _ in explicit] + emails
    for m in _BARE_RE.finditer(text):
        if truncated and m.end() == len(text):
            continue
        if any(m.start() < end and start < m.end() for start, end in occupied):
            continue
        # Never salvage a different public host from a visible word split by a format mark.
        neighbors = text[m.start() - 1:m.start()] if m.start() else ""
        neighbors += text[m.end():m.end() + 1]
        if any(c in _HIDDEN or unicodedata.category(c) == "Cf" for c in neighbors):
            continue
        candidate = m.group()
        host = _host("https://" + candidate)
        ascii_host = _ascii_host(host)
        if ascii_host and _EXTRACT(ascii_host).suffix:
            found.append((m.start(), m.end(), "https://" + candidate))
    return list(dict.fromkeys(value for _, _, value in sorted(found)))


def _flag(result: CheckResult, level: str, code: str, text: str, **meta) -> None:
    if not any(flag.code == code for flag in result.flags):
        result.flags.append(Flag(level, code, text, meta=meta))


def _calc_risk(flags: list) -> int:
    # Uncertainty is not evidence of malware and must not inflate a heuristic score.
    weights = {"critical": 50, "warning": 20, "info": 0}
    return min(sum(weights.get(f.level, 0) for f in flags if f.code not in {"check_incomplete", "official_content", "file_unverified", "too_big", "download_fail", "archive_unsupported", "archive_unreadable", "archive_encrypted", "scan_limit"}), 100)


def _risk_level(score: int) -> str:
    if score >= 80:
        return "critical"
    if score >= 60:
        return "high"
    if score >= 40:
        return "medium"
    if score >= 20:
        return "low"
    return "unknown"


def _finish(result: CheckResult) -> CheckResult:
    # The raw user link is local to analyze_url; reports/cache retain only a host hint.
    if any(f.code in {"invalid_url", "private_address"} for f in result.flags):
        result.domain = result.registered = ""
        result.ip = None
    result.url = result.final_url = result.domain
    _flag(result, "warning", "check_incomplete", "Содержимое сайта и конечный адрес не проверены")
    if any(f.level == "critical" for f in result.flags):
        if any(f.code in {"urlhaus", "gsb", "vt"} and f.level == "critical" for f in result.flags):
            result.threat_type = "фишинг / вредоносная ссылка"
        else:
            result.threat_type = "подозрительная ссылка"
    result.risk_score = _calc_risk(result.flags)
    result.risk_level = _risk_level(result.risk_score)
    return result


def _count(value) -> int:
    return value if type(value) is int and value >= 0 else 0


def _valid_stats(stats) -> Optional[dict]:
    if not isinstance(stats, dict):
        return None
    reviewed = {"malicious", "phishing", "suspicious", "harmless", "undetected"}
    diagnostics = {"timeout", "confirmed-timeout", "failure", "type-unsupported"}
    counts = {key: value for key, value in stats.items()
              if key in reviewed | diagnostics and type(value) is int and value >= 0}
    # Timeouts/errors alone contain no engine verdict and must appear as unknown.
    return counts if any(counts.get(key, 0) for key in reviewed) else None


async def _rdap_age(client, registered: str) -> Optional[int]:
    # No redirect following: never leave the fixed reputation-provider endpoint.
    try:
        response = await client.get(f"https://rdap.org/domain/{registered}")
        if response.status_code != 200:
            return None
        events = response.json().get("events")
        if not isinstance(events, list):
            return None
        for event in events:
            if not isinstance(event, dict) or event.get("eventAction") != "registration" or not isinstance(event.get("eventDate"), str):
                continue
            try:
                registered_at = datetime.fromisoformat(event["eventDate"].replace("Z", "+00:00"))
                age = (datetime.now(timezone.utc) - registered_at).days
            except (TypeError, ValueError, OverflowError):
                continue
            if age >= 0:
                return age
    except Exception:
        return None
    return None


async def _urlhaus_check(client, origin: str) -> Optional[dict]:
    try:
        response = await client.post("https://urlhaus-api.abuse.ch/v1/url/", data={"url": origin})
        if response.status_code == 200:
            data = response.json()
            if data.get("query_status") == "is_listed":
                return {"listed": True}
            if data.get("query_status") in {"no_results", "url_not_found"}:
                return {"listed": False}
    except Exception:
        pass
    return None


async def _urlscan_search(client, domain: str) -> Optional[dict]:
    try:
        response = await client.get("https://urlscan.io/api/v1/search/", params={"q": f"domain:{domain}"})
        if response.status_code == 200:
            entries = response.json().get("results")
            if not isinstance(entries, list):
                return None
            known = []
            for entry in entries:
                verdicts = entry.get("verdicts") if isinstance(entry, dict) else None
                overall = verdicts.get("overall") if isinstance(verdicts, dict) else None
                malicious = overall.get("malicious") if isinstance(overall, dict) else None
                if isinstance(malicious, bool):
                    known.append(malicious)
            # Search with no verdicts is absence of data, not a clean verdict.
            if not known:
                return None
            return {"total": len(known), "malicious": sum(known)}
    except Exception:
        pass
    return None


async def _safe_browsing_check(client, origin: str, key: str) -> Optional[dict]:
    try:
        response = await client.post(
            "https://safebrowsing.googleapis.com/v4/threatMatches:find", params={"key": key},
            json={"client": {"clientId": "antiscam", "clientVersion": "2.0"}, "threatInfo": {
                "threatTypes": ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE", "POTENTIALLY_HARMFUL_APPLICATION"],
                "platformTypes": ["ANY_PLATFORM"], "threatEntryTypes": ["URL"],
                "threatEntries": [{"url": origin}],
            }},
        )
        if response.status_code == 200:
            result = response.json()
            if isinstance(result, dict) and "error" not in result and isinstance(result.get("matches", []), list):
                matches = result.get("matches", [])
                if not matches:
                    return {"matches": 0} if "matches" in result or not result else None
                valid = [item for item in matches if isinstance(item, dict) and item.get("threatType") in
                         {"MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE", "POTENTIALLY_HARMFUL_APPLICATION"}]
                return {"matches": len(valid)} if valid else None
    except Exception:
        pass
    return None


async def _virustotal_check(client, origin: str, key: str) -> Optional[dict]:
    try:
        uid = base64.urlsafe_b64encode(origin.encode()).decode().rstrip("=")
        response = await client.get(f"https://www.virustotal.com/api/v3/urls/{uid}", headers={"x-apikey": key})
        if response.status_code == 200:
            return _valid_stats(response.json()["data"]["attributes"]["last_analysis_stats"])
    except Exception:
        pass
    return None


async def _none():
    return None


async def _bounded_provider(awaitable, timeout: float):
    """One fixed-provider operation has a total deadline; cancellation of the caller propagates."""
    try:
        return await asyncio.wait_for(awaitable, timeout=timeout)
    except Exception:
        # Never log a provider URL/query/key or return an unvalidated clean result.
        return None


async def _domain_reputation(registered: str, scheme: str, sb_key: str, vt_key: str) -> dict:
    key = (registered, scheme, bool(sb_key), bool(vt_key))
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_TTL:
        return copy.deepcopy(cached[1])
    # Only the public registrable domain, never subdomain/path/query/fragment/userinfo.
    origin = f"{scheme}://{registered}/"
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=False, timeout=TIMEOUT) as client:
        requests = (
            _rdap_age(client, registered), _urlhaus_check(client, origin), _urlscan_search(client, registered),
            _safe_browsing_check(client, origin, sb_key) if sb_key else _none(),
            _virustotal_check(client, origin, vt_key) if vt_key else _none(),
        )
        age, uh, us, sb, vt = await asyncio.gather(*(_bounded_provider(request, TIMEOUT) for request in requests))
    data = {k: v for k, v in (("domain_age", age), ("urlhaus", uh), ("urlscan", us), ("safe_browsing", sb), ("virustotal", vt)) if v is not None}
    if len(_cache) >= 500:
        _cache.clear()
    if data:
        _cache[key] = (time.monotonic(), copy.deepcopy(data))
    return data


def _apply_reputation(result: CheckResult, data: dict) -> None:
    age = data.get("domain_age")
    if type(age) is int and age >= 0:
        result.domain_age = age
        if age <= 7:
            _flag(result, "warning", "fresh_domain", "Домен зарегистрирован недавно", age=age)
        elif age <= 30:
            _flag(result, "warning", "young_domain", "Молодой домен", age=age)
    result.reputation = {k: v for k, v in data.items() if k != "domain_age"}
    if data.get("urlhaus", {}).get("listed") is True:
        _flag(result, "critical", "urlhaus", "Корневой адрес присутствует в базе угроз")
    malicious_scans = _count(data.get("urlscan", {}).get("malicious"))
    if malicious_scans:
        _flag(result, "warning", "urlscan", "В истории домена найдены подозрительные сканы", n=malicious_scans)
    if _count(data.get("safe_browsing", {}).get("matches")):
        _flag(result, "critical", "gsb", "Google Safe Browsing: угроза на корневом адресе")
    vt = data.get("virustotal", {})
    malicious = _count(vt.get("malicious")) + _count(vt.get("phishing"))
    suspicious = _count(vt.get("suspicious"))
    if malicious or suspicious:
        _flag(result, "critical" if malicious >= 2 else "warning", "vt", "VirusTotal: срабатывания для корневого адреса", n=malicious + suspicious)


async def analyze_url(url: str, sb_key: str = "", vt_key: str = "") -> CheckResult:
    """Static submitted-link checks + passive public-domain reputation; no target visit."""
    raw = str(url or "").strip()
    result = CheckResult(url=raw, final_url=raw, domain="", registered="", timestamp=time.time(),
                         page={"reachable": False, "inspection": "not_performed"})
    if _invisible(raw):
        _flag(result, "warning", "url_visibility", "В ссылке есть скрытые управляющие символы")
    if not raw or len(raw) > MAX_URL_LENGTH or any(c.isspace() for c in raw):
        _flag(result, "warning", "invalid_url", "Некорректная или неоднозначная ссылка")
        return _finish(result)
    try:
        parsed = urlsplit(raw)
        host = _norm(parsed.hostname or "")
        port = parsed.port
    except (ValueError, UnicodeError):
        _flag(result, "warning", "invalid_url", "Некорректная или неоднозначная ссылка")
        return _finish(result)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not host:
        _flag(result, "warning", "invalid_url", "Нет корректного HTTP(S)-адреса")
        return _finish(result)
    if parsed.scheme == "http":
        _flag(result, "warning", "insecure_http", "Ссылка использует незашифрованный HTTP")
    if "@" in parsed.netloc:
        _flag(result, "critical", "userinfo", "Настоящий адрес спрятан после @")
    authority_ambiguous = ("%" in parsed.netloc or "\\" in raw or any(c in _NONSTANDARD_DOTS for c in parsed.netloc))
    if authority_ambiguous:
        _flag(result, "warning", "encoded_authority", "Неоднозначное кодирование адреса")
    if port is not None and port != (443 if parsed.scheme == "https" else 80):
        _flag(result, "warning", "unusual_port", "Нестандартный порт")
    private_invite = host in {"t.me", "telegram.me", "telegram.dog"} and parsed.path.lstrip("/").startswith(("+", "joinchat/"))
    sensitive = bool(parsed.query or parsed.fragment or "@" in parsed.netloc or private_invite or _TOKEN_PATH.search(parsed.path))
    if sensitive:
        _flag(result, "info", "sensitive_url", "Частные параметры и адреса не передаются сервисам")
    if re.search(r"(?:^//|https?://)", parsed.path, re.IGNORECASE):
        _flag(result, "warning", "deceptive_path", "В пути есть другой адрес; назначение не проверено")

    address = _ip(host)
    if address is not None:
        result.domain = str(address)
        result.ip = str(address)
        result.registered = str(address)
        _flag(result, "warning", "ip", "Ссылка на IP-адрес")
        if not address.is_global:
            _flag(result, "warning", "private_address", "Адрес внутренней или специальной сети")
        return _finish(result)
    if _numeric_like(host):
        _flag(result, "warning", "ip", "Неоднозначный числовой адрес")
        _flag(result, "warning", "invalid_url", "Некорректный числовой адрес")
        return _finish(result)
    ascii_host = _ascii_host(host)
    if not ascii_host:
        _flag(result, "warning", "invalid_url", "Некорректное имя хоста")
        return _finish(result)
    result.domain = ascii_host
    decoded = _decoded_host(ascii_host)
    if decoded != ascii_host or any(ord(c) > 127 for c in host):
        _flag(result, "warning", "punycode", "Интернационализированное имя домена; проверьте написание")
    if _has_mixed_script(decoded):
        _flag(result, "warning", "mixed_script", "Смешанные алфавиты в одном имени")
    ext = _EXTRACT(ascii_host)
    sub, _, suffix, registered = _parts(ascii_host)
    result.registered = registered
    if not suffix or not ext.domain or ascii_host.rsplit(".", 1)[-1] in _NO_PROVIDER_SUFFIX:
        _flag(result, "warning", "invalid_url", "Публичный домен не подтверждается форматом адреса")
        if ascii_host.rsplit(".", 1)[-1] in _NO_PROVIDER_SUFFIX:
            _flag(result, "warning", "private_address", "Непубличный или зарезервированный домен")
        return _finish(result)
    if suffix and "." + suffix in SUSPICIOUS_TLDS:
        _flag(result, "warning", "tld", "Доменная зона требует внимательности", suffix=suffix)
    if len(sub.split(".")) >= 3:
        _flag(result, "warning", "subdomain", "Глубокий поддомен")
    result.official = _is_official(ascii_host) and not authority_ambiguous and "@" not in parsed.netloc and not _invisible(raw)
    if result.official:
        _flag(result, "info", "official", "Узнаваемый базовый домен")
        _flag(result, "warning", "official_content", "Базовый домен не подтверждает безопасность содержимого")
    real = typosquat_of(registered)
    if real:
        _flag(result, "warning", "typosquat", "Домен похож на другой известный адрес", real=real)
    if _looks_like_brand(ascii_host):
        _flag(result, "warning", "brand", "Имя сервиса упоминается в другом домене")
    if registered in SHORTENERS:
        _flag(result, "warning", "shortener", "Сокращённая ссылка; конечный адрес не раскрыт")
    if ascii_host in {"t.me", "telegram.me", "telegram.dog"}:
        path = parsed.path.strip("/")
        if path.startswith(("+", "joinchat/")):
            _flag(result, "info", "tme_invite", "Инвайт-ссылка Telegram")
        elif path:
            _flag(result, "info", "tme_user", "Ссылка на содержимое Telegram")

    # Do not make even a passive lookup for malformed/masked, private, shortened or sensitive links.
    if (authority_ambiguous or sensitive or _invisible(raw) or registered in SHORTENERS
            or getattr(ext, "is_private", False)):
        return _finish(result)
    try:
        _apply_reputation(result, await _domain_reputation(registered, parsed.scheme, sb_key, vt_key))
    except Exception:
        # Provider outages and malformed responses cannot convert a warning into a clean result.
        pass
    return _finish(result)


# File metadata and optional hash-only reputation lookup.
FILE_TIMEOUT = 15.0
MAX_DOWNLOAD = 20 * 1024 * 1024
_FILE_GATE = asyncio.Semaphore(2)
DANGEROUS_EXTS = {
    ".exe", ".scr", ".bat", ".cmd", ".com", ".pif", ".cpl", ".msi", ".msp", ".msix", ".msixbundle", ".appx", ".appxbundle",
    ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".jar", ".jnlp", ".sct",
    ".apk", ".apks", ".xapk", ".aab", ".lnk", ".reg", ".inf", ".docm", ".xlsm", ".pptm", ".dotm", ".xlsb", ".iqy", ".slk",
    ".url", ".application", ".scf", ".sh", ".bash", ".zsh", ".command", ".py", ".pyw", ".pyc", ".pl", ".rb", ".php", ".lua", ".luac",
    ".run", ".desktop", ".appimage", ".dll", ".sys", ".drv", ".ocx", ".cab", ".iso", ".img", ".vhd", ".vhdx", ".chm", ".hlp", ".ws", ".mrc", ".msc",
    ".dmg", ".pkg", ".app", ".dylib", ".so", ".deb", ".rpm",
}
ARCHIVE_EXTS = archive_scan.ARCHIVE_SUFFIXES
MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".avif", ".mp4", ".mov", ".avi", ".mkv", ".webm", ".mp3", ".wav", ".ogg", ".flac", ".m4a", ".opus"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".rtf", ".odt", ".csv", ".md", ".html", ".htm", ".mhtml", ".mht"}
ACTIVE_DOC_EXTS = {".pdf", ".doc", ".xls", ".ppt", ".rtf", ".svg", ".html", ".htm", ".mhtml", ".mht"}
_MIME_GROUP = {**{e: "image/" for e in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".avif")},
               **{e: "video/" for e in (".mp4", ".mov", ".avi", ".mkv", ".webm")},
               **{e: "audio/" for e in (".mp3", ".wav", ".flac", ".m4a", ".opus")}}
_EXACT_MIME = {".jpg": {"image/jpeg", "image/jpg", "image/pjpeg"}, ".jpeg": {"image/jpeg", "image/jpg", "image/pjpeg"}, ".png": {"image/png", "image/x-png"}, ".gif": {"image/gif"},
               ".webp": {"image/webp"}, ".pdf": {"application/pdf"}, ".svg": {"image/svg+xml"},
               ".zip": {"application/zip", "application/x-zip-compressed"}, ".apk": {"application/vnd.android.package-archive"}}


@dataclass
class FileResult:
    name: str
    size: int = 0
    ext: str = ""
    sha256: str = ""
    mime: str = ""
    flags: list = field(default_factory=list)
    risk_score: int = 0
    risk_level: str = "unknown"
    threat_type: Optional[str] = None
    vt_stats: Optional[dict] = None
    downloaded: bool = False
    inspection: Optional[archive_scan.Inspection] = None


class _BoundedBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_DOWNLOAD:
            raise ValueError("File download exceeds size limit")
        return super().write(data)


def _normalized_filename(name: str) -> str:
    normalized = unicodedata.normalize("NFKC", name)
    normalized = "".join(c for c in normalized if c not in _HIDDEN and unicodedata.category(c) not in {"Cc", "Cf"})
    return normalized.replace("\\", "/").split("/")[-1].rstrip(" .").lower()


def _mime_mismatch(ext: str, mime: str) -> bool:
    if not mime or mime in {"application/octet-stream", "application/x-octet-stream", "binary/octet-stream"}:
        return False
    if ext in {".mp4", ".m4a", ".webm", ".mov", ".mkv", ".ogg"} and mime.startswith(("audio/", "video/")):
        return False  # Multi-track container metadata alone cannot identify its content type.
    expected = _EXACT_MIME.get(ext)
    if expected is not None:
        return mime not in expected
    group = _MIME_GROUP.get(ext)
    if group:
        # Some media is declared as generic application/container data: only clear cross-type mismatches count.
        return mime.startswith(("audio/", "video/", "image/", "text/")) and not mime.startswith(group)
    if mime in {"application/x-msdownload", "application/x-dosexec", "application/x-executable", "application/vnd.android.package-archive"}:
        return ext not in DANGEROUS_EXTS
    return False


async def _vt_hash(client, sha256: str, key: str) -> Optional[dict]:
    try:
        response = await client.get(f"https://www.virustotal.com/api/v3/files/{sha256}", headers={"x-apikey": key})
        if response.status_code == 200:
            return _valid_stats(response.json()["data"]["attributes"]["last_analysis_stats"])
    except Exception:
        pass
    return None


def _finish_file(result: FileResult) -> FileResult:
    if result.inspection is None or not result.inspection.complete:
        result.flags.append(("warning", "file_unverified", {}))
    else:
        result.flags.append(("info", "static_scan", {}))
    levels = [Flag(level, code, "") for level, code, _ in result.flags]
    result.risk_score = _calc_risk(levels)
    result.risk_level = _risk_level(result.risk_score)
    return result


def _file_metadata(name: str, size: int, mime: str, *, has_name=True) -> FileResult:
    normalized = _normalized_filename(name)
    ext = PurePosixPath(normalized).suffix
    result = FileResult(name=name, size=size, ext=ext, mime=mime)
    unicode_normalized = unicodedata.normalize("NFKC", name)
    raw_name = name.replace("\\", "/").split("/")[-1].rstrip(" .").lower()
    suffix_changed = PurePosixPath(raw_name).suffix != ext
    introduced_separator = any(c in unicode_normalized and c not in name for c in ("/", "\\"))
    if (_invisible(name) or name.rstrip(" .") != name or "/" in name or "\\" in name
            or suffix_changed or introduced_separator):
        result.flags.append(("warning", "file_visibility", {}))
    if ext in DANGEROUS_EXTS:
        result.flags.append(("warning", "bad_ext", {"ext": ext}))
    elif ext in ARCHIVE_EXTS:
        result.flags.append(("info", "archive", {}))
    elif ext in ACTIVE_DOC_EXTS:
        result.flags.append(("info", "active_document", {}))
    elif ext in MEDIA_EXTS:
        result.flags.append(("info", "media", {}))
    elif ext in DOC_EXTS:
        result.flags.append(("info", "doc", {}))
    elif has_name:
        result.flags.append(("info", "unknown_ext", {}))
    suffixes = PurePosixPath(normalized).suffixes
    if len(suffixes) > 1 and ext in DANGEROUS_EXTS and any(s in MEDIA_EXTS | DOC_EXTS for s in suffixes[:-1]):
        result.flags.append(("critical", "double_ext", {}))
    if _mime_mismatch(ext, mime):
        result.flags.append(("warning", "mime_mismatch", {}))
    return result


async def _apply_file_hash_reputation(result: FileResult, vt_key: str) -> None:
    if result.sha256 and vt_key:
        try:
            async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=False, timeout=FILE_TIMEOUT) as client:
                stats = await _bounded_provider(_vt_hash(client, result.sha256, vt_key), FILE_TIMEOUT)
            if stats:
                result.vt_stats = stats
                malicious = _count(stats.get("malicious")) + _count(stats.get("phishing"))
                suspicious = _count(stats.get("suspicious"))
                if malicious or suspicious:
                    result.flags.append(("critical" if malicious else "warning", "vt_file", {"n": malicious + suspicious}))
                elif _count(stats.get("harmless")) or _count(stats.get("undetected")):
                    result.flags.append(("info", "vt_clean", {}))
        except Exception:
            pass


async def check_file_hash(name: str, size: int, mime: str, sha256: str, vt_key: str = "") -> FileResult:
    """Check client-computed SHA-256 without receiving or executing the original file."""
    if not isinstance(sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", sha256):
        raise ValueError("Invalid SHA-256")
    result = _file_metadata(name, size, mime)
    result.sha256 = sha256
    await _apply_file_hash_reputation(result, vt_key)
    return _finish_file(result)


def _classify_member(name):
    return [code for level, code, _ in _file_metadata(name, 0, "").flags
            if level in {"warning", "critical"}]


def file_has_risk_indicators(result):
    return any(level == "critical" or code in {"bad_ext", "file_visibility", "double_ext", "mime_mismatch", "vt_file"}
               or code.startswith("archive_finding_") for level, code, _ in result.flags)


def inspect_file_bytes(result, data):
    # Do not let a native decompressor hold the event loop or crash the bot.
    # The worker does not need bot tokens, database credentials or network keys.
    try:
        completed = subprocess.run([sys.executable, str(Path(__file__).with_name("archive_worker.py")), result.name[:255]],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
            env={"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8"}, check=True)
        raw = json.loads(completed.stdout)
        raw["issues"] = set(raw["issues"])
        raw["finding_codes"] = set(raw["finding_codes"])
        report = archive_scan.Inspection(**raw)
    except (subprocess.SubprocessError, OSError, ValueError, TypeError, KeyError):
        report = archive_scan.Inspection()
        report.issue("scan_limit")
    _apply_inspection(result, report)


def inspect_file_path(result, path, disk_budget):
    # File descriptor input is a private server-generated path, never a user path.
    try:
        completed = subprocess.run([sys.executable, str(Path(__file__).with_name("large_archive_worker.py")), str(path), result.name[:255], str(disk_budget)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=125,
            env={"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8"}, check=True)
        raw=json.loads(completed.stdout)
        raw["issues"]=set(raw["issues"]);raw["finding_codes"]=set(raw["finding_codes"])
        report=archive_scan.Inspection(**raw)
    except (subprocess.SubprocessError,OSError,ValueError,TypeError,KeyError):
        report=archive_scan.Inspection();report.issue("scan_limit")
    _apply_inspection(result,report)


def _apply_inspection(result, report):
    result.inspection = report
    result.flags = [flag for flag in result.flags if flag[1] != "archive"]
    if report.archives:
        result.flags.append(("info", "archive_summary", {"files": report.files, "archives": report.archives, "skipped": report.skipped}))
    for issue in sorted(report.issues):
        result.flags.append(("warning", issue, {}))
    # Aggregate by code. Names are included only in the private detailed report.
    for code in sorted(report.finding_codes):
        severity = "critical" if code in {"test_signature", "double_ext", "archive_path"} else "warning"
        result.flags.append((severity, "archive_finding_" + code, {}))
    if report.finding_count > len(report.findings):
        result.flags.append(("warning", "findings_truncated", {}))


async def check_file(bot, message, vt_key: str = "", *, inspect_content: bool = False) -> FileResult:
    doc = next((getattr(message, field, None) for field in ("document", "video", "audio", "voice", "animation") if getattr(message, field, None)), None)
    if not doc:
        return _finish_file(FileResult(name=""))
    name = str(getattr(doc, "file_name", None) or "unknown")
    advertised_size = getattr(doc, "file_size", 0)
    size = advertised_size if type(advertised_size) is int and advertised_size >= 0 else 0
    mime = str(getattr(doc, "mime_type", "") or "").lower().split(";", 1)[0].strip()
    result = _file_metadata(name, size, mime, has_name=bool(getattr(doc, "file_name", None)))
    if size > MAX_DOWNLOAD:
        result.flags.append(("warning", "too_big", {}))
    elif vt_key or inspect_content:
        # Explicit private checks inspect contents; passive checks stay metadata/hash-only.
        try:
            async with _FILE_GATE:
                with _BoundedBuffer() as buf:
                    await asyncio.wait_for(bot.download(doc.file_id, destination=buf), timeout=FILE_TIMEOUT)
                    data = buf.getvalue()
                    if len(data) > MAX_DOWNLOAD or (advertised_size is not None and size and len(data) != size):
                        raise ValueError("File size differs from limit or metadata")
                    # The Bot API's optional advertised size may be absent.
                    # A completed bounded read is an exact observed size.
                    result.size = len(data)
                    result.sha256 = hashlib.sha256(data).hexdigest()
                    result.downloaded = True
                    if inspect_content:
                        # Shield only the bounded worker; on cancellation hold the gate
                        # until it finishes so repeated cancellations cannot build a queue.
                        task = asyncio.create_task(asyncio.to_thread(inspect_file_bytes, result, data))
                        try:
                            await asyncio.shield(task)
                        except asyncio.CancelledError:
                            await task
                            raise
        except Exception:
            result.flags.append(("warning", "download_fail", {}))
        await _apply_file_hash_reputation(result, vt_key)
    return _finish_file(result)
