"""Private, consent-based support inbox and replies; no ordinary chat content is stored."""
import logging
import sqlite3
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import billing
import storage

router = Router()
logger = logging.getLogger(__name__)
MAX_TEXT = 1200
DAILY_LIMIT = 3
WINDOW = 86400
DRAFT_TTL = 15 * 60
PAGE = 8

COPY = {
    "ru": {
        "home": "📨 <b>Поддержка</b>\n\nЗадайте вопрос владельцу бота или проверьте свои обращения. До 3 новых обращений за 24 часа.",
        "new": "Написать обращение", "mine": "Мои обращения", "back": "Назад", "menu": "Меню",
        "owner": "📥 <b>Обращения пользователей</b>", "open_list": "Открытые", "all_list": "Все",
        "write": "Напишите текст обращения (до {max} символов). Не отправляйте пароли, коды входа, токены или платёжные данные.",
        "reply_write": "Напишите ответ на обращение #{id} (до {max} символов). Не отправляйте пароли, коды или секретные данные.",
        "preview": "<b>Проверьте обращение</b>\n\n{body}\n\nПосле подтверждения текст и ваш Telegram ID будут сохранены и доступны владельцу бота.",
        "reply_preview": "<b>Проверьте ответ на #{id}</b>\n\n{body}\n\nОтвет будет отправлен только автору этого обращения и сохранён в нём.",
        "close_preview": "Закрыть обращение #{id}? Новых ответов владельца в него нельзя будет отправить.",
        "confirm": "✅ Подтвердить", "cancel": "Отмена", "reply": "Ответить", "close": "Закрыть", "detail": "Обращение #{id}",
        "saved": "✅ Обращение #{id} сохранено. Владелец сможет прочитать его в своём списке.",
        "new_owner": "📨 Новое обращение #{id}. Откройте его в панели поддержки.",
        "reply_user": "📨 <b>Ответ поддержки на #{id}</b>\n\n{body}",
        "reply_sent": "✅ Ответ сохранён и отправлен автору обращения #{id}.",
        "reply_failed": "Ответ сохранён в обращении #{id}, но Telegram не подтвердил его доставку. Автор может открыть ответ в своём списке.",
        "closed": "✅ Обращение #{id} закрыто.", "cancelled": "Действие отменено. Черновик не сохранён.",
        "unavailable": "Поддержка пока недоступна.", "private": "Поддержка доступна только в личном чате с ботом.",
        "denied": "Обращение недоступно.", "expired": "Черновик устарел. Откройте поддержку заново.",
        "invalid": "Пришлите текст от 1 до {max} символов.", "limit": "Лимит: 3 новых обращения за 24 часа. Попробуйте позже.",
        "empty": "Обращений пока нет.", "state_open": "Открыто", "state_closed": "Закрыто", "latest": "Последний ответ", "date": "UTC", "next": "Вперёд", "prev": "Назад", "sender": "Автор ID",
    },
    "en": {
        "home": "📨 <b>Support</b>\n\nAsk the bot owner a question or check your tickets. Up to 3 new tickets per 24 hours.",
        "new": "New ticket", "mine": "My tickets", "back": "Back", "menu": "Menu",
        "owner": "📥 <b>User support tickets</b>", "open_list": "Open", "all_list": "All",
        "write": "Send your request (up to {max} characters). Do not send passwords, login codes, tokens or payment details.",
        "reply_write": "Write a reply to ticket #{id} (up to {max} characters). Do not send passwords, codes or secrets.",
        "preview": "<b>Review your request</b>\n\n{body}\n\nAfter confirmation, this text and your Telegram ID will be stored and visible to the bot owner.",
        "reply_preview": "<b>Review reply to #{id}</b>\n\n{body}\n\nThe reply will be sent only to this ticket's sender and stored in it.",
        "close_preview": "Close ticket #{id}? The owner will no longer be able to reply to it.",
        "confirm": "✅ Confirm", "cancel": "Cancel", "reply": "Reply", "close": "Close", "detail": "Ticket #{id}",
        "saved": "✅ Ticket #{id} saved. The owner can read it in their inbox.",
        "new_owner": "📨 New support ticket #{id}. Open it in your support inbox.",
        "reply_user": "📨 <b>Support reply to #{id}</b>\n\n{body}",
        "reply_sent": "✅ Reply saved and sent to the sender of ticket #{id}.",
        "reply_failed": "Reply saved to ticket #{id}, but Telegram did not confirm delivery. Its sender can view it in their ticket list.",
        "closed": "✅ Ticket #{id} closed.", "cancelled": "Cancelled. The draft was not saved.",
        "unavailable": "Support is currently unavailable.", "private": "Support is available only in the bot's private chat.",
        "denied": "Ticket unavailable.", "expired": "Draft expired. Open Support again.",
        "invalid": "Send text between 1 and {max} characters.", "limit": "Limit: 3 new tickets per 24 hours. Try again later.",
        "empty": "No tickets yet.", "state_open": "Open", "state_closed": "Closed", "latest": "Latest reply", "date": "UTC", "next": "Next", "prev": "Previous", "sender": "Sender ID",
    },
    "uk": {
        "home": "📨 <b>Підтримка</b>\n\nПоставте запитання власнику бота або перевірте свої звернення. До 3 нових звернень за 24 години.",
        "new": "Нове звернення", "mine": "Мої звернення", "back": "Назад", "menu": "Меню",
        "owner": "📥 <b>Звернення користувачів</b>", "open_list": "Відкриті", "all_list": "Усі",
        "write": "Напишіть звернення (до {max} символів). Не надсилайте паролі, коди входу, токени чи платіжні дані.",
        "reply_write": "Напишіть відповідь на звернення #{id} (до {max} символів). Не надсилайте паролі, коди або секрети.",
        "preview": "<b>Перевірте звернення</b>\n\n{body}\n\nПісля підтвердження текст і ваш Telegram ID будуть збережені та доступні власнику бота.",
        "reply_preview": "<b>Перевірте відповідь на #{id}</b>\n\n{body}\n\nВідповідь буде надіслано лише автору цього звернення і збережено в ньому.",
        "close_preview": "Закрити звернення #{id}? Власник більше не зможе відповідати на нього.",
        "confirm": "✅ Підтвердити", "cancel": "Скасувати", "reply": "Відповісти", "close": "Закрити", "detail": "Звернення #{id}",
        "saved": "✅ Звернення #{id} збережено. Власник зможе прочитати його у своєму списку.",
        "new_owner": "📨 Нове звернення #{id}. Відкрийте його в панелі підтримки.",
        "reply_user": "📨 <b>Відповідь підтримки на #{id}</b>\n\n{body}",
        "reply_sent": "✅ Відповідь збережено та надіслано автору звернення #{id}.",
        "reply_failed": "Відповідь збережено у зверненні #{id}, але Telegram не підтвердив доставку. Автор може відкрити її у своєму списку.",
        "closed": "✅ Звернення #{id} закрито.", "cancelled": "Дію скасовано. Чернетку не збережено.",
        "unavailable": "Підтримка поки недоступна.", "private": "Підтримка доступна лише в особистому чаті з ботом.",
        "denied": "Звернення недоступне.", "expired": "Чернетка застаріла. Відкрийте підтримку знову.",
        "invalid": "Надішліть текст від 1 до {max} символів.", "limit": "Ліміт: 3 нових звернення за 24 години. Спробуйте пізніше.",
        "empty": "Звернень поки немає.", "state_open": "Відкрито", "state_closed": "Закрито", "latest": "Остання відповідь", "date": "UTC", "next": "Далі", "prev": "Назад", "sender": "Автор ID",
    },
    "es": {
        "home": "📨 <b>Soporte</b>\n\nPregunta al propietario del bot o consulta tus solicitudes. Hasta 3 solicitudes nuevas por 24 horas.",
        "new": "Nueva solicitud", "mine": "Mis solicitudes", "back": "Atrás", "menu": "Menú",
        "owner": "📥 <b>Solicitudes de usuarios</b>", "open_list": "Abiertas", "all_list": "Todas",
        "write": "Escribe tu solicitud (hasta {max} caracteres). No envíes contraseñas, códigos de acceso, tokens ni datos de pago.",
        "reply_write": "Escribe una respuesta a #{id} (hasta {max} caracteres). No envíes contraseñas, códigos ni secretos.",
        "preview": "<b>Revisa tu solicitud</b>\n\n{body}\n\nAl confirmar, el texto y tu ID de Telegram se guardarán y serán visibles para el propietario del bot.",
        "reply_preview": "<b>Revisa la respuesta a #{id}</b>\n\n{body}\n\nLa respuesta se enviará solo al autor de esta solicitud y se guardará en ella.",
        "close_preview": "¿Cerrar solicitud #{id}? El propietario ya no podrá responderla.",
        "confirm": "✅ Confirmar", "cancel": "Cancelar", "reply": "Responder", "close": "Cerrar", "detail": "Solicitud #{id}",
        "saved": "✅ Solicitud #{id} guardada. El propietario puede leerla en su bandeja.",
        "new_owner": "📨 Nueva solicitud #{id}. Ábrela en la bandeja de soporte.",
        "reply_user": "📨 <b>Respuesta de soporte a #{id}</b>\n\n{body}",
        "reply_sent": "✅ Respuesta guardada y enviada al autor de la solicitud #{id}.",
        "reply_failed": "Respuesta guardada en #{id}, pero Telegram no confirmó la entrega. El autor puede verla en su lista.",
        "closed": "✅ Solicitud #{id} cerrada.", "cancelled": "Cancelado. El borrador no se guardó.",
        "unavailable": "El soporte no está disponible ahora.", "private": "El soporte solo está disponible en el chat privado del bot.",
        "denied": "Solicitud no disponible.", "expired": "El borrador ha caducado. Abre Soporte de nuevo.",
        "invalid": "Envía texto de 1 a {max} caracteres.", "limit": "Límite: 3 solicitudes nuevas por 24 horas. Inténtalo más tarde.",
        "empty": "Todavía no hay solicitudes.", "state_open": "Abierta", "state_closed": "Cerrada", "latest": "Última respuesta", "date": "UTC", "next": "Siguiente", "prev": "Anterior", "sender": "ID del autor",
    },
}


