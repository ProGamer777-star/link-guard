"""AntiScam — Telegram-бот против фишинга и мошенничества. Запуск: python main.py"""
import asyncio
import logging
import os
import secrets
import time
from collections import OrderedDict, deque
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand, BotCommandScopeAllPrivateChats, BufferedInputFile, BusinessConnection, CallbackQuery, CopyTextButton, ErrorEvent, FSInputFile,
    InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto,
    LabeledPrice, MenuButtonWebApp, Message, PreCheckoutQuery, Update, WebAppInfo,
)
from dotenv import load_dotenv

load_dotenv()  # до импорта модулей, читающих переменные

import admin
import admin_roles
from abuse_guard import AbuseGuard
from captcha_guard import CaptchaGuard, captcha_image
import consent
import branding
import campaigns
import history_export
import file_context
import menu_ui
import reviews
import support_tickets
import billing
import payment_store
import purchase_receipts
from premium_texts import COPY as PREMIUM_TEXTS
import storage
import safety_center
from checker import CheckResult, FileResult, analyze_url, check_file, escape, extract_urls, file_has_risk_indicators
from extras import QRDownloadBuffer, scan_qr, MAX_QR_BYTES, scam_signs
from texts import QUIZ, TEXTS

BOT_TOKEN = os.getenv("BOT_TOKEN")
SB_KEY = os.getenv("SAFE_BROWSING_KEY", "").strip()
VT_KEY = os.getenv("VIRUSTOTAL_KEY", "").strip()

logging.basicConfig(level=logging.INFO)
# Avoid logging provider URLs containing API keys or submitted data.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

ASSETS = Path(__file__).parent / "assets"
CAPTCHA_MESSAGES = {
    "ru": {"stale":"Кнопка устарела. Нажмите /start для новой проверки.", "wait":"Подождите {seconds} сек. и нажмите /start.", "try":"Повторите CAPTCHA.", "required":"Откройте /start, примите документы и пройдите проверку, чтобы включить AntiScam."},
    "en": {"stale":"This button expired. Open /start for a new check.", "wait":"Wait {seconds}s, then open /start.", "try":"Try the CAPTCHA again.", "required":"Open /start, accept the documents and complete verification to enable AntiScam."},
    "uk": {"stale":"Кнопка застаріла. Натисніть /start для нової перевірки.", "wait":"Зачекайте {seconds} с, потім натисніть /start.", "try":"Повторіть CAPTCHA.", "required":"Відкрийте /start, прийміть документи й пройдіть перевірку, щоб увімкнути AntiScam."},
    "es": {"stale":"Este botón caducó. Pulsa /start para una nueva comprobación.", "wait":"Espera {seconds} s y pulsa /start.", "try":"Repite el CAPTCHA.", "required":"Abre /start, acepta los documentos y completa la verificación para activar AntiScam."},
}
CAPTCHA_TYPED = {
    "ru": "Введите 5 символов с картинки обычным сообщением (латинские буквы и цифры). Код действует 2 минуты.",
    "en": "Type the 5 characters from the image in a message (Latin letters and digits). The code expires in 2 minutes.",
    "uk": "Введіть 5 символів із картинки повідомленням (латинські літери та цифри). Код діє 2 хвилини.",
    "es": "Escribe los 5 caracteres de la imagen en un mensaje (letras latinas y números). Caduca en 2 minutos.",
}
MAX_IMAGE = MAX_QR_BYTES
QR_GATE = asyncio.Semaphore(2)
QR_DOWNLOAD_TIMEOUT = 15
ICONS = {"safe": "🟢", "warning": "🟡", "danger": "🔴", "unknown": "⚪"}

RATE_LIMIT = 8          # проверок в минуту от одного человека

dp = Dispatcher()
dp.include_router(admin.router)
dp.include_router(campaigns.router)
dp.include_router(support_tickets.router)
dp.include_router(reviews.router)
dp.include_router(history_export.router)
dp.include_router(purchase_receipts.router)
dp.include_router(consent.router)
# Catch unrecognised callbacks only after every feature router had an opportunity.
callback_fallback = Router()
dp.include_router(callback_fallback)


@callback_fallback.callback_query()
async def unknown_callback(call: CallbackQuery, lang: str) -> None:
    await call.answer(safety_center.COPY[lang]["stale"], show_alert=True)
captcha_state = CaptchaGuard()
traffic_guard = AbuseGuard()
captcha_notices = OrderedDict()
file_ids: dict = {}     # путь к картинке или стикеру -> file_id в Telegram
connections = OrderedDict()  # bounded cache: connection_id -> (monotonic deadline, connection)
bot_username = ""
miniapp_url: str | None = None  # set only after HTTP listener starts
recent = OrderedDict()  # bounded per-user times of recent private checks
report_cache: dict = {}            # nonce -> (owner_id, expiration, CheckResult)
premium_notices = OrderedDict()  # bounded per-owner notice timestamps
# Learning state contains only a score/step and opaque screen token; never saved or billed.
PRACTICE_TTL = 15 * 60
PRACTICE_MAX = 4096
PRACTICE_CORRECT = (1, 0, 2, 0, 1)


@dataclass(frozen=True)
class PracticeRun:
    token: str
    expires: float
    question: int = 0
    score: int = 0
    choice: int | None = None
    message_id: int = 0


practice_runs: OrderedDict[int, PracticeRun] = OrderedDict()


def guess_lang(user) -> str:
    code = (getattr(user, "language_code", None) or "")[:2]
    return code if code in TEXTS else "ru"


def is_private(message: Message) -> bool:
    return message.chat.type == ChatType.PRIVATE


# ---------- картинки и стикеры ----------

def asset(path: str):
    return file_ids.get(path) or FSInputFile(ASSETS / path)


async def send_picture(send, lang: str, name: str, caption: str, markup=None):
    """send — message.answer_photo, message.reply_photo или bot.send_photo с chat_id."""
    path = f"{lang}/{name}.jpg"
    sent = await send(photo=asset(path), caption=caption, reply_markup=markup)
    if sent.photo:
        file_ids[path] = sent.photo[-1].file_id
    return sent


async def send_sticker(message: Message, name: str):
    """Стикер — украшение: если Telegram его не принял, бот работает дальше."""
    path = f"stickers/{name}.webm"
    try:
        sent = await message.answer_sticker(asset(path))
    except TelegramAPIError:
        logger.warning("Could not send sticker %s", name)
        return None
    if getattr(sent, "sticker", None):
        file_ids[path] = sent.sticker.file_id
    return sent


# ---------- клавиатуры и экраны ----------

def configured_miniapp_url() -> str | None:
    raw = os.getenv("MINI_APP_URL", "").strip()
    if not raw:
        host = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
        raw = f"https://{host}" if host else ""
    if not raw:
        return None
    try:
        parts = urlsplit(raw)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                or parts.path not in ("", "/") or parts.query or parts.fragment or parts.port is not None
                or any(c.isspace() for c in raw)):
            return None
    except ValueError:
        return None
    return raw.rstrip("/") + "/"


MINI_APP_LABELS = {"ru": "В Mini App", "en": "Open Mini App",
                   "uk": "У Mini App", "es": "Abrir Mini App"}


def keyboard(*rows, primary: str | None = None, danger: str | None = None) -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, url=data) if data.startswith("https://")
         else InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
        for row in rows
    ])
    # Color is supplemental; callback and label still communicate the action on older clients.
    for row in markup.inline_keyboard:
        for button in row:
            if button.callback_data is None:
                continue
            if button.callback_data == danger:
                button.style = "danger"
            elif button.callback_data == primary:
                button.style = "primary"
    return markup


def back_kb(lang: str) -> InlineKeyboardMarkup:
    return keyboard([(TEXTS[lang]["btn_back"], "screen:menu")])


def screen(name: str, lang: str, mode: str = "chat", admin_button: bool = False,
           upsell: bool = False, status_text: str = "", referral_text: str = "",
           premium_management: bool = False, unlimited_access: bool = False) -> tuple:
    """(картинка, подпись, кнопки) для экрана."""
    t, c = TEXTS[lang], safety_center.COPY[lang]
    if name == "menu":
        rows = [[(c["btn_checks"], "screen:checks")],
                [(c["btn_protection"], "screen:protection"), (c["btn_account"], "screen:account_hub")],
                [(c["btn_helpdesk"], "screen:helpdesk"), (c["btn_settings"], "screen:settings")]]
        if admin_button:
            rows.append([(t["btn_admin"], "admin")])
        caption = "\n\n".join(part for part in (t["menu"], status_text, referral_text, t["credits_footer"]) if part)
        markup = keyboard(*rows, primary="screen:checks")
        if miniapp_url:
            markup.inline_keyboard[0].append(InlineKeyboardButton(
                text=MINI_APP_LABELS[lang], web_app=WebAppInfo(url=miniapp_url)))
        return "menu", caption, markup
    if name in safety_center.SCREEN_NAMES:
        picture, caption, rows = safety_center.screen(
            name, lang, offer_premium=name == "account_hub" and (billing.enabled() or premium_management))
        if name == "account_hub":
            account = t["account"]
            if status_text:
                caption = account["title"]
            caption = "\n\n".join(part for part in (caption, status_text, referral_text) if part)
            button = account["manage" if premium_management else "plans" if unlimited_access else "buy"]
            rows = [[(button, action) if action == "premium" else (label, action)
                     for label, action in row] for row in rows]
        if name == "help":
            rows.insert(len(rows) - 1, [(t["practice"]["button"], "practice:start")])
        if name == "privacy":
            rows.insert(len(rows) - 1, [(purchase_receipts.receipt_button(lang), "receipts:home")])
        markup = keyboard(*rows)
        if name == "file" and miniapp_url:
            markup.inline_keyboard.insert(0, [InlineKeyboardButton(
                text=t["open_file_tool"], style="primary", web_app=WebAppInfo(url=miniapp_url + "?tool=file"))])
        return picture, caption, markup
    if name == "credits":
        return "about", f"{t['credits']}\n\n{t['credits_footer']}", keyboard(
            [(t["btn_author"], "https://t.me/wodazu")],
            [(t["btn_thanks"], "https://t.me/vkshu")],
            [(c["btn_reviews"], "reviews:home")],
            safety_center.navigation(lang, "helpdesk"))
    if name == "connect":
        note = t["connect_premium"] if upsell else ""
        return "connect", t["connect"].format(bot=bot_username) + note, keyboard(
            [(t["btn_group"], f"https://t.me/{bot_username}?startgroup=true")],
            [(t[f"btn_mode_{mode}"], "mode")],
            safety_center.navigation(lang, "protection"))
    if name == "lang":
        return "lang", t["choose_lang"], keyboard(
            [("🇷🇺 Русский", "lang:ru"), ("🇬🇧 English", "lang:en")],
            [("🇺🇦 Українська", "lang:uk"), ("🇪🇸 Español", "lang:es")],
            safety_center.navigation(lang, "settings"))
    if name == "guide":
        rows = [[(c["btn_telegram_checkup"], "safety:checkup:telegram:0")]]
        rows += [[(title, f"guide:{i}")] for i, (title, _) in enumerate(t["guides"])]
        return "guide", t["guide"], keyboard(*rows, safety_center.navigation(lang, "protection"))
    picture = "link" if name == "qr" else "guide" if name == "help" else name
    parent = "helpdesk" if name == "help" else "checks"
    return picture, t[name], keyboard(safety_center.navigation(lang, parent))


