"""Private, read-only Premium receipt history. No receipt or account identifiers in output."""
import base64
import hashlib
import hmac
import math
import re
import secrets
import sqlite3
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import consent
import menu_ui
import reviews
import safety_center
import storage

router = Router()
PAGE_SIZE = 6
_QUERY_STEP = 1000
_QUERY_BUDGET = 2_000_000
_CURSOR_KEY = secrets.token_bytes(32)
_CURSOR_RE = re.compile(r"[A-Za-z0-9_-]{27}\Z")

COPY = {
    "ru": {
        "button": "История оплат",
        "title": "Мои оплаты Premium", "unmatched_title": "Несопоставленные квитанции",
        "payments": "Оплаты", "unmatched": "Не сопоставлены", "older": "Старее →",
        "first": "В начало", "refresh": "Обновить", "back": "← Premium",
        "confirmed": "Оплата учтена", "refunded": "Возврат записан", "unknown": "Неясная запись",
        "unmatched_state": "Квитанция не сопоставлена",
        "term": "Срок заказа: {months} мес.", "term_unknown": "Исходный срок неизвестен",
        "legacy": "Старая подписка", "prepaid": "Разовая оплата",
        "amount_unknown": "Сумма неизвестна", "other_currency": "Не Stars (XTR)",
        "date_unknown": "Дата неизвестна", "empty": "В этом журнале пока нет записей.",
        "limited": "Не удалось получить полный срез. Попробуй обновить список.",
        "note": "Только записи оплат этого аккаунта, не бонусы, подарки Premium или выставленные счета. Возврат и начисление записаны ботом; это не подтверждение текущего тарифа.",
        "unmatched_note": "Эти квитанции получены, но не сопоставлены с учтённой оплатой Premium. Они не подтверждают выдачу подписки.",
        "private": "История оплат доступна только в личном чате.",
        "gated": "Прими документы и пройди проверку аккаунта.",
        "stale": "Кнопка устарела. Открой начало истории.",
    },
    "en": {
        "button": "Purchase history",
        "title": "My Premium payments", "unmatched_title": "Unmatched receipts",
        "payments": "Payments", "unmatched": "Unmatched", "older": "Older →",
        "first": "Newest", "refresh": "Refresh", "back": "← Premium",
        "confirmed": "Payment recorded", "refunded": "Refund recorded", "unknown": "Unclear record",
        "unmatched_state": "Receipt not matched",
        "term": "Purchased term: {months} mo.", "term_unknown": "Original term unknown",
        "legacy": "Legacy subscription", "prepaid": "One-time payment",
        "amount_unknown": "Amount unknown", "other_currency": "Not Stars (XTR)",
        "date_unknown": "Date unknown", "empty": "No records in this history.",
        "limited": "Could not retrieve a complete page. Try refreshing.",
        "note": "Only this account’s recorded payments, not bonuses, Premium gifts or issued invoices. Payment and refund states are bot records, not confirmation of current access.",
        "unmatched_note": "These receipts were received but not matched to a recorded Premium payment. They do not confirm a Premium grant.",
        "private": "Payment history is only available in your private chat.",
        "gated": "Accept the documents and complete account verification.",
        "stale": "This button expired. Open the start of your history.",
    },
    "uk": {
        "button": "Історія оплат",
        "title": "Мої оплати Premium", "unmatched_title": "Незіставлені квитанції",
        "payments": "Оплати", "unmatched": "Не зіставлено", "older": "Старіші →",
        "first": "На початок", "refresh": "Оновити", "back": "← Premium",
        "confirmed": "Оплату враховано", "refunded": "Повернення записано", "unknown": "Невизначений запис",
        "unmatched_state": "Квитанцію не зіставлено",
        "term": "Термін замовлення: {months} міс.", "term_unknown": "Початковий термін невідомий",
        "legacy": "Стара підписка", "prepaid": "Разова оплата",
        "amount_unknown": "Сума невідома", "other_currency": "Не Stars (XTR)",
        "date_unknown": "Дата невідома", "empty": "У цьому журналі поки немає записів.",
        "limited": "Не вдалося отримати повну сторінку. Спробуй оновити.",
        "note": "Лише записи оплат цього акаунта, не бонуси, подарунки Premium чи виставлені рахунки. Стани оплати й повернення записані ботом і не підтверджують поточний тариф.",
        "unmatched_note": "Ці квитанції отримано, але не зіставлено з врахованою оплатою Premium. Вони не підтверджують нарахування підписки.",
        "private": "Історія оплат доступна лише в особистому чаті.",
        "gated": "Прийми документи й пройди перевірку акаунта.",
        "stale": "Кнопка застаріла. Відкрий початок історії.",
    },
    "es": {
        "button": "Historial de pagos",
        "title": "Mis pagos de Premium", "unmatched_title": "Recibos sin conciliar",
        "payments": "Pagos", "unmatched": "Sin conciliar", "older": "Anteriores →",
        "first": "Más recientes", "refresh": "Actualizar", "back": "← Premium",
        "confirmed": "Pago registrado", "refunded": "Reembolso registrado", "unknown": "Registro incierto",
        "unmatched_state": "Recibo sin conciliar",
        "term": "Periodo comprado: {months} mes(es)", "term_unknown": "Periodo original desconocido",
        "legacy": "Suscripción anterior", "prepaid": "Pago único",
        "amount_unknown": "Importe desconocido", "other_currency": "No es Stars (XTR)",
        "date_unknown": "Fecha desconocida", "empty": "Aún no hay registros en este historial.",
        "limited": "No se pudo obtener una página completa. Intenta actualizar.",
        "note": "Solo pagos registrados de esta cuenta, no bonificaciones, regalos de Premium ni facturas emitidas. Los estados de pago y reembolso son registros del bot, no confirmación del acceso actual.",
        "unmatched_note": "Estos recibos llegaron, pero no se conciliaron con un pago registrado de Premium. No confirman la concesión de Premium.",
        "private": "El historial de pagos solo está disponible en tu chat privado.",
        "gated": "Acepta los documentos y completa la verificación de la cuenta.",
        "stale": "Este botón ha caducado. Abre el inicio del historial.",
    },
}