def _t(lang):
    return COPY.get(lang, COPY["en"])


def _kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


def _private(message, user_id):
    chat = getattr(message, "chat", None)
    return chat is not None and chat.type == ChatType.PRIVATE and chat.id == user_id


def _bounded(body):
    return isinstance(body, str) and 1 <= len(body.strip()) <= MAX_TEXT


@dataclass(frozen=True)
class Ticket:
    id: int
    user_id: int
    lang: str
    body: str
    created: float
    status: str
    latest_reply: str | None = None


@dataclass(frozen=True)
class Draft:
    kind: str
    token: str
    timestamp: float
    ticket_id: int | None = None
    body: str | None = None


# Unconfirmed text lives only here, never in the SQLite database. A restart safely invalidates previews.
_drafts: dict[int, Draft] = {}


def _new_draft(user_id, kind, ticket_id=None, body=None):
    now = time.time()
    for key in list(_drafts):
        if now - _drafts[key].timestamp >= DRAFT_TTL:
            _drafts.pop(key, None)
    if len(_drafts) >= 2048:
        _drafts.pop(next(iter(_drafts)), None)
    draft = Draft(kind, secrets.token_urlsafe(18), now, ticket_id, body)
    _drafts[user_id] = draft
    return draft


def cancel_input(user_id: int) -> bool:
    """Cancel an unconfirmed private draft on navigation; confirmed tickets are untouched."""
    return _drafts.pop(user_id, None) is not None