async def show(message: Message, lang: str, picture: str, caption: str, markup) -> None:
    """Меняет текущее сообщение; если нельзя — присылает новое."""
    path = f"{lang}/{picture}.jpg"
    if menu_ui.preserve_source(message) or menu_ui.is_older_screen(message):
        sent = await send_picture(message.answer_photo, lang, picture, caption, markup)
        await menu_ui.displayed(message, sent)
        return
    try:
        edited = await message.edit_media(
            InputMediaPhoto(media=asset(path), caption=caption, parse_mode=ParseMode.HTML),
            reply_markup=markup)
    except TelegramBadRequest as error:
        if "message is not modified" in str(error).casefold():
            return  # повторное нажатие не создаёт дубликат экрана
        sent = await send_picture(message.answer_photo, lang, picture, caption, markup)
        await menu_ui.displayed(message, sent)
        return
    except AttributeError:
        sent = await send_picture(message.answer_photo, lang, picture, caption, markup)
        await menu_ui.displayed(message, sent)
        return
    if getattr(edited, "photo", None):
        file_ids[path] = edited.photo[-1].file_id
    await menu_ui.displayed(message, edited)


def utc_date(timestamp: float) -> str | None:
    try:
        date = datetime.fromtimestamp(timestamp, timezone.utc)
    except (OverflowError, OSError, TypeError, ValueError):
        return None
    return f"{date.day:02d}.{date.month:02d}.{date.year:04d} {date:%H:%M}"


def has_premium_term(user_id: int, status: billing.AccountStatus) -> bool:
    if status.remaining is not None:
        return False
    if billing.enabled() and not billing.is_admin(user_id):
        # In a paid installation only an unexpired term grants a regular user's unlimited access.
        return status.premium
    # The installation or owner may be unlimited without an active Premium term.
    return status.premium_until > time.time()


def account_usage_text(user_id: int, lang: str, status: billing.AccountStatus) -> str:
    copy = TEXTS[lang]["account"]
    active = has_premium_term(user_id, status)
    lines = [copy["plan_premium" if active else "plan_free" if status.remaining is not None else "plan_unlimited"]]
    if active:
        date = utc_date(status.premium_until)
        lines.append(copy["expiry"].format(date=date) if date else copy["unavailable_expiry"])
    elif status.premium_until > 0:
        date = utc_date(status.premium_until)
        if date:
            lines.append(copy["expired"].format(date=date))
    if status.remaining is None:
        lines.extend(("", copy["quota_unlimited"].format(used=status.used_today)))
    else:
        lines.extend(("", copy["quota"].format(used=status.used_today, remaining=status.remaining,
                                                limit=status.daily_limit)))
        date = utc_date(status.reset_at)
        if date:
            lines.append(copy["quota_reset"].format(date=date))
    return "\n".join(lines)


def referral_details(lang: str, progress: storage.ReferralProgress) -> str:
    copy = TEXTS[lang]["account"]
    lines = [copy["referrals"].format(confirmed=progress.confirmed, progress=progress.progress,
                                     goal=billing.REFERRAL_GOAL, until_next=progress.until_next,
                                     months=billing.REFERRAL_MONTHS, earned=progress.earned_months)]
    if progress.pending_months > 0:
        lines.append(copy["referrals_pending"].format(pending=progress.pending_months))
    if progress.historical > 0:
        lines.append(copy["referrals_legacy"].format(historical=progress.historical))
    return "\n".join(lines)


async def screen_for(user_id: int, name: str, lang: str) -> tuple:
    if name in {"menu", "account_hub"}:
        status = await billing.account_status(user_id)
        progress = await storage.referral_progress(user_id)
        if name == "account_hub":
            management = has_premium_term(user_id, status) or bool(await payment_store.legacy_cancel_candidates(user_id))
            return screen(name, lang, status_text=account_usage_text(user_id, lang, status),
                          referral_text=referral_details(lang, progress), premium_management=management,
                          unlimited_access=status.remaining is None)
        return screen(name, lang, admin_button=await admin_roles.is_admin(user_id),
                      status_text=safety_center.dashboard_status(lang, status),
                      referral_text=safety_center.COPY[lang]["ref_progress"].format(
                          progress=progress.progress, goal=billing.REFERRAL_GOAL))
    if name == "history":
        return await history_screen(user_id, lang)
    if name == "connect":
        return screen(name, lang, await storage.get_alert_mode(user_id), upsell=not await billing.is_premium(user_id))
    return screen(name, lang)


async def send_screen(message: Message, name: str, lang: str, user_id: int = 0, *, notice: str = "") -> None:
    # message.chat.id в личке совпадает с id пользователя
    picture, caption, markup = await screen_for(user_id or message.chat.id, name, lang)
    if notice:
        caption = f"{notice}\n\n{caption}"
    sent = await send_picture(message.answer_photo, lang, picture, caption, markup)
    await menu_ui.displayed(message, sent)


# ---------- капча ----------

async def captcha_feedback(message: Message, user_id: int, text: str, *, force=False) -> None:
    now = time.monotonic()
    if not force and now - captcha_notices.get(user_id, -60) < 15:
        return
    captcha_notices[user_id] = now
    captcha_notices.move_to_end(user_id)
    while len(captcha_notices) > 2048:
        captcha_notices.popitem(last=False)
    await message.answer(text)


async def send_captcha(message: Message, user_id: int, lang: str, note: str = "") -> None:
    result = captcha_state.issue(user_id)
    if result.status == "active":
        await captcha_feedback(message, user_id, CAPTCHA_TYPED[lang])
        return
    if result.status != "issued":
        await captcha_feedback(message, user_id, CAPTCHA_MESSAGES[lang]["wait"].format(seconds=result.retry_after))
        return
    challenge = result.challenge
    caption = CAPTCHA_TYPED[lang]
    try:
        png = await asyncio.to_thread(captcha_image, challenge.code)
        sent = await message.answer_photo(BufferedInputFile(png, "captcha.png"),
                                          caption=f"{note}\n\n{caption}" if note else caption)
        captcha_state.bind_message(user_id, challenge.token, sent.message_id)
    except BaseException:
        captcha_state.abort(user_id, challenge.token)
        raise


@dp.callback_query(F.data.startswith("captcha:"))
async def on_captcha(call: CallbackQuery, lang: str) -> None:
    # The current UI requires typing the full code; old choice buttons cannot verify.
    await call.answer(CAPTCHA_MESSAGES[lang]["stale"], show_alert=True)


async def captcha_text(message: Message, uid: int, lang: str, saved_lang) -> None:
    text = message.text or ""
    if text.startswith("/") or not text:
        await send_captcha(message, uid, lang)
        return
    checked = captcha_state.check_text(uid, text)
    if checked.status == "passed":
        referral = await storage.confirm_user_with_referral(uid)
        await notify_referrer(message.bot, referral)
        captcha_notices.pop(uid, None)
        await send_sticker(message, "hello")
        await send_screen(message, "menu" if saved_lang else "lang", lang)
    elif checked.status == "wrong":
        await send_captcha(message, uid, lang, CAPTCHA_MESSAGES[lang]["try"])
    elif checked.status == "cooldown":
        await captcha_feedback(message, uid, CAPTCHA_MESSAGES[lang]["wait"].format(seconds=checked.retry_after))
    elif checked.status == "invalid":
        await captcha_feedback(message, uid, CAPTCHA_TYPED[lang])
    else:
        await send_captcha(message, uid, lang)


def _support_rights(action: str, user_id: int) -> bool:
    parts = action.split(":")
    if len(parts) < 2 or parts[0] != "support":
        return False
    name = parts[1]
    args = parts[2:]

    def integer(value: str, *, minimum: int, maximum: int) -> bool:
        return (0 < len(value) <= len(str(maximum)) and value.isascii() and value.isdigit()
                and minimum <= int(value) <= maximum)

    def record_id(value: str) -> bool:
        return integer(value, minimum=1, maximum=2**63 - 1)

    def page(value: str) -> bool:
        return integer(value, minimum=0, maximum=10000)

    if name in {"home", "new"}:
        return not args
    if name == "mine":
        return len(args) == 1 and page(args[0])
    if name == "read":
        return (len(args) == 1 and record_id(args[0])
                or len(args) == 3 and record_id(args[0]) and args[1] in {"mine", "conversation"} and page(args[2]))
    if name in {"history", "conversation"}:
        return len(args) == 2 and record_id(args[0]) and page(args[1])
    if name in {"followup", "resolve"}:
        return len(args) == 1 and record_id(args[0])
    if name in {"reply_read", "followup_read"}:
        return len(args) in (1, 2) and record_id(args[0]) and (len(args) == 1 or page(args[1]))
    if name in {"confirm", "cancel"}:
        return (len(args) == 1 and len(args[0]) == 24 and args[0].isascii()
                and all(c.isalnum() or c in "-_" for c in args[0])
                and support_tickets.has_user_draft(user_id))
    return False


def _rights_callback(action: str, user_id: int) -> bool:
    return (consent.is_legal_action(action) or action in {"terms", "cancel_sub", "campaigns:off"}
            or _support_rights(action, user_id))