def _copy(lang: str) -> dict:
    return COPY.get(lang, COPY["en"])


def receipt_button(lang: str) -> str:
    return _copy(lang)["button"]


def _valid_uid(value) -> bool:
    return type(value) is int and 0 < value < 2**52


def _cursor(uid: int, mode: str, record: int) -> str:
    payload = record.to_bytes(8, "big")
    message = b"premium-history:" + mode.encode("ascii") + uid.to_bytes(8, "big") + payload
    tag = hmac.new(_CURSOR_KEY, message, hashlib.sha256).digest()[:12]
    return base64.urlsafe_b64encode(payload + tag).rstrip(b"=").decode("ascii")


def _decode_cursor(uid: int, mode: str, token: str | None) -> int | None:
    if token is None:
        return None
    if not isinstance(token, str) or not _CURSOR_RE.fullmatch(token):
        raise ValueError("Invalid history cursor")
    raw = base64.urlsafe_b64decode(token + "=")
    if len(raw) != 20:
        raise ValueError("Invalid history cursor")
    record = int.from_bytes(raw[:8], "big")
    if not 0 < record < 2**63 or not hmac.compare_digest(token, _cursor(uid, mode, record)):
        raise ValueError("Invalid history cursor")
    return record


async def _eligible(uid: int) -> bool:
    verified, _ = await storage.get_user(uid)
    return bool(verified and await consent.has_accepted(uid))


def _utc(value) -> str | None:
    if type(value) in (float, int) and math.isfinite(value):
        try:
            return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, OverflowError, OSError):
            pass
    return None


async def own_receipts(uid: int, before: str | None = None, *, unmatched: bool = False) -> dict:
    """Trusted actor's own bounded page; callers must derive uid from authenticated actor.

    Cursor is signed for this actor and journal, not a publicly actionable payment ID.
    No invoice, receipt charge, Telegram account ID or raw provider payload is projected.
    """
    if not _valid_uid(uid) or type(unmatched) is not bool:
        raise PermissionError("Verified private account required")
    mode = "u" if unmatched else "p"
    anchor = _decode_cursor(uid, mode, before)
    if not await _eligible(uid):
        raise PermissionError("Verified private account with current consent required")
    seek = " AND p.rowid<?" if anchor is not None else ""
    params = (uid, anchor) if anchor is not None else (uid,)
    if unmatched:
        query = ("SELECT p.rowid,p.created,p.stars,p.currency='XTR','unmatched',NULL,NULL "
                 "FROM premium_unverified_payments p WHERE p.user_id=? AND p.rowid>0 "
                 "AND NOT EXISTS (SELECT 1 FROM payments applied "
                 "WHERE applied.charge_id=p.charge_id AND applied.user_id=p.user_id)")
    else:
        confirmed = f"({reviews._PAID_WHERE} AND typeof(p.stars)='integer')"
        query = (f"SELECT p.rowid,p.created,p.stars,1, "
                 f"CASE WHEN p.refunded=1 THEN 'refunded' WHEN {confirmed} THEN 'confirmed' ELSE 'unknown' END, "
                 "p.kind, CASE WHEN p.kind='prepaid' AND q.months IN (1,3,12,24) "
                 "AND typeof(q.months)='integer' AND substr(p.invoice_payload,1,3)='p1:' "
                 "AND typeof(q.created) IN ('integer','real') AND q.created<=p.created THEN q.months END "
                 "FROM payments p LEFT JOIN premium_invoices q ON q.payload=p.invoice_payload "
                 "AND q.user_id=p.user_id AND q.stars=p.stars "
                 "WHERE p.user_id=? AND p.rowid>0")
    async with storage._db() as db:
        remaining = _QUERY_BUDGET

        def progress():
            nonlocal remaining
            remaining -= _QUERY_STEP
            return remaining <= 0

        await db.set_progress_handler(progress, _QUERY_STEP)
        complete = True
        rows = []
        try:
            async with db.execute(query + seek + " ORDER BY p.rowid DESC LIMIT ?", (*params, PAGE_SIZE + 1)) as cur:
                rows = await cur.fetchall()
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT or remaining > 0:
                raise
            complete = False
        finally:
            await db.set_progress_handler(None, 0)
    if not await _eligible(uid):
        raise PermissionError("Account access changed")
    page = []
    for _, created, stars, xtr, state, kind, months in rows[:PAGE_SIZE]:
        amount = stars if xtr and type(stars) is int and stars >= 0 else None
        established_term = (months if kind == "prepaid" and state in ("confirmed", "refunded")
                            and amount is not None and amount > 0 and months in (1, 3, 12, 24) else None)
        page.append({"created_utc": _utc(created), "stars": amount, "is_xtr": bool(xtr),
                     "status": state, "kind": kind if kind in ("legacy", "prepaid") else None,
                     "term_months": established_term})
    next_cursor = _cursor(uid, mode, rows[PAGE_SIZE-1][0]) if len(rows) > PAGE_SIZE else None
    return {"view": "unmatched" if unmatched else "payments", "items": page, "next": next_cursor, "complete": complete}