def _draft_for(user_id):
    draft = _drafts.get(user_id)
    if draft and time.time() - draft.timestamp >= DRAFT_TTL:
        _drafts.pop(user_id, None)
        return None
    return draft


async def init() -> None:
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        await db.execute("CREATE TABLE IF NOT EXISTS support_tickets "
                         "(id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, "
                         "user_id INTEGER NOT NULL, lang TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL, "
                         "status TEXT NOT NULL DEFAULT 'open', closed_at REAL)")
        await db.execute("CREATE INDEX IF NOT EXISTS support_user_created ON support_tickets (user_id, created)")
        await db.execute("CREATE INDEX IF NOT EXISTS support_status_id ON support_tickets (status, id)")
        await db.execute("CREATE TABLE IF NOT EXISTS support_replies "
                         "(id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, "
                         "ticket_id INTEGER NOT NULL, body TEXT NOT NULL, created REAL NOT NULL)")
        await db.execute("CREATE INDEX IF NOT EXISTS support_replies_ticket ON support_replies (ticket_id, id)")


async def _one(db, sql, *args):
    async with db.execute(sql, args) as cur:
        return await cur.fetchone()


async def _rate_count(db, user_id, now):
    row = await _one(db, "SELECT COUNT(*) FROM support_tickets WHERE user_id = ? AND created > ?", user_id, now - WINDOW)
    return row[0]