@dp.update.outer_middleware()
async def admission(handler, update: Update, data):
    if update.pre_checkout_query or (update.message and update.message.successful_payment) or update.business_connection:
        # Connection revocation must update the cache even when work slots are busy.
        return await handler(update, data)
    # Connected conversations carry ordinary chat traffic too. Ignore messages
    # without any locally detectable check material before spending a heavy slot.
    if update.business_message and not checkable_content(update.business_message):
        return None
    actual = update.callback_query or update.message or update.business_message or update.business_connection
    if actual is None:
        return await handler(update, data)
    msg = actual.message if isinstance(actual, CallbackQuery) else actual
    actor = getattr(actual, "from_user", None) or getattr(actual, "user", None)
    chat = getattr(msg, "chat", None)
    uid = getattr(actor, "id", None)
    cid = getattr(chat, "id", None)
    # A business update's private chat belongs to someone else's conversation.
    # Never send throttling feedback into it or classify it as a bot command.
    private = (not update.business_message and chat and chat.type == ChatType.PRIVATE
               and cid == uid and actor and not actor.is_bot)
    kind = "heavy" if update.business_message else "light"
    if private:
        if isinstance(actual, CallbackQuery):
            action = actual.data or ""
            if _rights_callback(action, uid) or (billing.is_admin(uid) and action.startswith(("admin", "support:", "campaigns:", "reviews:"))):
                kind = "control"
        elif isinstance(actual, Message):
            words = (actual.text or "").split(maxsplit=1)
            cmd = words[0].split("@",1)[0].lower() if words else ""
            if cmd in {"/terms", "/paysupport", "/legal", "/agreement", "/privacy"} or support_tickets.has_user_draft(uid):
                kind = "control"
    with traffic_guard.admit(uid, cid, kind=kind) as permit:
        if not permit.allowed:
            if permit.notify and private and isinstance(msg, Message):
                with suppress(TelegramAPIError):
                    if isinstance(actual, CallbackQuery):
                        await actual.answer(TEXTS[guess_lang(actor)]["slow"], show_alert=True)
                    else:
                        await msg.answer(TEXTS[guess_lang(actor)]["slow"])
            return None
        return await handler(update, data)


@dp.message.outer_middleware()
@dp.callback_query.outer_middleware()
async def require_captcha(handler, event, data):
    """Private ordinary actions require the current agreement and verified challenge.

    Payment settlement and support/data-rights contacts stay accessible.
    Group passive alerts contain no private user history; business owner's consent is separate.
    """
    callback = isinstance(event, CallbackQuery)
    message = event.message if callback else event
    user = event.from_user
    chat = getattr(message, "chat", None)
    private_actor = bool(user and not user.is_bot and chat and chat.type == ChatType.PRIVATE and chat.id == user.id)
    if callback and (not private_actor or not isinstance(message, Message)):
        await event.answer(safety_center.COPY[guess_lang(user)]["private_only"], show_alert=True)
        return None
    if not private_actor:
        if isinstance(event, Message) and event.successful_payment:
            data["lang"] = guess_lang(user)
            return await handler(event, data)
        if chat and chat.type == ChatType.PRIVATE:
            return None
        data["lang"] = guess_lang(user)
        return await handler(event, data)
    uid = user.id
    verified, saved_lang = await storage.get_user(uid)
    lang = saved_lang if saved_lang in TEXTS else guess_lang(user)
    data["lang"] = lang
    if isinstance(event, Message) and event.successful_payment:
        return await handler(event, data)
    action = (event.data or "") if callback else ""
    text = (event.text or "") if isinstance(event, Message) else ""
    # Only the explicit, message-bound erase confirmation can finish an erase.
    # A new command, message, or different screen abandons the previous request.
    if not callback or not action.startswith("safety:erase:"):
        safety_center.sessions.cancel_erase(uid)
    if callback:
        if not action.startswith("practice:"):
            practice_runs.pop(uid, None)
        if not action.startswith("support:"):
            support_tickets.cancel_input(uid)
        if not action.startswith("reviews:"):
            reviews.cancel_input(uid)
        if not action.startswith("campaigns:"):
            campaigns.cancel_pending(uid)
        if (not (action == "admin" or action.startswith("admin:")) or
                (admin.state.get(uid, {}).get("step") == "broadcast_confirm"
                 and not (action == "admin:send" or action.startswith("admin:send:")))):
            await admin.reset_state(message)
        safety_center.sessions.cancel_text(uid)
    elif text:
        words = text.split(maxsplit=1)
        command = words[0].split("@",1)[0].lower()
        if command.startswith("/"):
            practice_runs.pop(uid, None)
        if command in {"/terms", "/paysupport"}:
            return await handler(event, data)
        kind = consent.legal_command(text)
        if kind:
            support_tickets.cancel_input(uid)
            reviews.cancel_input(uid)
            campaigns.cancel_pending(uid)
            safety_center.sessions.cancel_text(uid)
            await admin.reset_state(message)
            await consent.prompt(message, uid, lang, kind=kind)
            return None
        if not verified and len(words)==2 and command=="/start" and words[1].startswith("ref_"):
            ref = words[1][4:]
            if ref.isascii() and ref.isdigit() and 0 < len(ref) <= 16:
                await storage.capture_referral(uid,int(ref))
    if callback and _rights_callback(action, uid):
        return await handler(event, data)
    accepted = await consent.has_accepted(uid)
    if not accepted:
        if isinstance(event, Message) and support_tickets.has_user_draft(uid):
            if await support_tickets.handle_input(event, lang):
                return None
        if callback:
            await event.answer()
        await consent.prompt(message, uid, lang)
        return None
    await storage.record_user_identity(uid, user.username)
    if not verified:
        if isinstance(event, Message) and support_tickets.has_user_draft(uid):
            if await support_tickets.handle_input(event, lang):
                return None
        if callback and action.startswith("captcha:"):
            return await handler(event, data)
        if callback:
            await event.answer()
            await send_captcha(message, uid, lang)
        else:
            await captcha_text(message, uid, lang, saved_lang)
        return None
    return await handler(event, data)


# ---------- результаты проверок ----------

def verdict_of(levels: set) -> str:
    return "danger" if "critical" in levels else "warning" if "warning" in levels else "safe"


def url_is_suspicious(r: CheckResult) -> bool:
    """Стоит ли вмешиваться в чужой разговор. Один редирект — ещё не повод."""
    passive_only = {"redirect_cross", "check_incomplete", "official_content"}
    return any(f.level == "critical" or (f.level == "warning" and f.code not in passive_only)
               for f in r.flags)


def file_is_suspicious(r: FileResult) -> bool:
    return file_has_risk_indicators(r)


def build_caption(head: list, reasons: list, tail: list) -> str:
    """Keep complete HTML lines within a Telegram photo caption (UTF-16 units)."""
    lines = list(head)
    size = len("\n".join(head + tail).encode("utf-16-le")) // 2
    for reason in reasons:
        units = len(reason.encode("utf-16-le")) // 2 + 1
        if size + units > 1024:
            continue
        lines.append(reason)
        size += units
    return "\n".join(lines + tail)


def reason_line(t: dict, title: str, code: str) -> str:
    why = t["why"].get(code)
    return f"• <b>{escape(title)}</b>" + (f"\n<i>{escape(why)}</i>" if why else "")


def format_url_result(r: CheckResult, lang: str) -> str:
    t = TEXTS[lang]
    head = [f"<b>{t[verdict_of({f.level for f in r.flags})]}</b>",
            f"<code>{escape(r.domain[:100] or t['d_unknown'])}</code>"]
    if r.threat_type:
        head.append(f"{t['threat']}: {t['threats'].get(r.threat_type, r.threat_type)}")
    if not r.official:
        filled = round(r.risk_score / 10)
        head.append(f"{t['risk']}: {'▰' * filled}{'▱' * (10 - filled)} {r.risk_score}/100")
    order = {"critical": 0, "warning": 1}
    reasons = [reason_line(t, t["url_flags"].get(f.code, f.text).format(**f.meta), f.code)
               for f in sorted(r.flags, key=lambda f: order.get(f.level, 2))]
    tail = []  # passive checks do not claim to follow the submitted URL
    return build_caption(head, reasons, tail)


def format_file_result(r: FileResult, lang: str) -> str:
    t = TEXTS[lang]
    title = t[verdict_of({level for level, _, _ in r.flags})]
    if not file_is_suspicious(r) and (r.inspection is None or not r.inspection.complete):
        title = t["file_flags"]["incomplete_title"]
    head = [f"<b>{title}</b>", f"<code>{escape(r.name[:100])}</code>"]
    _, size_label, type_label = file_context.LABELS[lang]
    if r.size >= 0:
        head.append(f"{size_label}: {r.size / 1024**2:.2f} MiB ({r.size:,} B)")
    if r.mime:
        head.append(f"{type_label}: {escape(file_context.clean_mime(r.mime))}")
    reasons = [reason_line(t, t["file_flags"][code].format(**meta), code) for _, code, meta in r.flags
               if code in t["file_flags"]]
    if r.inspection is not None and r.inspection.findings:
        for code, path in r.inspection.findings[:4]:
            label = t["file_flags"].get("archive_finding_" + code, code)
            reasons.append(f"• {escape(label)}: <code>{escape(path[:65])}</code>")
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
    return list(dict.fromkeys(u for u in found if isinstance(u, str) and u.lower().startswith(("http://", "https://"))))


def image_of(message: Message):
    """Фото или картинка файлом — там может быть QR-код."""
    if message.photo:
        return message.photo[-1]
    doc = message.document
    if doc and (doc.mime_type or "").startswith("image/"):
        return doc
    return None


def checkable_content(message: Message) -> bool:
    """Same local predicate for ordinary checks and passive business filtering."""
    return bool(message.photo or message.document or message.video or message.audio
                or message.voice or message.animation or message_urls(message)
                or scam_signs(message.text or message.caption))


async def url_report(url: str, lang: str):
    """(вердикт, подозрительно ли, подпись, что записать в историю, полный результат)."""
    result = await analyze_url(url, SB_KEY, VT_KEY)
    return (verdict_of({f.level for f in result.flags}), url_is_suspicious(result),
            format_url_result(result, lang), result.domain or TEXTS[lang]["d_unknown"], result)


