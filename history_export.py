"""Private, read-only export of a user's own recent AntiScam check history.

No network lookup, temporary disk file, raw message text, payment data, or user ID
is included in the exported document. Old records have no stored source type,
so ambiguous targets are conservatively omitted and old addresses are reduced
to host names instead of preserving paths, parameters or credentials.
"""
from datetime import date, datetime, timedelta, timezone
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
REPORT_CALLBACK = "history:report"
SUMMARY_CALLBACK = "history:summary"
ACTIVITY_CALLBACKS = ("history:activity:7", "history:activity:30")
ACTIVITY_CALLBACK = ACTIVITY_CALLBACKS[0]
ACTIVITY_EXPORT_CALLBACKS = ("history:activity-export:7", "history:activity-export:30")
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


_REPORT_COPY = {
    "ru": {
        "report": "Отчёт TXT", "summary": "Без имён",
        "title": "Журнал проверок", "summary_title": "Сводка проверок",
        "scope": "Учтено записей: {count} (из последних {limit} сохранённых).",
        "recent": "Записи · сначала новые · время UTC",
        "empty": "В истории пока нет проверок.",
        "caution": "Результат относится к моменту проверки. Отсутствие явных угроз не гарантирует безопасность; «Нет данных» означает, что вывод сделать нельзя.",
        "detail_note": "Для личного просмотра: в файле могут быть имена файлов и домены. В адресах и неоднозначных именах точки заменены на [.].",
        "summary_note": "Только количество результатов. Без имён файлов, адресов, дат и идентификатора аккаунта.",
    },
    "en": {
        "report": "TXT report", "summary": "Counts only",
        "title": "Check log", "summary_title": "Check summary",
        "scope": "Records included: {count} (up to the latest {limit} saved).",
        "recent": "Records · newest first · UTC",
        "empty": "No checks in your history yet.",
        "caution": "Each result reflects the time of the check. No obvious threats does not guarantee safety; “No data” means there is not enough information to tell.",
        "detail_note": "For personal use: this file may contain file names and domains. Dots in addresses and ambiguous names appear as [.].",
        "summary_note": "Counts only. No file names, addresses, dates or account ID.",
    },
    "uk": {
        "report": "Звіт TXT", "summary": "Без назв",
        "title": "Журнал перевірок", "summary_title": "Підсумок перевірок",
        "scope": "Враховано записів: {count} (з останніх {limit} збережених).",
        "recent": "Записи · спочатку нові · час UTC",
        "empty": "В історії поки немає перевірок.",
        "caution": "Результат стосується моменту перевірки. Відсутність явних загроз не гарантує безпеки; «Немає даних» означає, що висновок зробити неможливо.",
        "detail_note": "Для особистого перегляду: файл може містити назви файлів і домени. В адресах і неоднозначних назвах крапки замінено на [.].",
        "summary_note": "Лише кількість результатів. Без назв файлів, адрес, дат та ідентифікатора облікового запису.",
    },
    "es": {
        "report": "Informe TXT", "summary": "Solo totales",
        "title": "Historial de comprobaciones", "summary_title": "Resumen de comprobaciones",
        "scope": "Registros incluidos: {count} (hasta los últimos {limit} guardados).",
        "recent": "Registros · más recientes primero · hora UTC",
        "empty": "Aún no hay comprobaciones en el historial.",
        "caution": "Cada resultado corresponde al momento de la comprobación. La ausencia de amenazas evidentes no garantiza la seguridad; «Sin datos» significa que no hay información para determinarlo.",
        "detail_note": "Para uso personal: puede haber nombres de archivo y dominios. Los puntos en direcciones y nombres ambiguos se muestran como [.].",
        "summary_note": "Solo cantidades. Sin nombres de archivo, direcciones, fechas ni identificador de cuenta.",
    },
}


