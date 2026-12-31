"""Short-lived private handoff from a bot file report to the Mini App.

Only bounded metadata and existing hash reputation are retained in memory;
never store Telegram file_id, original bytes or a token in SQLite.
"""
from collections import OrderedDict
from dataclasses import dataclass
import hmac
import re
import secrets
import time
import unicodedata

import checker
from texts import TEXTS

TTL = 30 * 60
MAX_CONTEXTS = 1024
MAX_PER_USER = 20
TOKEN = re.compile(r"[A-Za-z0-9_-]{22}\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
LABELS = {
    "ru": ("Просканировать подробно", "Размер", "Тип"),
    "en": ("Detailed scan", "Size", "Type"),
    "uk": ("Просканувати докладно", "Розмір", "Тип"),
    "es": ("Análisis detallado", "Tamaño", "Tipo"),
}


def clean_name(value: str) -> str:
    name = str(value or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in name if not unicodedata.category(c).startswith("C")).strip()[:255]


def clean_mime(value: str) -> str:
    mime = str(value or "").lower()[:100]
    return mime if re.fullmatch(r"[a-z0-9.+_-]+/[a-z0-9.+_-]+", mime) else "application/octet-stream"


def flag_texts(result: checker.FileResult, lang: str) -> list:
    labels = TEXTS[lang]["file_flags"]
    out = []
    for level, code, params in result.flags[:24]:
        try:
            title = labels.get(code, code).format(**params)
        except (ValueError, KeyError):
            title = labels.get(code, code)
        out.append({"level": level, "text": title[:350]})
    return out


def describe(result: checker.FileResult, lang: str) -> dict:
    stats = result.vt_stats or {}
    counts = {key: value for key in ("malicious", "suspicious", "phishing", "harmless", "undetected", "timeout")
              if type(value := stats.get(key)) is int and 0 <= value <= 100000}
    digest = result.sha256 if isinstance(result.sha256, str) and SHA256.fullmatch(result.sha256) else None
    scan = result.inspection
    labels = TEXTS[lang]["file_flags"]
    scan_scope = ("content_complete" if scan.complete else "content_partial") if scan is not None else ("hash_metadata" if digest else "metadata")
    inspection = None if scan is None else {
        "complete": scan.complete, "files": scan.files, "entries": scan.entries,
        "archives": scan.archives, "expanded": scan.expanded, "skipped": scan.skipped,
        "finding_count": scan.finding_count,
        "reviewed_count": len(scan.reviewed), "reviewed_truncated": scan.files > len(scan.reviewed),
        "findings_truncated": scan.finding_count > len(scan.findings),
        "issues": [{"code": code, "text": labels.get(code, labels["incomplete_title"])} for code in sorted(scan.issues)[:24]],
        "reviewed": [{"name": "".join(c for c in path if not unicodedata.category(c).startswith("C"))[:200], "size": size} for path, size in scan.reviewed],
        "findings": [{"name": "".join(c for c in path if not unicodedata.category(c).startswith("C"))[:200],
                      "text": TEXTS[lang]["file_flags"].get("archive_finding_" + code, code)}
                     for code, path in scan.findings],
    }
    return {"inspection": inspection, "scope": scan_scope, "risk_indicators": checker.file_has_risk_indicators(result), "name": clean_name(result.name) or "file", "size": max(0, result.size), "mime": clean_mime(result.mime),
            "extension": str(result.ext)[:24], "sha256": digest, "reputation": counts or None,
            "flags": flag_texts(result, lang), "requires_selection": digest is None}


@dataclass
class Context:
    owner: int
    expires: float
    result: checker.FileResult
    claimed: bool = False


class Contexts:
    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.rows = OrderedDict()

    def put(self, uid: int, result: checker.FileResult) -> str:
        # All values are checked/limited again for rendering and comparison.
        now = self.clock()
        for key in list(self.rows):
            if self.rows[key].expires <= now:
                self.rows.pop(key)
        owned = [key for key, context in self.rows.items() if context.owner == uid]
        for key in owned[:max(0, len(owned) - MAX_PER_USER + 1)]:
            self.rows.pop(key, None)
        while len(self.rows) >= MAX_CONTEXTS:
            self.rows.popitem(last=False)
        token = secrets.token_urlsafe(16)
        # Snapshot already returned by the checker, no file object or download identifier.
        self.rows[token] = Context(uid, now + TTL, result)
        return token

    def get(self, uid: int, token: str) -> Context | None:
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            return None
        context = self.rows.get(token)
        if not context:
            return None
        if context.expires <= self.clock():
            self.rows.pop(token, None)
            return None
        return context if context.owner == uid else None


contexts = Contexts()


def matches(context: Context, name: str, size: int, digest: str) -> bool:
    old = context.result
    if old.size > 0 and size != old.size:
        return False
    known_name = clean_name(old.name)
    if known_name and known_name != "unknown" and clean_name(name) != known_name:
        return False
    return not old.sha256 or hmac.compare_digest(old.sha256, digest)