async def reports(bot: Bot, message: Message, lang: str):
    """Все проверки одного сообщения по очереди."""
    t = TEXTS[lang]
    urls = message_urls(message)
    image = image_of(message)
    if image:
        codes, complete = [], False
        try:
            if (getattr(image, "file_size", None) or 0) <= MAX_IMAGE:
                async with QR_GATE:
                    with QRDownloadBuffer() as buf:
                        await asyncio.wait_for(bot.download(image.file_id, destination=buf), timeout=QR_DOWNLOAD_TIMEOUT)
                        codes, complete = await asyncio.to_thread(scan_qr, buf.getvalue())
        except Exception as exc:
            logger.warning("Could not read an image (%s)", type(exc).__name__)
        # Never echo decoded non-HTTP text back (it can contain codes or credentials).
        qr_hidden = {
            "ru":"QR содержит данные неизвестного типа; безопасность не подтверждена. Содержимое скрыто.",
            "en":"QR contains unverified data. Safety is not confirmed; contents are hidden.",
            "uk":"QR містить неперевірені дані. Безпека не підтверджена; вміст приховано.",
            "es":"El QR contiene datos no verificados. Su seguridad no está confirmada; contenido oculto.",
        }[lang]
        for content in codes[:3]:
            if content.lower().startswith("tg://login"):
                yield ("danger", True, build_caption(
                    [f"<b>{t['danger']}</b>"], [reason_line(t, t["tg_login"], "tg_login")], []), "QR tg://login", None)
            elif content.lower().startswith(("http://", "https://")):
                urls.append(content)
            elif is_private(message):
                yield ("warning", False, f"🔳 <b>{t['warning']}</b>\n{qr_hidden}", "QR", None)
        if is_private(message):
            if not complete or len(codes) > 3:
                yield (None, False, t["check_failed"], "", None)
            elif not codes and not urls and message.photo:
                yield (None, False, t["no_qr"], "", None)
    media = message.document or message.video or message.audio or message.voice or message.animation
    if media:
        result = await check_file(bot, message, VT_KEY, inspect_content=is_private(message) and not getattr(message, "business_connection_id", None))
        suspicious = file_is_suspicious(result)
        verdict = verdict_of({level for level, _, _ in result.flags})
        if not suspicious and (result.inspection is None or not result.inspection.complete):
            verdict = "unknown"
        yield (verdict, suspicious, format_file_result(result, lang), result.name, result)
    signs = scam_signs(message.text or message.caption)
    if signs:
        yield ("warning", True, build_caption(
            [f"<b>{t['warning']}: {t['scam_title']}</b>"],
            [reason_line(t, t["scam"][s], s) for s in signs], []), t["scam_title"], None)
    unique_urls = list(dict.fromkeys(urls))
    if is_private(message) and len(unique_urls) > 5:
        yield (None, False, t["check_failed"], "", None)
    for url in unique_urls[:5]:
        try:
            yield await url_report(url, lang)
        except Exception as exc:
            logger.warning("URL check failed (%s)", type(exc).__name__)
            if is_private(message):
                yield (None, False, t["check_failed"], "", None)


# ---------- кнопки и личные сообщения ----------

async def leave_private_input(message: Message) -> None:
    uid = message.from_user.id
    safety_center.sessions.cancel_text(uid)
    safety_center.sessions.cancel_erase(uid)
    practice_runs.pop(uid, None)
    support_tickets.cancel_input(uid)
    reviews.cancel_input(uid)
    campaigns.cancel_pending(uid)
    await admin.reset_state(message)


@dp.message(CommandStart())
async def cmd_start(message: Message, lang: str) -> None:
    if not safety_center.owns_private(message, message.from_user):
        return
    await leave_private_input(message)
    parts = (message.text or "").split(maxsplit=1)
    route = parts[1] if len(parts) == 2 else ""
    if route == "web_support":
        await support_tickets._show_home(message, lang)
        return
    if route == "web_reviews":
        await reviews._show_public(message, message.from_user.id, lang)
        return
    if route == "web_legal":
        await consent.prompt(message, message.from_user.id, lang, kind="intro")
        return
    if route == "web_receipts":
        try:
            page = await purchase_receipts.own_receipts(message.from_user.id)
        except PermissionError:
            await message.answer(purchase_receipts._copy(lang)["gated"])
            return
        await menu_ui.answer(message, purchase_receipts._format(page, lang),
                             reply_markup=purchase_receipts._markup(page, lang, None))
        return
    direct = {"web_file":"file", "web_qr":"qr", "web_settings":"settings",
              "web_protection":"protection", "web_history":"history"}
    await send_screen(message, direct.get(route, "menu"), lang)


PRIVATE_SHORTCUTS = {"check": "checks", "history": "history", "help": "helpdesk", "cancel": "menu"}
CHECK_SHORTCUT_TOOLS = {"link": "link", "file": "file", "qr": "qr", "text": "scam"}


def own_check_reply(message: Message) -> Message | None:
    """Only a concrete prior message submitted by the same private-chat actor."""
    source = message.reply_to_message
    actor = message.from_user
    if (not isinstance(source, Message) or not safety_center.owns_private(message, actor)
            or not safety_center.owns_private(source, actor)
            or source.chat.id != message.chat.id or source.from_user is None
            or source.from_user.id != actor.id or source.from_user.is_bot
            or message.business_connection_id or message.sender_business_bot
            or source.business_connection_id or source.sender_business_bot or source.sender_chat
            or not 0 < source.message_id < message.message_id):
        return None
    references = ([source.photo[-1]] if source.photo else []) + [
        media for media in (source.document, source.video, source.audio, source.voice, source.animation) if media is not None]
    for media in references:
        file_id = getattr(media, "file_id", None)
        size = getattr(media, "file_size", None)
        if (not isinstance(file_id, str) or not file_id or any(c.isspace() for c in file_id)
                or size is not None and (type(size) is not int or size < 0)):
            return None
    try:
        # Ordinary text still uses the explicit /check text tool, not an implicit recheck.
        return source if references or message_urls(source) else None
    except (AttributeError, TypeError, ValueError):
        return None


async def check_own_reply(message: Message, source: Message, bot: Bot, lang: str) -> None:
    # Same heavy admission, per-user cooldown, atomic reservation and file limits as a fresh input.
    uid = message.from_user.id
    with traffic_guard.admit(uid, message.chat.id, kind="heavy") as permit:
        if not permit.allowed:
            if permit.notify:
                await message.answer(TEXTS[lang]["slow"])
            return
        await _process_checks(source.as_(bot), bot, lang, True, allow_text_prompt=False)


@dp.message(Command(*PRIVATE_SHORTCUTS, ignore_case=True))
async def private_shortcut(message: Message, lang: str, command: CommandObject, bot: Bot) -> None:
    if not safety_center.owns_private(message, message.from_user):
        return
    await leave_private_input(message)
    name = command.command.lower()
    screen_name = PRIVATE_SHORTCUTS[name]
    notice = ""
    if name == "check":
        selection = (command.args or "").strip().casefold()
        if not selection and (message.reply_to_message is not None or message.external_reply is not None
                              or message.reply_to_story is not None):
            source = own_check_reply(message)
            if source is not None:
                await check_own_reply(message, source, bot, lang)
                return
            notice = TEXTS[lang]["shortcuts"]["reply_hint"]
        elif selection in CHECK_SHORTCUT_TOOLS:
            screen_name = CHECK_SHORTCUT_TOOLS[selection]
        elif selection:
            notice = TEXTS[lang]["shortcuts"]["check_hint"]
    elif name == "cancel":
        notice = TEXTS[lang]["shortcuts"]["cancelled"]
    await send_screen(message, screen_name, lang, notice=notice)
    if screen_name == "scam":
        safety_center.sessions.arm_text(message.from_user.id)


@dp.callback_query(F.data.startswith("screen:"))
async def on_screen(call: CallbackQuery, lang: str) -> None:
    c = safety_center.COPY[lang]
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(c["private_only"], show_alert=True)
        return
    name = call.data.split(":", 1)[1]
    if name not in safety_center.SCREEN_NAMES | {"menu", "credits", "connect", "lang", "guide", "link", "file", "qr", "help"}:
        await call.answer(c["stale"], show_alert=True)
        return
    user_id = call.from_user.id
    safety_center.sessions.cancel_text(user_id)
    await call.answer()
    await show(call.message, lang, *await screen_for(user_id, name, lang))
    if name == "scam":
        safety_center.sessions.arm_text(user_id)


@dp.callback_query(F.data.startswith("safety:"))
async def on_safety(call: CallbackQuery, lang: str) -> None:
    c, t = safety_center.COPY[lang], TEXTS[lang]
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(c["private_only"], show_alert=True)
        return
    uid = call.from_user.id
    selected = safety_center.parse_incident(call.data)
    if selected:
        safety_center.sessions.cancel_text(uid)
        topic, mask = selected
        picture, caption, rows = safety_center.incident(lang, topic, mask)
        await call.answer()
        await show(call.message, lang, picture, caption, keyboard(*rows))
        return
    parts = call.data.split(":")
    if len(parts) != 4 or parts[:2] != ["safety", "erase"] or parts[2] not in {"yes", "no"}:
        await call.answer(c["stale"], show_alert=True)
        return
    if not safety_center.sessions.consume_erase(uid, call.message.message_id, parts[3]):
        await call.answer(c["stale"], show_alert=True)
        return
    await call.answer()
    if parts[2] == "yes":
        await storage.clear_history(uid)
        result = c["erase_done"]
    else:
        result = c["erase_cancel"]
    markup = keyboard([(c["btn_privacy"], "screen:privacy"), (t["btn_menu"], "screen:menu")])
    try:
        edited = await call.message.edit_text(result, reply_markup=markup)
        await menu_ui.displayed(call.message, edited)
    except TelegramBadRequest:
        await menu_ui.answer(call.message, result, reply_markup=markup)


@dp.callback_query(F.data == "mode")
async def on_mode(call: CallbackQuery, lang: str) -> None:
    mode = "me" if await storage.get_alert_mode(call.from_user.id) == "chat" else "chat"
    await storage.save_user(call.from_user.id, "alert_mode", mode)
    await call.answer()
    await show(call.message, lang, *await screen_for(call.from_user.id, "connect", lang))


@dp.callback_query(F.data == "menu_new")
async def on_menu_new(call: CallbackQuery, lang: str) -> None:
    # новое сообщение, чтобы результат проверки остался в чате
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(safety_center.COPY[lang]["private_only"], show_alert=True)
        return
    safety_center.sessions.cancel_text(call.from_user.id)
    await call.answer()
    await admin.reset_state(call.message)
    await send_screen(call.message, "menu", lang, call.from_user.id)


@dp.callback_query(F.data.startswith("lang:"))
async def on_lang(call: CallbackQuery) -> None:
    lang = call.data.split(":", 1)[1]
    if lang not in TEXTS:
        await call.answer("Language unavailable", show_alert=True)
        return
    await storage.save_user(call.from_user.id, "lang", lang)
    await call.answer(TEXTS[lang]["lang_saved"])
    await show(call.message, lang, *await screen_for(call.from_user.id, "menu", lang))