_ACTIVITY_COPY = {
    "ru": {
        "title": "Моя активность", "7": "7 дней", "30": "30 дней",
        "download": "Скачать сводку за период", "period_title": "Сводка за период",
        "daily_title": "По дням · UTC",
        "period_privacy": "Только даты и количества. Без имён файлов, адресов и идентификатора аккаунта. Очистка истории не удаляет отправленный или сохранённый файл.",
        "records": "Сохранённые записи за период", "outcomes": "Результаты",
        "kinds": "По типам", "link": "Ссылки", "file": "Файлы", "qr": "QR",
        "unknown": "Не определено", "kind_note": "Если тип не сохранён, он не угадывается по имени или адресу.",
        "recent": "Последние 7 календарных дней", "older": "Предыдущие 23 дня",
        "empty": "За выбранный период нет сохранённых записей.",
        "note": "Учтены только сохранённые записи (до {limit}), а не все проверки. Записи без достоверной даты не учтены. Очистка истории удаляет исходные записи.",
        "caution": "Отсутствие явных угроз не гарантирует безопасность.",
    },
    "en": {
        "title": "My activity", "7": "7 days", "30": "30 days",
        "download": "Download period summary", "period_title": "Period summary",
        "daily_title": "Daily counts · UTC",
        "period_privacy": "Dates and counts only. No file names, addresses or account ID. Clearing history does not remove a sent or downloaded file.",
        "records": "Saved records in this period", "outcomes": "Results",
        "kinds": "By type", "link": "Links", "file": "Files", "qr": "QR",
        "unknown": "Not recorded", "kind_note": "Unrecorded types are not inferred from names or addresses.",
        "recent": "Last 7 calendar days", "older": "Previous 23 days",
        "empty": "No saved records in the selected period.",
        "note": "Only your latest {limit} saved records can count, not all checks. Records without a valid date are excluded. Clearing history removes the source records.",
        "caution": "No obvious threats does not guarantee safety.",
    },
    "uk": {
        "title": "Моя активність", "7": "7 днів", "30": "30 днів",
        "download": "Завантажити підсумок за період", "period_title": "Підсумок за період",
        "daily_title": "За днями · UTC",
        "period_privacy": "Лише дати й кількість. Без назв файлів, адрес та ідентифікатора облікового запису. Очищення історії не видаляє надісланий або збережений файл.",
        "records": "Збережені записи за період", "outcomes": "Результати",
        "kinds": "За типами", "link": "Посилання", "file": "Файли", "qr": "QR",
        "unknown": "Не визначено", "kind_note": "Якщо тип не збережено, його не вгадують за назвою чи адресою.",
        "recent": "Останні 7 календарних днів", "older": "Попередні 23 дні",
        "empty": "За вибраний період немає збережених записів.",
        "note": "Враховано лише збережені записи (до {limit}), а не всі перевірки. Записи без достовірної дати не враховані. Очищення історії видаляє вихідні записи.",
        "caution": "Відсутність явних загроз не гарантує безпеки.",
    },
    "es": {
        "title": "Mi actividad", "7": "7 días", "30": "30 días",
        "download": "Descargar resumen del periodo", "period_title": "Resumen del periodo",
        "daily_title": "Registros por día · UTC",
        "period_privacy": "Solo fechas y cantidades. Sin nombres de archivo, direcciones ni identificador de cuenta. Borrar el historial no elimina archivos enviados o guardados.",
        "records": "Registros guardados en el periodo", "outcomes": "Resultados",
        "kinds": "Por tipo", "link": "Enlaces", "file": "Archivos", "qr": "QR",
        "unknown": "Sin tipo", "kind_note": "Los tipos no guardados no se deducen del nombre ni de la dirección.",
        "recent": "Últimos 7 días naturales", "older": "23 días anteriores",
        "empty": "No hay registros guardados en el periodo seleccionado.",
        "note": "Solo se incluyen hasta {limit} registros guardados, no todas las comprobaciones. Se excluyen los registros sin fecha válida. Borrar el historial elimina los registros de origen.",
        "caution": "La ausencia de amenazas evidentes no garantiza la seguridad.",
    },
}


def report_button(lang: str) -> str:
    return _REPORT_COPY.get(lang, _REPORT_COPY["en"])["report"]


def activity_button(lang: str) -> str:
    return _ACTIVITY_COPY.get(lang, _ACTIVITY_COPY["en"])["title"]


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


