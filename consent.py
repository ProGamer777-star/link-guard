"""Private, version-bound acceptance of the two service documents (not marketing)."""
import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from html import escape
import secrets
import time

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Message

import storage
import menu_ui
from texts import legal

router = Router(name="legal-consent")
LANGUAGES = {"ru": "Русский", "en": "English", "uk": "Українська", "es": "Español"}
COMMANDS = {"/legal": "intro", "/agreement": "terms", "/privacy": "privacy"}
ENTRY = {"legal:open": "intro", "legal:terms": "terms", "legal:privacy": "privacy"}
KINDS = ("terms", "privacy")
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

# The agreement is not a subscription to newsletters or authorization to debit.
COPY = {
    "ru": {
        "title": "Перед началом", "intro": "Открой обе ссылки ниже. Для работы с ботом нужно принять оба документа. Это не покупка и не подписка на рассылку.",
        "terms": "Пользовательское соглашение", "privacy": "Политика конфиденциальности",
        "accept": "Принимаю оба документа", "decline": "Не принимаю",
        "review": "Сначала открой все страницы обоих документов.", "lang": "Язык", "back": "Назад",
        "expired": "Эта кнопка устарела. Открой /legal.", "saved": "Ты принял оба документа. Можно продолжить.",
        "denied": "Ты не принял условия. Проверки недоступны. Это не удаляет данные и не отменяет подписку.",
        "existing": "Ты уже принял эту редакцию.", "again": "Открыть документы", "go": "Продолжить",
        "version": "Редакция", "support": "Помощь с оплатой без принятия: /paysupport.",
    },
    "en": {
        "title": "Before you start", "intro": "Open the two documents below. You need to accept both to use the bot. This is not a purchase or a newsletter sign-up.",
        "terms": "User agreement", "privacy": "Privacy policy", "accept": "I accept both documents", "decline": "I decline",
        "review": "Open every page of both documents first.", "lang": "Language", "back": "Back",
        "expired": "This button expired. Open /legal.", "saved": "You accepted both documents. You can continue.",
        "denied": "You did not accept the terms. Checks are unavailable. This does not erase data or cancel a subscription.",
        "existing": "You have accepted this version.", "again": "View documents", "go": "Continue",
        "version": "Version", "support": "Payment help without accepting: /paysupport.",
    },
    "uk": {
        "title": "Перед початком", "intro": "Відкрий обидва документи нижче. Для роботи з ботом потрібно прийняти їх обидва. Це не покупка й не підписка на розсилку.",
        "terms": "Угода користувача", "privacy": "Політика конфіденційності", "accept": "Приймаю обидва документи", "decline": "Не приймаю",
        "review": "Спочатку відкрий усі сторінки обох документів.", "lang": "Мова", "back": "Назад",
        "expired": "Ця кнопка застаріла. Відкрий /legal.", "saved": "Ти прийняв обидва документи. Можна продовжувати.",
        "denied": "Ти не прийняв умови. Перевірки недоступні. Це не видаляє дані й не скасовує передплату.",
        "existing": "Ти вже прийняв цю редакцію.", "again": "Відкрити документи", "go": "Продовжити",
        "version": "Редакція", "support": "Допомога з оплатою без прийняття: /paysupport.",
    },
    "es": {
        "title": "Antes de empezar", "intro": "Abre los dos documentos que aparecen abajo. Debes aceptar ambos para usar el bot. No es una compra ni una suscripción a novedades.",
        "terms": "Acuerdo de usuario", "privacy": "Política de privacidad", "accept": "Acepto ambos documentos", "decline": "No acepto",
        "review": "Primero abre todas las páginas de ambos documentos.", "lang": "Idioma", "back": "Volver",
        "expired": "El botón ha caducado. Abre /legal.", "saved": "Has aceptado ambos documentos. Ya puedes continuar.",
        "denied": "No has aceptado las condiciones. No puedes usar las comprobaciones. Esto no borra tus datos ni cancela suscripciones.",
        "existing": "Ya has aceptado esta versión.", "again": "Ver documentos", "go": "Continuar",
        "version": "Versión", "support": "Ayuda con pagos sin aceptar: /paysupport.",
    },
}


async def init() -> None:
    async with storage._db() as db:
        await db.execute("CREATE TABLE IF NOT EXISTS legal_decisions ("
                         "user_id INTEGER NOT NULL, version TEXT NOT NULL, accepted INTEGER NOT NULL "
                         "CHECK (accepted IN (0, 1)), decided_at INTEGER NOT NULL, PRIMARY KEY (user_id, version))")