@dp.callback_query(F.data.startswith("guide:"))
async def on_guide(call: CallbackQuery, lang: str) -> None:
    t = TEXTS[lang]
    raw = call.data.split(":", 1)[1]
    if not raw.isascii() or not raw.isdigit() or len(raw)>3 or not 0 <= int(raw) < len(t["guides"]):
        await call.answer(safety_center.COPY[lang]["stale"], show_alert=True)
        return
    index = int(raw)
    await call.answer()
    following = (index + 1) % len(t["guides"])
    await show(call.message, lang, "guide", t["guides"][index][1], keyboard(
        [(t["btn_next"], f"guide:{following}")],
        [(t["btn_back"], "screen:guide"), (t["btn_menu"], "screen:menu")]))


@dp.callback_query(F.data.in_({"history", "history_clear", *history_export.ACTIVITY_CALLBACKS}))
async def on_history(call: CallbackQuery, lang: str) -> None:
    c = safety_center.COPY[lang]
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(c["private_only"], show_alert=True)
        return
    uid = call.from_user.id
    if call.data in history_export.ACTIVITY_CALLBACKS and (not isinstance(call.message, Message) or uid >= 2**52):
        await call.answer(c["private_only"], show_alert=True)
        return
    safety_center.sessions.cancel_text(uid)
    await call.answer()
    if call.data in history_export.ACTIVITY_CALLBACKS:
        await show(call.message, lang, *await history_export.activity_screen(uid, lang, call.data))
        return
    if call.data == "history_clear":
        token = safety_center.sessions.request_erase(uid)
        yes_action = f"safety:erase:yes:{token}"
        sent = await call.message.answer(c["erase_prompt"], reply_markup=keyboard(
            [(c["btn_erase_yes"], yes_action)],
            [(c["btn_erase_no"], f"safety:erase:no:{token}")], danger=yes_action))
        safety_center.sessions.bind_erase(uid, token, sent.message_id)
        await menu_ui.displayed(call.message, sent)
        return
    await show(call.message, lang, *await history_screen(uid, lang))


async def history_screen(uid: int, lang: str) -> tuple:
    t, c = TEXTS[lang], safety_center.COPY[lang]
    counts, last = await storage.history(uid)
    lines = [t["history"], ""]
    if last:
        total = max(sum(counts.values()), len(last))
        lines.append(c["history_summary"].format(total=total, shown=len(last)))
        by_verdict = dict.fromkeys(ICONS, 0)
        for verdict, count in counts.items():
            by_verdict[verdict if verdict in ICONS else "unknown"] += count
        lines.append("   ".join(f"{icon} {by_verdict[v]}" for v, icon in ICONS.items()))
        lines.append("")
        lines += [f"{ICONS.get(v, '⚪')} <code>{escape(history_export.display_target(target, lang))}</code> · "
                  f"{history_export.display_date(created)}" for target, v, created in last]
    else:
        lines.append(t["history_empty"])
    rows = [[(history_export.activity_button(lang), history_export.ACTIVITY_CALLBACK)]]
    if last:
        rows.extend([[(history_export.report_button(lang), history_export.REPORT_CALLBACK),
                      (c["btn_history_export"], "history:export")],
                     [(t["btn_clear"], "history_clear")]])
    else:
        rows.insert(0, [(c["btn_checks"], "screen:checks")])
    return "history", "\n".join(lines), keyboard(*rows, safety_center.navigation(lang, "privacy"))


def quiz_screen(lang: str, number: int, score: int, note: str = "") -> tuple:
    t = TEXTS[lang]
    if number >= len(QUIZ):
        picture = "safe" if score >= len(QUIZ) - 1 else "warning"
        text = f"{note}\n\n{t['quiz_done'].format(score=score, total=len(QUIZ))}"
        return picture, text, keyboard([(t["btn_again"], "quiz:0:0")], [(t["btn_menu"], "screen:menu")])
    options, _ = QUIZ[number]
    text = t["quiz"].format(n=number + 1, total=len(QUIZ))
    rows = [[(option, f"answer:{number}:{score}:{i}")] for i, option in enumerate(options)]
    return "guide", f"{note}\n\n{text}".strip(), keyboard(*rows, [(t["btn_back"], "screen:menu")])


@dp.callback_query(F.data.startswith("quiz:"))
async def on_quiz(call: CallbackQuery, lang: str) -> None:
    if call.data != "quiz:0:0":
        await call.answer(safety_center.COPY[lang]["stale"], show_alert=True)
        return
    await call.answer()
    await show(call.message, lang, *quiz_screen(lang, 0, 0))


@dp.callback_query(F.data.startswith("answer:"))
async def on_answer(call: CallbackQuery, lang: str) -> None:
    parts = call.data.split(":")[1:]
    if len(parts)!=3 or any(not v.isascii() or not v.isdigit() or len(v)>3 for v in parts):
        await call.answer(safety_center.COPY[lang]["stale"], show_alert=True)
        return
    number, score, choice = map(int, parts)
    if not (0 <= number < len(QUIZ) and 0 <= score <= number and 0 <= choice < len(QUIZ[number][0])):
        await call.answer(safety_center.COPY[lang]["stale"], show_alert=True)
        return
    await call.answer()
    t = TEXTS[lang]
    right = QUIZ[number][1] == choice
    note = f"{t['quiz_right' if right else 'quiz_wrong']} {t['quiz_why'][number]}"
    await show(call.message, lang, *quiz_screen(lang, number + 1, score + right, note))


def practice_screen(lang: str, run: PracticeRun) -> tuple:
    t = TEXTS[lang]
    copy = t["practice"]
    total = len(PRACTICE_CORRECT)
    n = run.question
    nav = safety_center.navigation(lang, "help")
    if n == total:
        return "guide", copy["finish"].format(score=run.score, total=total), keyboard(
            [(t["btn_again"], "practice:start")], nav, primary="practice:start")
    question, answers, reason = copy["items"][n]
    primary = None
    if run.choice is None:
        caption = copy["intro"].format(n=n + 1, total=total, question=question)
        rows = [[(label, f"practice:answer:{run.token}:{n}:{i}")] for i, label in enumerate(answers)]
    else:
        correct = run.choice == PRACTICE_CORRECT[n]
        caption = copy["feedback"].format(title=copy["right" if correct else "wrong"],
                                         question=question, reason=reason, score=run.score, n=n + 1)
        primary = f"practice:next:{run.token}:{n}"
        rows = [[(copy["finish_button"] if n + 1 == total else copy["next"], primary)]]
    return "guide", caption, keyboard(*rows, nav, primary=primary)


@dp.callback_query(F.data.startswith("practice:"))
async def on_practice(call: CallbackQuery, lang: str) -> None:
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(safety_center.COPY[lang]["private_only"], show_alert=True)
        return
    uid = call.from_user.id
    action = call.data
    now = time.monotonic()
    run = practice_runs.get(uid)
    if run and run.expires <= now:
        practice_runs.pop(uid, None)
        run = None
    if action == "practice:start":
        if run and run.message_id == 0:
            await call.answer()
            return
        updated = PracticeRun(secrets.token_urlsafe(12), now + PRACTICE_TTL)
    else:
        # A step must belong to this actor, the current bot screen and the live run.
        stale = TEXTS[lang]["practice"]["expired"]
        parts = action.split(":")
        if (run is None or run.message_id != call.message.message_id
                or menu_ui.screens.get((call.bot.id, uid)) != run.message_id
                or len(parts) < 4 or parts[2] != run.token or parts[3] != str(run.question)):
            await call.answer(stale, show_alert=True)
            return
        if len(parts) == 5 and parts[1] == "answer" and run.choice is None and parts[4] in ("0", "1", "2"):
            choice = int(parts[4])
            updated = replace(run, choice=choice, score=run.score + (choice == PRACTICE_CORRECT[run.question]))
        elif len(parts) == 4 and parts[1] == "next" and run.choice is not None:
            updated = replace(run, question=run.question + 1, choice=None)
        else:
            await call.answer(stale, show_alert=True)
            return

    # Reserve synchronously before Telegram I/O; duplicate concurrent answers cannot add points.
    pending = replace(updated, message_id=0)
    practice_runs[uid] = pending
    practice_runs.move_to_end(uid)
    while len(practice_runs) > PRACTICE_MAX:
        practice_runs.popitem(last=False)
    try:
        await call.answer()
        if practice_runs.get(uid) is not pending:
            return
        await show(call.message, lang, *practice_screen(lang, pending))
    except BaseException:
        if practice_runs.get(uid) is pending:
            practice_runs.pop(uid, None)
        raise
    if practice_runs.get(uid) is pending:
        message_id = menu_ui.screens.get((call.bot.id, uid))
        if pending.question == len(PRACTICE_CORRECT) or not message_id:
            practice_runs.pop(uid, None)
        else:
            practice_runs[uid] = replace(pending, message_id=message_id)


# ---------- отчёт, Premium и оплата ----------

def too_fast(user_id: int) -> bool:
    if billing.is_admin(user_id):
        return False
    now = time.monotonic()
    for _ in range(8):
        if not recent or now - next(iter(recent.values()))[-1] < 60:
            break
        recent.popitem(last=False)
    if user_id not in recent and len(recent) >= 4096:
        return True
    times = recent.setdefault(user_id, deque())
    while times and now - times[0] > 60:
        times.popleft()
    if len(times) >= RATE_LIMIT:
        return True
    times.append(now)
    recent.move_to_end(user_id)
    return False


def remember(result: CheckResult, user_id: int) -> int:
    now = time.monotonic()
    for key in list(report_cache):
        if report_cache[key][1] <= now:
            report_cache.pop(key, None)
    key = secrets.randbits(64)
    while key in report_cache:
        key = secrets.randbits(64)
    report_cache[key] = (user_id, now + 900, result)
    while len(report_cache) > 1000:
        report_cache.pop(next(iter(report_cache)))
    return key


def get_remembered(key: int, user_id: int):
    entry = report_cache.get(key)
    if entry is None:
        return None
    if entry[1] <= time.monotonic():
        report_cache.pop(key, None)
        return None
    return entry[2] if entry[0] == user_id else None


def format_details(r: CheckResult, lang: str) -> str:
    t = TEXTS[lang]
    unknown = t["d_unknown"]
    ssl = unknown if r.ssl_valid is None else (
        f"✅ {escape(r.ssl_issuer or '')}, {r.ssl_days_left} {t['d_ssl_days']}" if r.ssl_valid else "❌")
    lines = [t["details_title"], "",
             f"{t['d_domain']}: <code>{escape(r.domain[:100])}</code>",
             f"{t['d_age']}: {r.domain_age if r.domain_age is not None else unknown}",
             f"{t['d_ip']}: <code>{r.ip or unknown}</code>",
             f"{t['d_ssl']}: {ssl}"]
    chain = r.redirect_chain + [r.final_url]
    if len(chain) > 1:
        lines += ["", f"<b>{t['d_redirects']}</b>"]
        lines += [f"{i}. {escape(url[:80])}" for i, url in enumerate(chain[:5], 1)]
    names = {"urlhaus": "URLhaus", "urlscan": "urlscan.io", "safe_browsing": "Google Safe Browsing",
             "virustotal": "VirusTotal"}
    lines += ["", f"<b>{t['d_sources']}</b>"]
    for key, name in names.items():
        data = r.reputation.get(key)
        if data is None:
            state = unknown
        else:
            bad = data.get("listed") or data.get("malicious") or data.get("suspicious") or data.get("matches") or data.get("phishing")
            state = f"🔴 {t['d_listed']}" if bad else f"🟢 {t['d_clean']}"
        lines.append(f"{name}: {state}")
    return "\n".join(lines)


