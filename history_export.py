"""Private, read-only export of a user's own recent AntiScam check history.

No network lookup, temporary disk file, raw message text, payment data, or user ID
is included in the exported document. Old records have no stored source type,
so ambiguous targets are conservatively omitted and old addresses are reduced
to host names instead of preserving paths, parameters or credentials.
"""
from datetime import datetime, timezone
from ipaddress import ip_address
from itertools import islice
import json
import math
import re
import time
import unicodedata
from urllib.parse import urlsplit

from aiogram import F, Router
from aiogram.types import CallbackQuery, BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

import storage
import safety_center
from checker import DANGEROUS_EXTS, ARCHIVE_EXTS, MEDIA_EXTS, DOC_EXTS, ACTIVE_DOC_EXTS
from texts import TEXTS

router = Router()
EXPORT_CALLBACK = "history:export"
MAX_TARGET_LENGTH = 100
VERDICTS = ("safe", "warning", "danger", "unknown")
FILE_EXTENSIONS = DANGEROUS_EXTS | ARCHIVE_EXTS | MEDIA_EXTS | DOC_EXTS | ACTIVE_DOC_EXTS
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z", re.I)
_HTTP = re.compile(r"^https?://", re.I)
_HIDDEN = frozenset("\u00ad\u034f\u061c\u180e\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\u2066\u2067\u2068\u2069\ufeff")
_MARKERS = {
    "QR": "qr",
    "QR tg://login": "qr_login",
    "unknown": "unavailable",
    **{t["d_unknown"]: "unavailable" for t in TEXTS.values()},
    **{t["scam_title"]: "message_indicator" for t in TEXTS.values()},
}


def _visible(value: str) -> bool:
    return not any(c in _HIDDEN or unicodedata.category(c).startswith("C")
                   or (c.isspace() and c != " ") for c in value)


def _host(value: str) -> str | None:
    if not value or not _visible(value) or "%" in value or any(c.isspace() for c in value):
        return None
    try:
        # Keep actual public or private IP literals as identifiers, never as URL paths.
        return str(ip_address(value))
    except ValueError:
        pass
    if any(c in value for c in "@/\\?#:%[]") or any(c in value for c in "\u3002\uff0e\uff61"):
        return None
    try:
        ascii_host = value.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    labels = ascii_host.split(".")
    if len(ascii_host) > MAX_TARGET_LENGTH or len(labels) < 2:
        return None
    if not all(_DNS_LABEL.fullmatch(label) for label in labels) or not any(c.isalpha() for c in labels[-1]):
        return None
    return ascii_host