async def has_accepted(user_id: int) -> bool:
    if type(user_id) is not int or user_id < 1:
        return False
    rows = await storage._rows("SELECT accepted FROM legal_decisions WHERE user_id = ? AND version = ?",
                               user_id, legal.VERSION)
    return bool(rows and rows[0][0] == 1)


async def record_decision(user_id: int, accepted: bool) -> None:
    if type(user_id) is not int or user_id < 1 or type(accepted) is not bool:
        raise ValueError("Invalid consent decision")
    async with storage._db() as db:
        await db.execute("INSERT INTO legal_decisions (user_id, version, accepted, decided_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(user_id,version) DO UPDATE SET accepted=excluded.accepted, decided_at=excluded.decided_at",
                         (user_id, legal.VERSION, int(accepted), int(time.time())))


def legal_command(text: str | None) -> str | None:
    parts = (text or "").split(maxsplit=1)
    return COMMANDS.get(parts[0].split("@", 1)[0].lower()) if parts else None


def is_legal_action(data: str | None) -> bool:
    return isinstance(data, str) and len(data) <= 64 and data.startswith("legal:")


@dataclass
class Session:
    token: str
    version: str
    lang: str
    expires: float
    message_id: int = 0
    seen: set = field(default_factory=set)
    accepted_before: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)


class Sessions:
    def __init__(self, clock=time.monotonic, limit=4096, ttl=20 * 60):
        self.items = OrderedDict()
        self.recent_auto = OrderedDict()
        self.clock, self.limit, self.ttl = clock, limit, ttl

    def reserve_auto(self, uid):
        """Reserve before any await: a burst cannot allocate/send duplicate gates."""
        now = self.clock()
        while self.recent_auto and next(iter(self.recent_auto.values()))[0] <= now:
            self.recent_auto.popitem(last=False)
        if uid in self.recent_auto:
            return None
        slot = (now + 5.0, object())
        self.recent_auto[uid] = slot
        while len(self.recent_auto) > self.limit:
            self.recent_auto.popitem(last=False)
        return slot

    def release_auto(self, uid, slot):
        if self.recent_auto.get(uid) is slot:
            self.recent_auto.pop(uid, None)

    def new(self, lang, accepted_before):
        return Session(secrets.token_urlsafe(12), legal.VERSION, lang, self.clock() + self.ttl,
                       accepted_before=accepted_before)

    def bind(self, uid, session, mid):
        if type(mid) is not int or mid <= 0 or session.message_id:
            return False
        session.message_id = mid
        self.items.pop(uid, None)
        self.items[uid] = session
        while len(self.items) > self.limit:
            self.items.popitem(last=False)
        return True

    def get(self, uid, mid, token):
        s = self.items.get(uid)
        if s and (s.expires <= self.clock() or s.version != legal.VERSION):
            self.items.pop(uid, None)
            return None
        return s if s and s.token == token and mid == s.message_id else None

    def consume(self, uid, mid, token):
        if self.get(uid, mid, token) is None:
            return False
        del self.items[uid]
        return True


sessions = Sessions()


def _btn(label, data):
    return InlineKeyboardButton(text=label, callback_data=data)