def premium_plan_label(lang: str, months: int) -> str:
    t = PREMIUM_TEXTS[lang]
    price = billing.plan_price(months)
    label = f"{t['terms'][months]} · {price} ⭐"
    return label if billing.plan_available(months) else f"{label} · {t['unavailable_short']}"


def premium_plan_rows(lang: str) -> list:
    """Pair short purchasable terms; show unavailable terms in their own row."""
    if not billing.enabled():
        return []
    rows, pair = [], []
    for months in billing.TERMS:
        price = billing.plan_price(months)
        available = billing.plan_available(months)
        button = (premium_plan_label(lang, months),
                  f"premium_buy:{months}:{price}" if available else "premium_unavailable")
        if available:
            pair.append(button)
            if len(pair) == 2:
                rows.append(pair)
                pair = []
        else:
            if pair:
                rows.append(pair)
                pair = []
            rows.append([button])
    if pair:
        rows.append(pair)
    return rows


async def send_premium(message: Message, user_id: int, lang: str) -> None:
    t, pt = TEXTS[lang], PREMIUM_TEXTS[lang]
    copy = t["account"]
    status = await billing.account_status(user_id)
    active = has_premium_term(user_id, status)
    legacy = await payment_store.legacy_cancel_candidates(user_id)
    # Existing payment receipts remain reachable when new sales are switched off.
    rows = premium_plan_rows(lang)
    if legacy:
        rows.append([(pt["cancel"], "cancel_sub")])
    review_label = safety_center.COPY[lang]["btn_reviews"]
    rows += [[(purchase_receipts.receipt_button(lang), "receipts:home")],
             [(review_label, "reviews:home"), (t["btn_invite"], "invite")],
             [(t["btn_terms"], "terms")], safety_center.navigation(lang, "account_hub")]
    usage_text = account_usage_text(user_id, lang, status)
    if active or legacy or not billing.enabled():
        caption = f"{copy['manage_title']}\n\n{usage_text}"
        if active and billing.enabled():
            caption += "\n\n" + copy["extend"]
    elif status.remaining is None:
        caption = f"<b>{copy['plans']}</b>\n\n{usage_text}"
    else:
        caption = t["premium"].format(free=status.daily_limit, status=usage_text)
    caption += "\n\n" + (pt["note"] if billing.enabled() else pt["free"])
    if legacy:
        caption += "\n\n" + pt["terms_legacy"]
    if billing.enabled() and not all(billing.plan_available(m) for m in billing.TERMS):
        caption += "\n\n" + pt["unavailable"].format(limit=billing.MAX_INVOICE_STARS)
    await show(message, lang, "premium", caption, keyboard(*rows))


@dp.callback_query(F.data == "premium")
async def on_premium(call: CallbackQuery, lang: str) -> None:
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(PREMIUM_TEXTS[lang]["private"], show_alert=True)
        return
    await call.answer()
    await send_premium(call.message, call.from_user.id, lang)


@dp.callback_query(F.data == "premium_unavailable")
async def on_premium_unavailable(call: CallbackQuery, lang: str) -> None:
    await call.answer(PREMIUM_TEXTS[lang]["unavailable"].format(limit=billing.MAX_INVOICE_STARS), show_alert=True)


@dp.callback_query(F.data.startswith("premium_buy:"))
async def on_premium_buy(call: CallbackQuery, lang: str) -> None:
    pt = PREMIUM_TEXTS[lang]
    if not call.message or not is_private(call.message) or call.message.chat.id != call.from_user.id:
        await call.answer(pt["private"], show_alert=True)
        return
    try:
        _, months_s, price_s = call.data.split(":")
        months, price = int(months_s), int(price_s)
    except (ValueError, TypeError):
        await call.answer(pt["changed"], show_alert=True)
        return
    if not billing.plan_available(months) or price != billing.plan_price(months):
        await call.answer(pt["changed"], show_alert=True)
        return
    user_id = call.from_user.id
    try:
        storage.premium_expiry(max(time.time(), await storage.premium_until(user_id)), months, "months")
    except ValueError:
        await call.answer(pt["changed"], show_alert=True)
        return
    await call.answer()
    payload = await payment_store.create_invoice(user_id, months, price)
    term = pt["terms"][months]
    try:
        await call.message.answer_invoice(
            title="AntiScam Premium", description=pt["description"].format(term=term),
            payload=payload, currency="XTR", provider_token="", start_parameter="premium",
            prices=[LabeledPrice(label=f"Premium · {term}", amount=price)])
    except TelegramAPIError:
        logger.exception("Could not create prepaid Premium invoice")
        await call.message.answer(pt["changed"])


@dp.callback_query(F.data == "invite")
async def on_invite(call: CallbackQuery, lang: str) -> None:
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(safety_center.COPY[lang]["private_only"], show_alert=True)
        return
    await call.answer()
    progress = await storage.referral_progress(call.from_user.id)
    copy = TEXTS[lang]["account"]
    link = f"https://t.me/{bot_username}?start=ref_{call.from_user.id}"
    text = "\n\n".join((referral_details(lang, progress), copy["invite_note"],
                         f"{copy['invite_link']}:\n<code>{escape(link)}</code>"))
    markup = keyboard(safety_center.navigation(lang, "account_hub"))
    markup.inline_keyboard.insert(0, [InlineKeyboardButton(
        text=copy["copy_invite"], copy_text=CopyTextButton(text=link))])
    await show(call.message, lang, "premium", text, markup)


async def notify_referrer(bot: Bot, referral) -> None:
    if referral is None:
        return
    _, lang = await storage.get_user(referral.inviter_id)
    t = TEXTS[lang if lang in TEXTS else "ru"]
    if referral.awarded_until is not None:
        date = datetime.fromtimestamp(referral.awarded_until, timezone.utc).strftime("%d.%m.%Y")
        text = t["invited_reward"].format(date=date)
    else:
        text = t["invited"].format(progress=referral.progress, goal=billing.REFERRAL_GOAL,
                                   until_next=referral.until_next)
    with suppress(TelegramAPIError):
        await bot.send_message(referral.inviter_id, text)


def terms_text(lang: str) -> str:
    t, pt = TEXTS[lang], PREMIUM_TEXTS[lang]
    # Localized safety, privacy and support disclosures.
    general_terms = t["terms"].format(support=escape(billing.SUPPORT or t["support_default"]))
    lines = [pt["terms_title"], "", "• " + pt["terms_intro"]]
    if billing.enabled():
        lines.extend(premium_plan_label(lang, months) for months in billing.TERMS)
        if not all(billing.plan_available(m) for m in billing.TERMS):
            lines.append(pt["unavailable"].format(limit=billing.MAX_INVOICE_STARS))
    else:
        lines.append(pt["free"])
    lines += ["• " + pt["terms_legacy"], general_terms]
    return "\n".join(lines)


@dp.callback_query(F.data == "terms")
async def on_terms(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    text = terms_text(lang)
    if len(text.encode("utf-16-le")) // 2 > 1024:
        await menu_ui.answer(call.message, text, reply_markup=back_kb(lang), disposable=False)
    else:
        await show(call.message, lang, "guide", text, back_kb(lang))


@dp.message(Command("terms", "paysupport"))  # эти команды Telegram требует от платных ботов
async def cmd_terms(message: Message, lang: str) -> None:
    if safety_center.owns_private(message, message.from_user):
        uid = message.from_user.id
        support_tickets.cancel_input(uid)
        reviews.cancel_input(uid)
        campaigns.cancel_pending(uid)
        safety_center.sessions.cancel_text(uid)
        await admin.reset_state(message)
        label = {"ru":"Поддержка", "en":"Support", "uk":"Підтримка", "es":"Soporte"}[lang]
        rows = [[(label, "support:home")]]
        if await payment_store.legacy_cancel_candidates(uid):
            rows.append([(PREMIUM_TEXTS[lang]["cancel"], "cancel_sub")])
        await message.answer(terms_text(lang), reply_markup=keyboard(*rows))
    else:
        await message.answer(terms_text(lang))


@dp.callback_query(F.data.startswith("details:"))
async def on_details(call: CallbackQuery, lang: str) -> None:
    if not safety_center.owns_private(call.message, call.from_user):
        await call.answer(safety_center.COPY[lang]["private_only"], show_alert=True)
        return
    await call.answer()
    uid = call.from_user.id
    raw_key = call.data.split(":", 1)[1]
    result = get_remembered(int(raw_key), uid) if raw_key.isascii() and raw_key.isdigit() and len(raw_key) <= 20 else None
    if result is None:
        await call.message.reply(TEXTS[lang]["details_gone"],
                                 reply_markup=result_navigation(uid, lang, None, False, detailed=False))
        return
    if not await billing.is_premium(uid):
        await send_premium(call.message, uid, lang)
        return
    text = format_details(result, lang)
    verdict = verdict_of({flag.level for flag in result.flags})
    await call.message.reply(text, reply_markup=result_navigation(uid, lang, verdict, url_is_suspicious(result),
                                                                  result, detailed=False))


@dp.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery) -> None:
    user_id = query.from_user.id
    verified, lang = await storage.get_user(user_id)
    lang = lang if lang in PREMIUM_TEXTS else guess_lang(query.from_user)
    ok = False
    if query.currency == "XTR":
        accepted = await consent.has_accepted(user_id)
        if query.invoice_payload == "premium":
            if (verified and accepted) or await payment_store.legacy_cancel_candidates(user_id):
                ok = await payment_store.approve_legacy(user_id, query.total_amount, billing.legacy_price())
        elif verified and accepted:
            quote = await payment_store.invoice(query.invoice_payload, unpaid_only=True)
            if quote and quote[0] == user_id and quote[2] == query.total_amount:
                months = quote[1]
                ok = billing.plan_available(months) and billing.plan_price(months) == quote[2]
                if ok:
                    try:
                        storage.premium_expiry(max(time.time(), await storage.premium_until(user_id)), months, "months")
                    except ValueError:
                        ok = False
    if ok and query.invoice_payload != "premium":
        ok = await payment_store.approve_prepaid(query.invoice_payload, user_id, query.total_amount)
    await query.answer(ok=ok, error_message=None if ok else PREMIUM_TEXTS[lang]["changed"])