async def submit_ticket(user_id: int, lang: str, body: str, nonce: str):
    """Only called after explicit confirmation. Return (ticket id, newly created) or None at rate limit."""
    if not billing.ADMIN_ID or type(user_id) is not int or not 0 < user_id < 2**52 or not _bounded(body) or not nonce:
        raise ValueError("Invalid support submission")
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        existing = await _one(db, "SELECT id,user_id FROM support_tickets WHERE nonce = ?", nonce)
        if existing:
            return (existing[0], False) if existing[1] == user_id else None
        now = time.time()
        if await _rate_count(db, user_id, now) >= DAILY_LIMIT:
            return None
        cur = await db.execute("INSERT INTO support_tickets (nonce,user_id,lang,body,created) VALUES (?,?,?,?,?)",
                               (nonce, user_id, lang if lang in COPY else "en", body.strip(), now))
        return cur.lastrowid, True


async def ticket_for(viewer_id: int, ticket_id: int, *, owner: bool = False) -> Ticket | None:
    if owner and not billing.is_admin(viewer_id):
        return None
    async with storage._db() as db:
        sql = ("SELECT t.id,t.user_id,t.lang,t.body,t.created,t.status,"
               "(SELECT body FROM support_replies WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1) "
               "FROM support_tickets t WHERE t.id = ?")
        args = (ticket_id,)
        if not owner:
            sql += " AND t.user_id = ?"
            args += (viewer_id,)
        row = await _one(db, sql, *args)
        return Ticket(*row) if row else None


async def _list_for(viewer_id, page, owner=False, all_status=False):
    if owner and not billing.is_admin(viewer_id):
        return [], False
    sql, args = "SELECT id,status FROM support_tickets", ()
    if not owner:
        sql += " WHERE user_id = ?"
        args += (viewer_id,)
    elif not all_status:
        sql += " WHERE status = 'open'"
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    rows = await storage._rows(sql, *args, PAGE + 1, PAGE * page)
    return rows[:PAGE], len(rows) > PAGE


async def close_ticket(owner_id: int, ticket_id: int) -> bool:
    if not billing.is_admin(owner_id):
        return False
    async with storage._db() as db:
        cur = await db.execute("UPDATE support_tickets SET status = 'closed', closed_at = ? WHERE id = ? AND status = 'open'",
                               (time.time(), ticket_id))
        return cur.rowcount == 1


async def save_reply(owner_id: int, ticket_id: int, body: str, nonce: str):
    """Only after owner confirms. Return (user_id, lang, newly created), resolved from the ticket."""
    if not billing.is_admin(owner_id) or not _bounded(body) or not nonce:
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db, "SELECT user_id,lang,status FROM support_tickets WHERE id = ?", ticket_id)
        if not row or row[2] != "open":
            return None
        existing = await _one(db, "SELECT ticket_id FROM support_replies WHERE nonce = ?", nonce)
        if existing:
            return (row[0], row[1], False) if existing[0] == ticket_id else None
        await db.execute("INSERT INTO support_replies (nonce,ticket_id,body,created) VALUES (?,?,?,?)",
                         (nonce, ticket_id, body.strip(), time.time()))
        return row[0], row[1], True


def _confirm_kb(t, draft):
    return _kb([(t["confirm"], f"support:confirm:{draft.token}"), (t["cancel"], f"support:cancel:{draft.token}")])


async def _answer(message, text, markup=None):
    return await message.answer(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)


async def _show_home(message, lang):
    t = _t(lang)
    await _answer(message, t["home"], _kb([(t["new"], "support:new")], [(t["mine"], "support:mine:0")], [(t["menu"], "menu_new")]))


async def _show_list(message, user_id, lang, page=0, owner=False, all_status=False):
    t = _t(lang)
    items, more = await _list_for(user_id, page, owner, all_status)
    prefix = "owner_all" if owner and all_status else "owner_open" if owner else "mine"
    action = "owner_read" if owner else "read"
    rows = [[(f"#{ticket_id} · {t['state_open'] if status == 'open' else t['state_closed']}", f"support:{action}:{ticket_id}")]
            for ticket_id, status in items]
    nav = []
    if page:
        nav.append((t["prev"], f"support:{prefix}:{page - 1}"))
    if more:
        nav.append((t["next"], f"support:{prefix}:{page + 1}"))
    if nav:
        rows.append(nav)
    if owner:
        rows += [[(t["all_list"], "support:owner_all:0")] if not all_status else [(t["open_list"], "support:owner_open:0")],
                 [(t["back"], "admin")]]
    else:
        rows.append([(t["back"], "support:home")])
    title = t["owner"] if owner else f"<b>{t['mine']}</b>"
    await _answer(message, title + ("\n\n" + t["empty"] if not items else ""), _kb(*rows))