def _snapshot(rows, lang: str, now: float | None = None) -> dict:
    """Private formats share one bounded, redacted projection of database rows."""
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
    return {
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


def make_export(rows, lang: str, now: float | None = None) -> tuple[bytes, int, int]:
    """Keep the original machine-readable export and its schema intact."""
    payload = _snapshot(rows, lang, now)
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    return encoded, payload["record_count"], payload["redacted_targets"]


def _summary_lines(counts: dict, lang: str) -> list[str]:
    c, labels = _REPORT_COPY[lang], safety_center.COPY[lang]["export_verdicts"]
    lines = [c["scope"].format(count=sum(counts.values()), limit=storage.HISTORY_LIMIT)]
    if not any(counts.values()):
        lines += ["", c["empty"]]
    return lines + [""] + [f"{labels[v]}: {counts.get(v, 0)}" for v in ("danger", "warning", "safe", "unknown")]


def make_report(rows, lang: str) -> bytes:
    snap = _snapshot(rows, lang)
    c = _REPORT_COPY[lang]
    lines = ["AntiScam | " + c["title"], "", *_summary_lines(snap["summary"], lang)]
    if snap["checks"]:
        lines += ["", c["recent"]]
    for row in snap["checks"]:
        target, kind = row["target"], row["target_kind"]
        if target is None:
            target = snap["target_kind_labels"][kind]
        elif kind in ("host", "host_or_file"):
            target = target.replace(".", "[.]").replace(":", "[:]")
        stamp = row["checked_at_utc"]
        stamp = stamp.replace("T", " ").removesuffix("Z") if stamp else "—"
        lines += [f"{stamp}  |  {snap['verdict_labels'][row['verdict']]}  |  {target}"]
    return ("\n".join([*lines, "", c["caution"], c["detail_note"]]) + "\n").encode("utf-8")


def make_summary(counts: dict, lang: str) -> bytes:
    c = _REPORT_COPY[lang]
    return ("\n".join(["AntiScam | " + c["summary_title"], "", *_summary_lines(counts, lang),
                       "", c["caution"], c["summary_note"]]) + "\n").encode("utf-8")


def _activity_caption(data: dict, lang: str) -> str:
    c, labels = _ACTIVITY_COPY[lang], safety_center.COPY[lang]["export_verdicts"]
    total = sum(data["totals"].values())
    lines = [f"<b>{c['title']}</b>",
             f"{data['start']} — {data['end']} · UTC", "",
             f"{c['records']}: <b>{total}</b>"]
    if not total:
        lines += [c["empty"]]
    lines += ["", f"<b>{c['outcomes']}</b>"]
    lines += [f"{labels[v]}: <b>{data['totals'][v]}</b>"
              for v in ("danger", "warning", "safe", "unknown")]
    kinds = data.get("kind_totals")
    if kinds is not None:
        lines += ["", f"<b>{c['kinds']}</b>",
                  f"{c['link']}: {kinds['link']} · {c['file']}: {kinds['file']}",
                  f"{c['qr']}: {kinds['qr']} · {c['unknown']}: {kinds['unknown']}"]
        if kinds["unknown"]:
            lines += [c["kind_note"]]
    recent = list(data["daily"].items())[-7:]
    peak = max((count for _, count in recent), default=0)
    lines += ["", f"<b>{c['recent']}</b>"]
    for day, count in reversed(recent):
        # A compact eight-unit relative bar, with exact counts beside it.
        bar = "━" * max(1, round(8 * count / peak)) if count else "·"
        lines += [f"<code>{day[8:10]}.{day[5:7]} {count:3} {bar}</code>"]
    if data["days"] == 30:
        lines += [f"{c['older']}: {total - sum(count for _, count in recent)}"]
    lines += ["", c["note"].format(limit=storage.HISTORY_LIMIT), c["caution"]]
    return "\n".join(lines)


def make_activity_export(data: dict, lang: str) -> bytes:
    """A date-and-count-only TXT file, derived from one retained activity snapshot."""
    lang = lang if lang in _ACTIVITY_COPY else "en"
    c, labels = _ACTIVITY_COPY[lang], safety_center.COPY[lang]["export_verdicts"]
    days = data["days"]
    if type(days) is not int or days not in (7, 30):
        raise ValueError("Activity period must be 7 or 30 calendar days")
    start = date.fromisoformat(data["start"])
    dates = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    if dates[-1] != data["end"]:
        raise ValueError("Activity dates do not match the selected period")
    # Read only the explicit verdict/type/day buckets. Extra keys are never
    # copied from the data object, and arbitrary date labels cannot enter TXT.
    verdicts = {v: data["totals"][v] for v in VERDICTS}
    kinds = {k: data["kind_totals"][k] for k in (*storage.CHECK_KINDS, "unknown")}
    daily = {day: data["daily"][day] for day in dates}
    counts = [*verdicts.values(), *kinds.values(), *daily.values()]
    if any(type(n) is not int or not 0 <= n <= storage.HISTORY_LIMIT for n in counts):
        raise ValueError("Invalid activity aggregate count")
    total = sum(verdicts.values())
    if not (total <= storage.HISTORY_LIMIT and total == sum(kinds.values()) == sum(daily.values())):
        raise ValueError("Activity aggregate totals disagree")

    lines = ["AntiScam | " + c["period_title"],
             f"{c[str(days)]} · {dates[0]} — {dates[-1]} · UTC", "",
             f"{c['records']}: {total}"]
    if not total:
        lines += [c["empty"]]
    lines += ["", c["outcomes"]]
    lines += [f"{labels[v]}: {verdicts[v]}" for v in ("danger", "warning", "safe", "unknown")]
    lines += ["", c["kinds"]]
    lines += [f"{c[k]}: {kinds[k]}" for k in (*storage.CHECK_KINDS, "unknown")]
    if kinds["unknown"]:
        lines += [c["kind_note"]]
    lines += ["", c["daily_title"], *(f"{day}: {count}" for day, count in daily.items()),
              "", c["note"].format(limit=storage.HISTORY_LIMIT), c["caution"], c["period_privacy"]]
    return ("\n".join(lines) + "\n").encode("utf-8")


async def activity_screen(uid: int, lang: str, callback: str) -> tuple:
    """Render an actor's activity for main's guarded, private history handler."""
    days = dict(zip(ACTIVITY_CALLBACKS, (7, 30)))[callback]
    lang = lang if lang in _ACTIVITY_COPY else "en"
    data = await storage.history_activity(uid, days)
    c = _ACTIVITY_COPY[lang]
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=("● " if n == days else "") + c[str(n)], callback_data=action)
         for action, n in zip(ACTIVITY_CALLBACKS, (7, 30))],
        [InlineKeyboardButton(text=c["download"], callback_data=ACTIVITY_EXPORT_CALLBACKS[0 if days == 7 else 1])],
        [InlineKeyboardButton(text="← " + TEXTS[lang]["btn_history"], callback_data="history")],
    ])
    return "history", _activity_caption(data, lang), markup