@dp.message(F.successful_payment)
async def on_payment(message: Message, lang: str) -> None:
    payment, user_id = message.successful_payment, message.from_user.id
    charge = payment.telegram_payment_charge_id
    until = None
    try:
        if payment.currency == "XTR":
            if payment.invoice_payload == "premium":
                expires = payment.subscription_expiration_date or time.time() + billing.PERIOD
                try:
                    datetime.fromtimestamp(expires, timezone.utc)
                except (OverflowError, OSError, TypeError, ValueError):
                    pass
                else:
                    until = await payment_store.accept_legacy(
                        user_id, payment.total_amount, charge, expires, bool(payment.is_first_recurring), billing.legacy_price())
            elif not (payment.is_recurring or payment.is_first_recurring or payment.subscription_expiration_date):
                until = await payment_store.accept_prepaid(
                    payment.invoice_payload, user_id, payment.total_amount, charge)
    except ValueError:
        # An expiry can become unrepresentable between a valid pre-checkout and receipt
        # if a manual grant was applied concurrently. Reconcile this receipt explicitly.
        logger.exception("Could not apply the paid Premium duration")
    if until is None:
        if await payment_store.already_applied(charge, user_id, payment.total_amount):
            return
        await payment_store.record_unverified(charge, user_id, payment.currency, payment.total_amount, payment.invoice_payload)
        logger.error("Received unverified Premium payment for user %s; receipt retained for review", user_id)
        pt = PREMIUM_TEXTS[lang]
        support = escape(billing.SUPPORT or TEXTS[lang]["support_default"])
        await message.answer(pt["invalid_payment"].format(support=support))
        return
    date = f"{datetime.fromtimestamp(until, timezone.utc):%d.%m.%Y}"
    await send_sticker(message, "safe")
    review_label = {"ru":"Оставить отзыв о покупке", "en":"Review your purchase", "uk":"Відгук про покупку", "es":"Valorar tu compra"}[lang]
    await message.answer(TEXTS[lang]["paid"].format(date=date),
                         reply_markup=keyboard([(review_label, "reviews:home")], [(TEXTS[lang]["btn_menu"], "menu_new")]))


@dp.callback_query(F.data == "cancel_sub")
async def on_cancel_sub(call: CallbackQuery, lang: str) -> None:
    candidates = await payment_store.legacy_cancel_candidates(call.from_user.id)
    pt = PREMIUM_TEXTS[lang]
    if not candidates:
        await call.answer(pt["no_cancel"], show_alert=True)
        return
    canceled = 0
    for charge_id in candidates:
        try:
            ok = await call.bot.edit_user_star_subscription(
                user_id=call.from_user.id, telegram_payment_charge_id=charge_id, is_canceled=True)
        except TelegramAPIError:
            logger.info("Legacy subscription cancellation was not confirmed")
            continue
        if ok:
            await payment_store.mark_legacy_canceled(charge_id)
            canceled += 1
    text = (TEXTS[lang]["sub_canceled"] if canceled == len(candidates) else
            pt["cancel_partial"] if canceled else pt["cancel_failed"])
    await call.answer(text, show_alert=True)


@dp.errors()
async def on_error(event: ErrorEvent) -> bool:
    logger.error("Update failed (%s)", type(event.exception).__name__)
    update = event.update
    source = update.message or update.callback_query
    if source and source.from_user:
        lang = guess_lang(source.from_user)
        with suppress(TelegramAPIError):
            if update.callback_query:
                await source.answer(TEXTS[lang]["error"])
            elif is_private(source):
                await source.answer(TEXTS[lang]["error"])
    return True


@dp.message()
async def on_message(message: Message, bot: Bot, lang: str) -> None:
    private = is_private(message)
    if not message.from_user or message.from_user.is_bot:
        return
    if private and await admin.handle_input(message):
        return
    if private and await support_tickets.handle_input(message, lang):
        return
    if private and await reviews.handle_input(message, lang):
        return
    explicit_text = private and safety_center.sessions.text_pending(message.from_user.id)
    if not explicit_text and not checkable_content(message):
        if private:
            await send_screen(message, "menu", lang)
        return
    # Admit expensive work before debiting quota or signalling that the check started.
    with traffic_guard.admit(message.from_user.id, message.chat.id, kind="heavy") as permit:
        if not permit.allowed:
            if private and permit.notify:
                await message.answer(TEXTS[lang]["slow"])
            return
        await _process_checks(message, bot, lang, private)


async def send_quota_notice(message: Message, user_id: int, lang: str) -> None:
    """A denied reservation never starts a scan, even if access changes before rendering."""
    t, c = TEXTS[lang], safety_center.COPY[lang]
    copy = t["account"]
    status = await billing.account_status(user_id)
    exhausted = status.remaining is not None and status.remaining == 0
    offer = exhausted and billing.enabled() and any(billing.plan_available(m) for m in billing.TERMS)
    rows = []
    if exhausted:
        title = copy["limit_title"]
        note = copy["limit_note" if offer else "limit_note_no_sales"]
        if offer:
            rows.append([(copy["buy"], "premium")])
    else:
        title = copy["access_changed_title"]
        note = copy["access_changed"]
        rows.append([(t["scan_next"]["repeat"], "screen:checks")])
    rows.append([(c["btn_account"], "screen:account_hub"), (t["btn_menu"], "menu_new")])
    caption = "\n\n".join((title, account_usage_text(user_id, lang, status), note))
    primary = "screen:account_hub" if exhausted else "screen:checks"
    sent = await send_picture(message.answer_photo, lang, "menu", caption, keyboard(*rows, primary=primary))
    await menu_ui.displayed(message, sent)


def result_incomplete(verdict: str | None, result) -> bool:
    if verdict in {None, "unknown"}:
        return True
    if isinstance(result, FileResult):
        return result.inspection is None or not result.inspection.complete
    if isinstance(result, CheckResult):
        return any(f.code in {"check_incomplete", "official_content"} for f in result.flags)
    return False


def observed_file_digest(result: FileResult) -> str | None:
    digest = result.sha256
    return digest if isinstance(digest, str) and file_context.SHA256.fullmatch(digest) else None


def private_file_observation(lang: str, result: FileResult) -> list[str]:
    """Describe available scanner output; never compute another hash or contact a provider."""
    copy = TEXTS[lang]["file_observation"]
    digest = observed_file_digest(result)
    scan = result.inspection
    scope = ("complete" if scan.complete else "partial") if scan is not None else (
        "hash_metadata" if digest else "metadata")
    lines = [copy["coverage"].format(scope=copy[scope])]
    if not digest:
        lines.append(copy["hash_missing"])
        return lines
    lines.append(f"SHA-256: <code>{digest}</code>")
    stats = result.vt_stats if isinstance(result.vt_stats, dict) else {}
    counts = [f"{copy[key]}: {value}"
              for key in ("malicious", "suspicious", "phishing", "harmless", "undetected", "timeout")
              if type(value := stats.get(key)) is int and 0 <= value <= 100000]
    lines.append(copy["reputation"].format(counts=" · ".join(counts)) if counts else copy["reputation_unknown"])
    return lines


def private_result_caption(lang: str, verdict: str | None, result, text: str) -> str:
    """Explain scope and observed facts in private; passive group/business copy stays unchanged."""
    copy = TEXTS[lang]["scan_next"]
    blocks = []
    if isinstance(result, FileResult):
        blocks.append(private_file_observation(lang, result))
        if result_incomplete(verdict, result):
            blocks.append([copy["incomplete_file"]])
        elif verdict == "safe":
            blocks.append([copy["safe_scope"]])
    elif isinstance(result, CheckResult) and result_incomplete(verdict, result):
        blocks.append([copy["incomplete_link"]])
    # Preserve the report and every complete HTML line near Telegram's real caption boundary.
    # A long report never loses a warning or gets truncated to make room for supplementary facts.
    for block in blocks:
        added = False
        for line in block:
            candidate = text + ("\n" if added else "\n\n") + line
            if len(candidate.encode("utf-16-le")) // 2 <= 1024:
                text = candidate
                added = True
    return text


def result_navigation(user_id: int, lang: str, verdict: str | None, suspicious: bool, result=None,
                      *, detailed: bool = True) -> InlineKeyboardMarkup:
    """A read-only follow-up choice, with the original result preserved in chat."""
    t = TEXTS[lang]
    copy = t["scan_next"]
    rows = []
    secondary = []
    if suspicious or verdict == "danger":
        secondary.append((copy["respond"], "screen:safety"))
    if result_incomplete(verdict, result) or (verdict == "warning" and not suspicious):
        if isinstance(result, FileResult):
            secondary.append((copy["explain_file"], "screen:file_report_key"))
        else:
            secondary.append((copy["explain_other"], "screen:result_key"))
    if detailed and isinstance(result, CheckResult) and not result.official:
        rows.append([(t["btn_details"], f"details:{remember(result, user_id)}")])
    if secondary:
        rows.append(secondary)
    rows.append([(copy["repeat"], "screen:checks"), (t["btn_menu"], "menu_new")])
    primary = ("screen:safety" if suspicious or verdict == "danger"
               else secondary[0][1] if secondary and verdict is not None
               else "screen:checks")
    markup = keyboard(*rows, primary=primary)
    if detailed and isinstance(result, FileResult):
        if miniapp_url:
            token = file_context.contexts.put(user_id, result)
            markup.inline_keyboard.insert(0, [InlineKeyboardButton(
                text=file_context.LABELS[lang][0], web_app=WebAppInfo(url=miniapp_url + "?file=" + token))])
        elif digest := observed_file_digest(result):
            markup.inline_keyboard.insert(0, [InlineKeyboardButton(
                text=t["file_observation"]["copy_hash"], copy_text=CopyTextButton(text=digest))])
    return markup


def private_report_kind(result, target: str, *, qr_image: bool, text_links: bool) -> str | None:
    """Record provenance only when the private input and actual report establish it."""
    if isinstance(result, FileResult):
        return "file"
    if isinstance(result, CheckResult):
        if not qr_image:
            return "link"
        # reports() merges and deduplicates caption and decoded QR URLs; without
        # per-URL provenance in the existing result tuple, a mixed source is unknown.
        return None if text_links else "qr"
    if result is None and qr_image and target in {"QR", "QR tg://login"}:
        # These are the scanner's fixed, non-user-content QR report markers.
        return "qr"
    return None