async def _show_ticket(message, viewer, ticket_id, lang, owner=False):
    t = _t(lang)
    ticket = await ticket_for(viewer, ticket_id, owner=owner)
    if ticket is None:
        await _answer(message, t["denied"])
        return
    date = datetime.fromtimestamp(ticket.created, timezone.utc).strftime("%Y-%m-%d %H:%M")
    text = f"<b>{t['detail'].format(id=ticket.id)}</b> · {t['state_open'] if ticket.status == 'open' else t['state_closed']}\n{date} UTC"
    if owner:
        text += f"\n{t['sender']}: <code>{ticket.user_id}</code>"
    text += "\n\n" + escape(ticket.body)
    if ticket.latest_reply:
        text += f"\n\n<b>{t['latest']}</b>\n{escape(ticket.latest_reply)}"
    rows = []
    if owner and ticket.status == "open":
        rows.append([(t["reply"], f"support:owner_reply:{ticket_id}"), (t["close"], f"support:owner_close:{ticket_id}")])
    rows.append([(t["back"], "support:owner" if owner else "support:mine:0")])
    await _answer(message, text, _kb(*rows))


async def handle_input(message: Message, lang: str) -> bool:
    user = getattr(message, "from_user", None)
    if not user or not _private(message, user.id):
        return False
    draft = _draft_for(user.id)
    if not draft:
        return False
    t = _t(lang)
    if draft.kind in ("reply", "close") and not billing.is_admin(user.id):
        _drafts.pop(user.id, None)
        return False
    body = getattr(message, "text", None)
    if body and body.strip().lower() == "/cancel":
        _drafts.pop(user.id, None)
        await _answer(message, t["cancelled"])
        return True
    if body and body.startswith("/"):
        _drafts.pop(user.id, None)
        return False
    if draft.kind == "close":
        await _answer(message, t["close_preview"].format(id=draft.ticket_id), _confirm_kb(t, draft))
        return True
    if not _bounded(body):
        await _answer(message, t["invalid"].format(max=MAX_TEXT), _kb([(t["cancel"], f"support:cancel:{draft.token}")]))
        return True
    fresh = _new_draft(user.id, draft.kind, draft.ticket_id, body.strip())
    text = (t["reply_preview"].format(id=fresh.ticket_id, body=escape(fresh.body)) if fresh.kind == "reply"
            else t["preview"].format(body=escape(fresh.body)))
    await _answer(message, text, _confirm_kb(t, fresh))
    return True


async def _confirm(call, lang, token):
    user_id, message = call.from_user.id, call.message
    t = _t(lang)
    draft = _draft_for(user_id)
    if not draft or draft.token != token or (draft.kind != "close" and not draft.body):
        await call.answer(t["expired"], show_alert=True)
        return
    if draft.kind in ("reply", "close") and not billing.is_admin(user_id):
        await call.answer(t["denied"], show_alert=True)
        return
    # Consume this particular preview before awaiting the database; a duplicate callback cannot submit twice.
    _drafts.pop(user_id, None)
    await call.answer()
    if draft.kind == "new":
        if not billing.ADMIN_ID:
            await _answer(message, t["unavailable"])
            return
        try:
            result = await submit_ticket(user_id, lang, draft.body, draft.token)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        if not result:
            await _answer(message, t["limit"], _kb([(t["back"], "support:home")]))
            return
        ticket_id, created = result
        if created:
            try:
                _, owner_lang = await storage.get_user(billing.ADMIN_ID)
                ot = _t(owner_lang or "ru")
                await call.bot.send_message(billing.ADMIN_ID, ot["new_owner"].format(id=ticket_id),
                                            reply_markup=_kb([(ot["detail"].format(id=ticket_id), f"support:owner_read:{ticket_id}")]),
                                            disable_web_page_preview=True)
            except TelegramAPIError:
                logger.warning("Support ticket %s saved; owner notification failed", ticket_id)
        await _answer(message, t["saved"].format(id=ticket_id), _kb([(t["mine"], "support:mine:0")]))
    elif draft.kind == "close":
        try:
            closed = await close_ticket(user_id, draft.ticket_id)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        await _answer(message, t["closed"].format(id=draft.ticket_id) if closed else t["denied"],
                      _kb([(t["back"], "support:owner")]))
    elif draft.kind == "reply":
        try:
            result = await save_reply(user_id, draft.ticket_id, draft.body, draft.token)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        if not result:
            await _answer(message, t["denied"])
            return
        recipient, ticket_lang, created = result
        if not created:
            return
        try:
            _, saved_lang = await storage.get_user(recipient)
            rt = _t(saved_lang or ticket_lang)
            await call.bot.send_message(recipient, rt["reply_user"].format(id=draft.ticket_id, body=escape(draft.body)),
                                        parse_mode="HTML", disable_web_page_preview=True,
                                        reply_markup=_kb([(rt["detail"].format(id=draft.ticket_id), f"support:read:{draft.ticket_id}")]))
            result_key = "reply_sent"
        except TelegramAPIError:
            logger.warning("Support reply saved; Telegram delivery failed for ticket %s", draft.ticket_id)
            result_key = "reply_failed"
        await _answer(message, t[result_key].format(id=draft.ticket_id), _kb([(t["back"], "support:owner")]))