@router.callback_query(F.data.in_({EXPORT_CALLBACK, REPORT_CALLBACK, SUMMARY_CALLBACK, *ACTIVITY_EXPORT_CALLBACKS}))
async def on_export(call: CallbackQuery, lang: str) -> None:
    lang = lang if lang in _REPORT_COPY else "en"
    c, t, report = safety_center.COPY[lang], TEXTS[lang], _REPORT_COPY[lang]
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
    if call.data in ACTIVITY_EXPORT_CALLBACKS:
        days = 7 if call.data == ACTIVITY_EXPORT_CALLBACKS[0] else 30
        data = await storage.history_activity(uid, days)
        document = BufferedInputFile(make_activity_export(data, lang), filename=f"antiscam-activity-{days}d.txt")
        activity = _ACTIVITY_COPY[lang]
        caption = (f"<b>{activity['period_title']}</b>\n"
                   f"{data['start']} — {data['end']} · UTC\n"
                   f"{activity['records']}: {sum(data['totals'].values())}\n\n"
                   f"{activity['period_privacy']}\n{activity['note'].format(limit=storage.HISTORY_LIMIT)}")
        # Send a separate document. The activity screen stays available for
        # switching periods, and navigation cannot replace the saved file.
        await call.message.answer_document(document=document, caption=caption)
        return
    if call.data == SUMMARY_CALLBACK:
        # A summary never queries target names or timestamps, even temporarily.
        counts = await storage.history_verdict_counts(uid)
        document = BufferedInputFile(make_summary(counts, lang), filename="antiscam-summary.txt")
        caption = f"<b>{report['summary_title']}</b>\n\n{report['summary_note']}"
    else:
        _, rows = await storage.history(uid, limit=storage.HISTORY_LIMIT)
        if call.data == REPORT_CALLBACK:
            document = BufferedInputFile(make_report(rows, lang), filename="antiscam-history.txt")
            caption = f"<b>{report['title']}</b>\n\n{report['detail_note']}"
        else:
            payload, count, redacted = make_export(rows, lang)
            document = BufferedInputFile(payload, filename="antiscam-history.json")
            caption = c["export_caption"].format(count=count, redacted=redacted)
    formats = ((REPORT_CALLBACK, report["report"]), (SUMMARY_CALLBACK, report["summary"]),
               (EXPORT_CALLBACK, c["btn_history_export"]))
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=action) for action, label in formats if action != call.data],
        [InlineKeyboardButton(text=c["btn_privacy"], callback_data="screen:privacy"),
         InlineKeyboardButton(text=t["btn_menu"], callback_data="screen:menu")],
    ])
    await call.message.answer_document(document=document, caption=caption, reply_markup=markup)