async def _process_checks(message: Message, bot: Bot, lang: str, private: bool, *,
                          allow_text_prompt: bool = True) -> None:
    if allow_text_prompt and safety_center.owns_private(message, message.from_user):
        uid = message.from_user.id
        if safety_center.sessions.text_pending(uid):
            c, t = safety_center.COPY[lang], TEXTS[lang]
            text = message.text
            if not isinstance(text, str) or not text.strip():
                await message.answer(c["scam_wait"], reply_markup=back_kb(lang))
                return
            if too_fast(uid):
                await message.answer(t["slow"])
                return
            # Consume before awaiting quota/storage: concurrent updates cannot reuse this prompt.
            if safety_center.sessions.consume_text(uid):
                if not await billing.take_check(uid):
                    await send_quota_notice(message, uid, lang)
                    return
                # No target navigation, external lookup, history entry or echo in explicit text mode.
                signals = scam_signs(text)
                answer = safety_center.text_result(lang, signals)
                rows = [[(c["btn_repeat"], "screen:scam")]]
                secondary = [(t["scan_next"]["explain_other"], "screen:result_key")]
                if signals:
                    secondary.insert(0, (t["scan_next"]["respond"], "screen:safety"))
                rows.append(secondary)
                rows.append([(t["scan_next"]["other_tools"], "screen:checks"), (t["btn_menu"], "menu_new")])
                primary = "screen:safety" if signals else "screen:scam"
                await message.answer(answer, reply_markup=keyboard(*rows, primary=primary))
                return
    if private:
        if too_fast(message.from_user.id):
            await message.answer(TEXTS[lang]["slow"])
            return
        if not await billing.take_check(message.from_user.id):
            await send_quota_notice(message, message.from_user.id, lang)
            return
        await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    qr_image = private and image_of(message) is not None
    text_links = bool(message_urls(message)) if qr_image else False
    async for verdict, suspicious, text, target, result in reports(bot, message, lang):
        if not (private or suspicious):  # в группах отвечаем только на подозрительное
            continue
        buttons = None
        if private:
            if verdict is not None:
                kind = private_report_kind(result, target, qr_image=qr_image, text_links=text_links)
                await storage.add_check(message.from_user.id, target, verdict, kind=kind)
            text = private_result_caption(lang, verdict, result, text)
            buttons = result_navigation(message.from_user.id, lang, verdict, suspicious, result)
        if verdict in {None, "unknown"}:
            await message.answer(text, reply_markup=buttons)
        else:
            await send_picture(message.answer_photo, lang, verdict, text, buttons)


# ---------- личные чаты, подключённые через Chat Automation ----------

def cache_connection(connection):
    connections[connection.id] = (time.monotonic() + 300, connection)
    connections.move_to_end(connection.id)
    while len(connections) > 512:
        connections.popitem(last=False)


async def get_connection(bot: Bot, connection_id: str):
    cached = connections.get(connection_id)
    if cached and cached[0] > time.monotonic():
        connections.move_to_end(connection_id)
        return cached[1]
    connection = await bot.get_business_connection(connection_id)
    # A connection update can arrive while the Telegram lookup is pending.
    # Prefer the newer event instead of resurrecting a revoked connection.
    latest = connections.get(connection_id)
    if latest is not None and latest is not cached:
        return latest[1]
    cache_connection(connection)
    return connection


def current_connection(connection):
    # Fail closed if our bounded cache no longer contains this connection, or
    # if Telegram has reported a revocation/owner change since processing began.
    entry = connections.get(connection.id)
    if not entry:
        return None
    current = entry[1]
    if not current.is_enabled or current.user.id != connection.user.id:
        return None
    return current


def should_notice(owner: int) -> bool:
    now = time.monotonic()
    if now - premium_notices.get(owner, -86401) < 86400:
        return False
    premium_notices[owner] = now
    premium_notices.move_to_end(owner)
    while len(premium_notices) > 2048:
        premium_notices.popitem(last=False)
    return True


@dp.business_connection()
async def on_connection(connection: BusinessConnection, bot: Bot) -> None:
    cache_connection(connection)
    _, lang = await storage.get_user(connection.user.id)
    lang = lang if lang in TEXTS else guess_lang(connection.user)
    key = "connected" if connection.is_enabled else "disconnected"
    text = TEXTS[lang][key]
    if connection.is_enabled and not await consent.has_accepted(connection.user.id):
        text = CAPTCHA_MESSAGES[lang]["required"]
    # Apply connection changes above regardless of notification capacity.
    with traffic_guard.admit(connection.user.id, connection.user_chat_id, kind="control") as permit:
        if permit.allowed:
            with suppress(TelegramAPIError):
                await bot.send_message(connection.user_chat_id, text)


async def alert(bot: Bot, message: Message, connection, lang: str, verdict: str, text: str) -> None:
    mode = await storage.get_alert_mode(connection.user.id)
    connection = current_connection(connection)
    if not connection:
        return
    rights = connection.rights
    can_reply = rights.can_reply if rights else connection.can_reply
    if can_reply and mode == "chat":
        try:
            await send_picture(message.reply_photo, lang, verdict, text)
            return
        except TelegramAPIError:
            logger.warning("Cannot reply in a connected chat, alerting the owner")
    # A revocation may arrive while a failed reply is being handled.
    connection = current_connection(connection)
    if not connection:
        return
    header = TEXTS[lang]["from_chat"].format(name=escape(message.chat.full_name[:60]))
    # подпись не должна превысить лимит вместе с заголовком
    while len(header) + len(text) > 1020 and "\n" in text:
        text = text.rsplit("\n", 1)[0]
    await send_picture(partial(bot.send_photo, connection.user_chat_id),
                       lang, verdict, f"{header}\n{text}")


@dp.business_message()
async def on_business_message(message: Message, bot: Bot) -> None:
    if not getattr(message, "business_connection_id", None):
        return
    connection = await get_connection(bot, message.business_connection_id)
    owner = connection.user.id
    # проверяем только то, что присылают владельцу
    if (not connection.is_enabled or message.chat.id == bot.id or message.sender_business_bot
            or (message.from_user and message.from_user.id == owner)):
        return
    verified, lang = await storage.get_user(owner)
    lang = lang if lang in TEXTS else guess_lang(connection.user)
    if not verified or not await consent.has_accepted(owner):
        if current_connection(connection) and should_notice(owner):
            with suppress(TelegramAPIError):
                await bot.send_message(connection.user_chat_id, CAPTCHA_MESSAGES[lang]["required"])
        return
    if not await billing.is_premium(owner):
        if current_connection(connection) and should_notice(owner):
            with suppress(TelegramAPIError):
                await bot.send_message(connection.user_chat_id, TEXTS[lang]["chat_needs_premium"],
                                       reply_markup=keyboard([(TEXTS[lang]["btn_premium"], "premium")]))
        return
    if not current_connection(connection):
        return
    async for verdict, suspicious, text, target, _ in reports(bot, message, lang):
        if not current_connection(connection):
            return
        if suspicious:
            # Consent and entitlement can change while a provider check is pending.
            # Do not keep or alert on an obsolete result.
            if not await consent.has_accepted(owner) or not await billing.is_premium(owner):
                return
            current = current_connection(connection)
            if not current:
                return
            await storage.add_check(owner, target, verdict)
            current = current_connection(connection)
            if not current:
                return
            await alert(bot, message, current, lang, verdict, text)


# ---------- запуск ----------

async def setup_profile(bot: Bot) -> None:
    """Команды, описание и аватарка. Ошибка здесь не должна останавливать бота."""
    for lang, t in TEXTS.items():
        code = None if lang == "en" else lang  # английский — для всех остальных языков
        try:
            await bot.set_my_commands(
                [BotCommand(command=cmd, description=label) for cmd, label in t["commands"]],
                scope=BotCommandScopeAllPrivateChats(), language_code=code,
            )
            await bot.set_my_name(name="AntiScam", language_code=code)
            await bot.set_my_description(t["description"], language_code=code)
            await bot.set_my_short_description(t["short"], language_code=code)
        except TelegramAPIError as error:
            logger.warning("Could not update bot profile locale %s (%s)", lang, type(error).__name__)
    try:
        await branding.ensure_avatar(bot, ASSETS / "avatar.jpg")
    except TelegramAPIError as error:
        logger.warning("Could not update bot avatar (%s)", type(error).__name__)


async def init_database() -> None:
    """Apply the additive storage migrations in production startup order."""
    await storage.init()
    await payment_store.init()
    await admin_roles.init()
    await consent.init()
    await campaigns.init()
    await branding.init()
    await support_tickets.init()
    await reviews.init()


async def main() -> None:
    global bot_username
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is not set")
    await init_database()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.delete_webhook()
    me = await bot.get_me()
    bot_username = me.username
    if not me.can_connect_to_business:
        logger.warning("Secretary Mode is off in @BotFather: private chats cannot be connected")
    if not me.can_read_all_group_messages:
        logger.warning("Group privacy is on in @BotFather: the bot does not see group messages")
    global miniapp_url
    runner = None
    miniapp_url = None
    # Railway provides PORT for public networking; no public domain is invented.
    # An optional web listener failure must not stop the existing Telegram bot.
    if os.getenv("RAILWAY_ENVIRONMENT_ID") or os.getenv("PORT") or os.getenv("MINI_APP_URL"):
        try:
            from miniapp import start_miniapp
            port = int(os.getenv("PORT", "8080"))
            if not 1 <= port <= 65535:
                raise ValueError("Invalid web port")
            runner = await start_miniapp(bot, BOT_TOKEN, port=port, bot_username=bot_username, sb_key=SB_KEY, vt_key=VT_KEY,
                                         captcha=captcha_state, on_referral=notify_referrer)
            miniapp_url = configured_miniapp_url()
            logger.info("AntiScam Mini App HTTP listener started on port %d", port)
        except Exception as error:
            logger.error("Mini App listener unavailable (%s); bot will continue", type(error).__name__)
    try:
        await setup_profile(bot)
        if miniapp_url:
            try:
                await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                    text="AntiScam Web", web_app=WebAppInfo(url=miniapp_url)))
            except TelegramAPIError as error:
                logger.warning("Mini App menu button not set (%s)", type(error).__name__)
        await dp.start_polling(bot, tasks_concurrency_limit=64)
    finally:
        if runner is not None:
            await runner.cleanup()
        miniapp_url = None


if __name__ == "__main__":
    asyncio.run(main())