@router.callback_query(F.data.startswith("support:"))
async def on_callback(call: CallbackQuery, lang: str = "en") -> None:
    t, user_id, message = _t(lang), call.from_user.id, call.message
    if not _private(message, user_id):
        await call.answer(t["private"], show_alert=True)
        return
    parts = (call.data or "").split(":")
    action = parts[1] if len(parts) >= 2 else ""
    arg = parts[2] if len(parts) == 3 else ""
    if action.startswith("owner") and not billing.is_admin(user_id):
        await call.answer(t["denied"], show_alert=True)
        return
    if action == "confirm":
        await _confirm(call, lang, arg)
        return
    if action == "cancel":
        draft = _draft_for(user_id)
        if not draft or draft.token != arg:
            await call.answer(t["expired"], show_alert=True)
            return
        _drafts.pop(user_id, None)
        if draft.kind != "new" and not billing.is_admin(user_id):
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer(t["cancelled"], show_alert=True)
        if draft.kind == "new":
            await _show_home(message, lang)
        else:
            await _show_list(message, user_id, lang, owner=True)
        return
    if action == "new":
        if not billing.ADMIN_ID:
            await call.answer(t["unavailable"], show_alert=True)
            return
        async with storage._db() as db:
            at_limit = await _rate_count(db, user_id, time.time()) >= DAILY_LIMIT
        if at_limit:
            await call.answer(t["limit"], show_alert=True)
            return
        draft = _new_draft(user_id, "new")
        await call.answer()
        await _answer(message, t["write"].format(max=MAX_TEXT), _kb([(t["cancel"], f"support:cancel:{draft.token}")]))
        return
    if action in ("home", "owner", "owner_open", "owner_all", "mine", "read", "owner_read", "owner_reply", "owner_close"):
        _drafts.pop(user_id, None)
    if action == "home":
        await call.answer()
        await _show_home(message, lang)
        return
    if action == "owner":
        await call.answer()
        await _show_list(message, user_id, lang, owner=True)
        return
    try:
        number = int(arg)
        if not 0 <= number < 2**63:
            raise ValueError
    except ValueError:
        await call.answer(t["denied"], show_alert=True)
        return
    if action in ("mine", "owner_open", "owner_all"):
        if number > 10000:
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer()
        await _show_list(message, user_id, lang, number, owner=action != "mine", all_status=action == "owner_all")
    elif action in ("read", "owner_read"):
        await call.answer()
        await _show_ticket(message, user_id, number, lang, owner=action == "owner_read")
    elif action in ("owner_reply", "owner_close"):
        ticket = await ticket_for(user_id, number, owner=True)
        if not ticket or ticket.status != "open":
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer()
        kind = "reply" if action == "owner_reply" else "close"
        draft = _new_draft(user_id, kind, number)
        if kind == "reply":
            await _answer(message, t["reply_write"].format(id=number, max=MAX_TEXT),
                          _kb([(t["cancel"], f"support:cancel:{draft.token}")]))
        else:
            await _answer(message, t["close_preview"].format(id=number), _confirm_kb(t, draft))
    else:
        await call.answer(t["denied"], show_alert=True)