def _legacy_host(value: str) -> str | None:
    # Only an explicit HTTP(S) URL can be recognised as an old URL record.
    # A dotted prefix followed by slash/query may be a path or a private label,
    # so it is safer to omit bare path-like records rather than guess.
    if not _HTTP.match(value) or "\\" in value or any(c.isspace() for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or "%" in parsed.netloc:
            return None
        parsed.port  # force port syntax validation
        return _host(parsed.hostname or "")
    except (ValueError, UnicodeError):
        return None


def _file_name(value: str) -> str | None:
    # Metadata from older versions could contain an entire path or arbitrary text.
    # Export an unambiguous printable basename with a recognised suffix only.
    if unicodedata.normalize("NFKC", value) != value:
        return None
    if not value[0].isalnum() or not all(c.isalnum() or c in " _-.()[]" or
                                       unicodedata.category(c).startswith("M") for c in value):
        return None
    suffix = "." + value.rsplit(".", 1)[-1].lower() if "." in value else ""
    return value if suffix in FILE_EXTENSIONS else None


def sanitize_target(target) -> tuple[str | None, str]:
    """Return a limited name and kind, or None without echoing dubious old data."""
    if not isinstance(target, str) or not 0 < len(target) <= MAX_TARGET_LENGTH:
        return None, "redacted"
    if target in _MARKERS:
        return None, _MARKERS[target]
    if target != target.strip() or not _visible(target):
        return None, "redacted"
    if _HTTP.match(target):
        host = _legacy_host(target)
        return (host, "host") if host else (None, "redacted")
    host = _host(target)
    filename = _file_name(target)
    if host and filename:
        return target, "host_or_file"
    if host:
        return host, "host"
    if filename:
        return filename, "file"
    return None, "redacted"


def _utc(value) -> str | None:
    if type(value) not in (int, float):
        return None
    try:
        if not math.isfinite(value):
            return None
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (OverflowError, OSError, TypeError, ValueError):
        return None


def display_target(target, lang: str) -> str:
    """The chat view uses the same sanitisation as export and bounded, localised labels."""
    value, kind = sanitize_target(target)
    label = value if value is not None else safety_center.COPY[lang]["history_target_labels"][kind]
    if len(label.encode("utf-16-le")) // 2 <= 60:
        return label
    units, characters = 0, []
    for char in label:
        size = 2 if ord(char) > 0xffff else 1
        if units + size > 59:
            break
        characters.append(char)
        units += size
    return "".join(characters) + "…"


def display_date(created) -> str:
    timestamp = _utc(created)
    return f"{timestamp[8:10]}.{timestamp[5:7]}" if timestamp else "—"


def make_export(rows, lang: str, now: float | None = None) -> tuple[bytes, int, int]:
    """Bounded UTF-8 JSON bytes from the already authorised history rows."""
    labels = safety_center.COPY[lang]["export_verdicts"]
    records = []
    summary = dict.fromkeys(VERDICTS, 0)
    redacted = 0
    for row in islice(rows, storage.HISTORY_LIMIT):
        if not isinstance(row, (tuple, list)) or len(row) != 3:
            continue
        target, verdict, created = row
        target, kind = sanitize_target(target)
        verdict = verdict if isinstance(verdict, str) and verdict in VERDICTS else "unknown"
        summary[verdict] += 1
        redacted += kind == "redacted"
        records.append({
            "checked_at_utc": _utc(created),
            "verdict": verdict,
            "target": target,
            "target_kind": kind,
        })
    payload = {
        "format": "antiscam_check_history",
        "version": 1,
        "exported_at_utc": _utc(time.time() if now is None else now),
        "record_count": len(records),
        "redacted_targets": redacted,
        "verdict_labels": labels,
        "target_kind_labels": safety_center.COPY[lang]["history_target_labels"],
        "summary": summary,
        "checks": records,
    }
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    return encoded, len(records), redacted


@router.callback_query(F.data == EXPORT_CALLBACK)
async def on_export(call: CallbackQuery, lang: str) -> None:
    c, t = safety_center.COPY.get(lang, safety_center.COPY["en"]), TEXTS.get(lang, TEXTS["en"])
    if (not safety_center.owns_private(call.message, call.from_user)
            or not callable(getattr(call.message, "answer_document", None))):
        await call.answer(c["private_only"], show_alert=True)
        return
    uid = call.from_user.id
    if uid >= 2**52:
        await call.answer(c["private_only"], show_alert=True)
        return
    verified, _ = await storage.get_user(uid)
    if not verified:
        await call.answer(c["export_verify"], show_alert=True)
        return
    safety_center.sessions.cancel_text(uid)
    await call.answer()
    _, rows = await storage.history(uid, limit=storage.HISTORY_LIMIT)
    payload, count, redacted = make_export(rows, lang if lang in safety_center.COPY else "en")
    document = BufferedInputFile(payload, filename="antiscam-history.json")
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=c["btn_privacy"], callback_data="screen:privacy")],
        [InlineKeyboardButton(text=t["btn_menu"], callback_data="screen:menu")],
    ])
    await call.message.answer_document(
        document=document,
        caption=c["export_caption"].format(count=count, redacted=redacted),
        reply_markup=markup,
    )