def _markup(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _owns_chat(message, uid):
    chat = getattr(message, "chat", None)
    return (type(uid) is int and uid > 0 and getattr(chat, "type", None) == "private"
            and getattr(chat, "id", None) == uid and not getattr(message, "business_connection_id", None))


def _seen(s, kind):
    return all((kind, i) in s.seen for i in range(len(legal.pages(kind, s.lang))))


def _view(s, kind="intro", index=0):
    c = COPY[s.lang]

    def button(label, action):
        return _btn(label, f"legal:{s.token}:{action}")

    if kind == "langs":
        rows = [[button(label, f"lang:{code}")] for code, label in LANGUAGES.items()]
        rows.append([button(c["back"], "intro")])
        return c["lang"], _markup(rows)
    rows = []
    if kind == "intro":
        body = f"<b>{c['title']}</b>\n\n{c['intro']}\n\n{c['version']}: {escape(s.version)}."
        if s.accepted_before:
            body += "\n" + c["existing"]
        body += "\n" + c["support"]
    else:
        pages = legal.pages(kind, s.lang)
        if not 0 <= index < len(pages):
            raise ValueError("Page outside document")
        # No additional body text: the legal author checks Telegram's text budget per page.
        body = pages[index]
        if len(pages) > 1:
            nav = []
            if index:
                nav.append(button(f"‹ {index}/{len(pages)}", f"{kind}:{index - 1}"))
            if index + 1 < len(pages):
                nav.append(button(f"{index + 2}/{len(pages)} ›", f"{kind}:{index + 1}"))
            rows.append(nav)
    for k in KINDS:
        label = ("✓ " if _seen(s, k) else "") + c[k]
        if k == kind:
            label += f" · {index + 1}/{len(legal.pages(k, s.lang))}"
        rows.append([button(label, f"{k}:0")])
    rows.extend([[button(c["accept"], "yes")], [button(c["decline"], "no"), button(c["lang"], "langs")]])
    return body, _markup(rows)


async def prompt(message, user_id: int, lang: str, kind=None):
    """Send a fresh bound screen; no persistent record until the user actually chooses."""
    if not _owns_chat(message, user_id) or kind not in (None, "intro", *KINDS):
        return None
    if kind is None and (slot := sessions.reserve_auto(user_id)) is None:
        return None
    explicit = kind is not None
    try:
        s = sessions.new(lang if lang in LANGUAGES else "ru", await has_accepted(user_id))
        kind = kind or "intro"
        if kind in KINDS:
            s.seen.add((kind, 0))
        body, keys = _view(s, kind)
        sent = await message.answer(body, reply_markup=keys, parse_mode="HTML", link_preview_options=NO_PREVIEW)
        sessions.bind(user_id, s, sent.message_id)
        await menu_ui.displayed(message, sent, disposable=False)
        return sent
    except BaseException:
        if not explicit:
            sessions.release_auto(user_id, slot)
        raise


async def _edit(message, text, markup):
    try:
        await message.edit_text(text, reply_markup=markup, parse_mode="HTML", link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        # Simultaneous taps on the active tab may ask Telegram for the identical edit.
        if "message is not modified" not in exc.message.lower():
            raise


@router.callback_query(F.data.startswith("legal:"))
async def on_legal(call: CallbackQuery, lang: str = "ru"):
    uid = call.from_user.id
    fallback = lang if lang in LANGUAGES else "ru"
    m, data = call.message, call.data or ""
    if (call.from_user.is_bot or not isinstance(m, Message) or not _owns_chat(m, uid)
            or not is_legal_action(data)):
        await call.answer(COPY[fallback]["expired"], show_alert=True)
        return
    if data in ENTRY:
        await call.answer()
        await prompt(m, uid, fallback, ENTRY[data])
        return
    parts = data.split(":")
    if len(parts) < 3 or (s := sessions.get(uid, m.message_id, parts[1])) is None:
        await call.answer(COPY[fallback]["expired"], show_alert=True)
        return
    # Serializes edits and decisions for this form only. A navigation update cannot
    # repaint the form after its terminal acknowledgement when taps overlap.
    async with s.lock:
        if sessions.get(uid, m.message_id, s.token) is not s:
            await call.answer(COPY[fallback]["expired"], show_alert=True)
            return
        await _handle_bound(call, m, uid, s, parts)


async def _handle_bound(call, m, uid, s, parts):
    c, action, arg = COPY[s.lang], parts[2], parts[3:]
    if not arg and action in ("yes", "no"):
        accepted = action == "yes"
        if accepted and not all(_seen(s, k) for k in KINDS):
            await call.answer(c["review"], show_alert=True)
            return
        if not sessions.consume(uid, m.message_id, s.token):
            await call.answer(c["expired"], show_alert=True)
            return
        await record_decision(uid, accepted)
        await call.answer()
        rows = [[_btn(c["go"], "menu_new")]] if accepted else []
        rows.append([_btn(c["again"], "legal:open")])
        await _edit(m, c["saved" if accepted else "denied"] + "\n\n" + c["support"], _markup(rows))
        return
    next_lang, visit = s.lang, None
    if action in KINDS and len(arg) == 1 and arg[0].isascii() and arg[0].isdecimal() and len(arg[0]) <= 3:
        page = int(arg[0])
        if page < len(legal.pages(action, s.lang)):
            visit = (action, page)
    elif not arg and action in ("intro", "langs"):
        visit = (action, 0)
    elif action == "lang" and len(arg) == 1 and arg[0] in LANGUAGES:
        next_lang, visit = arg[0], ("intro", 0)
    if visit is None:
        await call.answer(c["expired"], show_alert=True)
        return
    await call.answer()
    # Read marks apply only to the material actually shown; failed edits confer no mark.
    seen = (set(s.seen) if next_lang == s.lang else set())
    if visit[0] in KINDS:
        seen.add(visit)
    view = Session(s.token, s.version, next_lang, s.expires, s.message_id, seen, s.accepted_before)
    body, keys = _view(view, *visit)
    await _edit(m, body, keys)
    if next_lang == s.lang:
        s.seen.update(seen)
    else:
        s.lang, s.seen = next_lang, seen