def _format(data: dict, lang: str) -> str:
    t = _copy(lang)
    unmatched = data["view"] == "unmatched"
    lines = [f"<b>{t['unmatched_title' if unmatched else 'title']}</b>", ""]
    if not data["complete"]:
        lines.append(t["limited"])
    elif not data["items"]:
        lines.append(t["empty"])
    for item in data["items"]:
        status = t["unmatched_state"] if item["status"] == "unmatched" else t[item["status"]]
        amount = (t["other_currency"] if not item["is_xtr"] else
                  t["amount_unknown"] if item["stars"] is None else f"{item['stars']} ⭐")
        when = item["created_utc"]
        date = when.replace("T", " ").replace("Z", " UTC") if when else t["date_unknown"]
        lines.extend([f"<b>{amount}</b> · {status}", date])
        if item["kind"]:
            term = t["term"].format(months=item["term_months"]) if item["term_months"] is not None else t["term_unknown"]
            lines.append(f"{t[item['kind']]} · {term}")
        lines.append("")
    lines.append(t["unmatched_note" if unmatched else "note"])
    return "\n".join(lines)


def _markup(data: dict, lang: str, before: str | None) -> InlineKeyboardMarkup:
    t = _copy(lang)
    unmatched = data["view"] == "unmatched"
    mode = "u" if unmatched else "p"
    first = "receipts:unmatched" if unmatched else "receipts:home"
    rows = [[InlineKeyboardButton(text=("✓ " if not unmatched else "")+t["payments"], callback_data="receipts:home"),
             InlineKeyboardButton(text=("✓ " if unmatched else "")+t["unmatched"], callback_data="receipts:unmatched")]]
    if data["next"]:
        rows.append([InlineKeyboardButton(text=t["older"], callback_data=f"receipts:{mode}:{data['next']}")])
    rows.append([InlineKeyboardButton(text=t["first"] if before else t["refresh"], callback_data=first),
                 InlineKeyboardButton(text=t["back"], callback_data="premium")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.in_({"receipts:home", "receipts:unmatched"}))
@router.callback_query(F.data.regexp(r"^receipts:[pu]:[A-Za-z0-9_-]{27}$"))
async def show(call: CallbackQuery, lang: str = "en") -> None:
    t = _copy(lang)
    if not isinstance(call.message, Message) or not safety_center.owns_private(call.message, call.from_user):
        await call.answer(t["private"], show_alert=True)
        return
    uid = call.from_user.id
    action = call.data or ""
    if action in ("receipts:home", "receipts:unmatched"):
        unmatched, before = action == "receipts:unmatched", None
    else:
        parts = action.split(":")
        if len(parts) != 3 or parts[1] not in ("p", "u"):
            await call.answer(t["stale"], show_alert=True)
            return
        unmatched, before = parts[1] == "u", parts[2]
    try:
        page = await own_receipts(uid, before, unmatched=unmatched)
    except PermissionError:
        await call.answer(t["gated"], show_alert=True)
        return
    except ValueError:
        await call.answer(t["stale"], show_alert=True)
        return
    await call.answer()
    await menu_ui.answer(call.message, _format(page, lang), reply_markup=_markup(page, lang, before))
