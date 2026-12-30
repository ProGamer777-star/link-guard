"""Link Guard — Telegram-бот против фишинга и мошенничества. Запуск: python main.py"""
import asyncio
import io
import logging
import os
import random
import secrets
import time
from collections import defaultdict, deque
from contextlib import suppress
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand, BufferedInputFile, BusinessConnection, CallbackQuery, ErrorEvent, FSInputFile,
    InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, InputProfilePhotoStatic,
    LabeledPrice, Message, PreCheckoutQuery,
)
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

load_dotenv()  # до импорта модулей, читающих переменные

import admin
import billing
import payment_store
from premium_texts import COPY as PREMIUM_TEXTS
import storage
from checker import CheckResult, FileResult, analyze_url, check_file, escape, extract_urls
from extras import read_qr, scam_signs
from texts import QUIZ, TEXTS

BOT_TOKEN = os.getenv("BOT_TOKEN")
SB_KEY = os.getenv("SAFE_BROWSING_KEY", "").strip()
VT_KEY = os.getenv("VIRUSTOTAL_KEY", "").strip()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ASSETS = Path(__file__).parent / "assets"
CAPTCHA_ALPHABET = "ACDEFHJKMNPRTUVWXY34679"
CAPTCHA_TRIES = 3
CAPTCHA_BLOCK = 60  # секунд
MAX_IMAGE = 10 * 1024 * 1024
ICONS = {"safe": "🟢", "warning": "🟡", "danger": "🔴"}

RATE_LIMIT = 8          # проверок в минуту от одного человека

dp = Dispatcher()
dp.include_router(admin.router)
captchas: dict = {}     # user_id -> {"code": str, "fails": int, "blocked_until": float}
file_ids: dict = {}     # путь к картинке или стикеру -> file_id в Telegram
connections: dict = {}  # business_connection_id -> BusinessConnection
bot_username = ""
recent: dict = defaultdict(deque)  # user_id -> время последних проверок
report_cache: dict = {}            # номер -> CheckResult для подробного отчёта
referrals: dict = {}               # новый пользователь -> кто пригласил
premium_notices: dict = {}         # владелец чата -> когда напоминали о Premium


def guess_lang(user) -> str:
    code = (getattr(user, "language_code", None) or "")[:2]
    return code if code in TEXTS else "ru"


def is_private(message: Message) -> bool:
    return message.chat.type == ChatType.PRIVATE


# ---------- картинки и стикеры ----------

def asset(path: str):
    return file_ids.get(path) or FSInputFile(ASSETS / path)


async def send_picture(send, lang: str, name: str, caption: str, markup=None) -> None:
    """send — message.answer_photo, message.reply_photo или bot.send_photo с chat_id."""
    path = f"{lang}/{name}.jpg"
    sent = await send(photo=asset(path), caption=caption, reply_markup=markup)
    if sent.photo:
        file_ids[path] = sent.photo[-1].file_id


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

def keyboard(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, url=data) if data.startswith("https://")
         else InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
        for row in rows
    ])


def back_kb(lang: str) -> InlineKeyboardMarkup:
    return keyboard([(TEXTS[lang]["btn_back"], "screen:menu")])


def screen(name: str, lang: str, mode: str = "chat", admin_button: bool = False,
           upsell: bool = False) -> tuple:
    """(картинка, подпись, кнопки) для экрана."""
    t = TEXTS[lang]
    if name == "menu":
        rows = [[(t["btn_premium"], "premium")]] if billing.enabled() else []
        if admin_button:
            rows.append([(t["btn_admin"], "admin")])
        return "menu", f"{t['menu']}\n\n{t['credits_footer']}", keyboard(
            [(t["btn_link"], "screen:link"), (t["btn_file"], "screen:file"), (t["btn_qr"], "screen:qr")],
            [(t["btn_connect"], "screen:connect")],
            [(t["btn_history"], "history"), (t["btn_guide"], "screen:guide")],
            [(t["btn_quiz"], "quiz:0:0"), (t["btn_help"], "screen:help")],
            *rows,
            [(t["btn_lang"], "screen:lang"), (t["btn_terms"], "terms"), (t["btn_credits"], "screen:credits")])
    if name == "credits":
        return "menu", f"{t['credits']}\n\n{t['credits_footer']}", keyboard(
            [(t["btn_author"], "https://t.me/wodazu")],
            [(t["btn_thanks"], "https://t.me/vkshu")],
            [(t["btn_back"], "screen:menu")])
    if name == "connect":
        note = t["connect_premium"] if upsell else ""
        return "connect", t["connect"].format(bot=bot_username) + note, keyboard(
            [(t["btn_group"], f"https://t.me/{bot_username}?startgroup=true")],
            [(t[f"btn_mode_{mode}"], "mode")],
            [(t["btn_back"], "screen:menu")])
    if name == "lang":
        return "lang", t["choose_lang"], keyboard(
            [("🇷🇺 Русский", "lang:ru"), ("🇬🇧 English", "lang:en")],
            [("🇺🇦 Українська", "lang:uk"), ("🇪🇸 Español", "lang:es")],
            [(t["btn_back"], "screen:menu")])
    if name == "guide":
        rows = [[(title, f"guide:{i}")] for i, (title, _) in enumerate(t["guides"])]
        return "guide", t["guide"], keyboard(*rows, [(t["btn_back"], "screen:menu")])
    picture = "link" if name == "qr" else "guide" if name == "help" else name
    return picture, t[name], back_kb(lang)


async def show(message: Message, lang: str, picture: str, caption: str, markup) -> None:
    """Меняет текущее сообщение; если нельзя — присылает новое."""
    path = f"{lang}/{picture}.jpg"
    try:
        edited = await message.edit_media(
            InputMediaPhoto(media=asset(path), caption=caption, parse_mode=ParseMode.HTML),
            reply_markup=markup)
    except (TelegramBadRequest, AttributeError):  # старое сообщение или тот же экран
        await send_picture(message.answer_photo, lang, picture, caption, markup)
        return
    if getattr(edited, "photo", None):
        file_ids[path] = edited.photo[-1].file_id


async def screen_for(user_id: int, name: str, lang: str) -> tuple:
    return screen(name, lang, await storage.get_alert_mode(user_id), billing.is_admin(user_id),
                  not await billing.is_premium(user_id))


async def send_screen(message: Message, name: str, lang: str, user_id: int = 0) -> None:
    # message.chat.id в личке совпадает с id пользователя
    await send_picture(message.answer_photo, lang, *await screen_for(user_id or message.chat.id, name, lang))


# ---------- капча ----------

def captcha_image(code: str) -> bytes:
    rnd = random.SystemRandom()
    img = Image.new("RGB", (640, 320), (17, 24, 52))
    draw = ImageDraw.Draw(img)

    def color():
        return tuple(rnd.randint(90, 255) for _ in range(3))

    for _ in range(900):
        x, y = rnd.randrange(640), rnd.randrange(320)
        draw.ellipse((x, y, x + 3, y + 3), fill=color())
    font = ImageFont.load_default(size=110)
    for i, char in enumerate(code):
        glyph = Image.new("RGBA", (150, 150))
        ImageDraw.Draw(glyph).text((75, 75), char, font=font, fill=color(), anchor="mm")
        glyph = glyph.rotate(rnd.randint(-28, 28), resample=Image.BICUBIC)
        img.paste(glyph, (20 + i * 112 + rnd.randint(-8, 8), rnd.randint(55, 115)), glyph)
    for _ in range(7):
        draw.line([(rnd.randrange(640), rnd.randrange(320)) for _ in range(2)], fill=color(), width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def send_captcha(message: Message, user_id: int, lang: str, note: str = "") -> None:
    state = captchas.setdefault(user_id, {"code": "", "fails": 0, "blocked_until": 0})
    if time.time() < state["blocked_until"]:
        await message.answer(TEXTS[lang]["blocked"])
        return
    codes = set()
    while len(codes) < 6:
        codes.add("".join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(5)))
    options = list(codes)
    random.SystemRandom().shuffle(options)
    state["code"] = secrets.choice(options)
    caption = TEXTS[lang]["captcha"]
    await message.answer_photo(
        BufferedInputFile(captcha_image(state["code"]), "captcha.png"),
        caption=f"{note}\n\n{caption}" if note else caption,
        reply_markup=keyboard(*[[(c, f"captcha:{c}") for c in options[i:i + 3]] for i in (0, 3)]))


@dp.callback_query(F.data.startswith("captcha:"))
async def on_captcha(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    user_id = call.from_user.id
    verified, saved_lang = await storage.get_user(user_id)
    if verified:
        return
    state = captchas.get(user_id)
    with suppress(TelegramBadRequest):
        await call.message.delete()
    if state and state["code"] and call.data.split(":", 1)[1] == state["code"]:
        captchas.pop(user_id)
        await storage.save_user(user_id, "verified", 1)
        await reward_referrer(call.bot, user_id)
        await send_sticker(call.message, "hello")
        await send_screen(call.message, "menu" if saved_lang else "lang", lang)
        return
    note = ""
    if state:
        state["code"] = ""
        state["fails"] += 1
        if state["fails"] >= CAPTCHA_TRIES:
            state.update(fails=0, blocked_until=time.time() + CAPTCHA_BLOCK)
        note = TEXTS[lang]["wrong"]
    await send_captcha(call.message, user_id, lang, note)


@dp.message.outer_middleware()
@dp.callback_query.outer_middleware()
async def require_captcha(handler, event, data):
    """Капча ограничивает личные проверки, но не условия оплаты и поддержку."""
    message = event.message if isinstance(event, CallbackQuery) else event
    user = event.from_user
    chat = getattr(message, "chat", None)
    if user and not user.is_bot and chat and chat.type == ChatType.PRIVATE and chat.id == user.id:
        await storage.record_user_identity(user.id, user.username)
    verified, lang = await storage.get_user(user.id) if user else (False, None)
    data["lang"] = lang or guess_lang(user)
    if isinstance(event, Message):
        if event.successful_payment:  # оплату нельзя терять ни при каких условиях
            return await handler(event, data)
        text = event.text or ""
        command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""
        if chat and chat.type == ChatType.PRIVATE and command in ("/terms", "/paysupport"):
            return await handler(event, data)
        if not verified and text.startswith("/start ref_") and text[11:].isdigit():
            referrals[user.id] = int(text[11:])
    is_answer = isinstance(event, CallbackQuery) and (event.data or "").startswith("captcha:")
    if is_private(message) and not verified and not is_answer:
        if isinstance(event, CallbackQuery):
            await event.answer()
        await send_captcha(message, user.id, data["lang"])
        return None
    return await handler(event, data)


# ---------- результаты проверок ----------

def verdict_of(levels: set) -> str:
    return "danger" if "critical" in levels else "warning" if "warning" in levels else "safe"


def url_is_suspicious(r: CheckResult) -> bool:
    """Стоит ли вмешиваться в чужой разговор. Один редирект — ещё не повод."""
    return any(f.level == "critical" or (f.level == "warning" and f.code != "redirect_cross")
               for f in r.flags)


def file_is_suspicious(r: FileResult) -> bool:
    return any(level == "critical" or code == "archive" for level, code, _ in r.flags)


def build_caption(head: list, reasons: list, tail: list) -> str:
    """Подпись к фото не длиннее 1024 символов: лишние причины отбрасываются."""
    lines = list(head)
    size = len("\n".join(head + tail))
    for reason in reasons:
        size += len(reason) + 1
        if size > 900:
            break
        lines.append(reason)
    return "\n".join(lines + tail)


def reason_line(t: dict, title: str, code: str) -> str:
    why = t["why"].get(code)
    return f"• <b>{escape(title)}</b>" + (f"\n<i>{escape(why)}</i>" if why else "")


def format_url_result(r: CheckResult, lang: str) -> str:
    t = TEXTS[lang]
    head = [f"<b>{t[verdict_of({f.level for f in r.flags})]}</b>",
            f"<code>{escape(r.domain[:100] or r.url[:100])}</code>"]
    if r.threat_type:
        head.append(f"{t['threat']}: {t['threats'].get(r.threat_type, r.threat_type)}")
    if not r.official:
        filled = round(r.risk_score / 10)
        head.append(f"{t['risk']}: {'▰' * filled}{'▱' * (10 - filled)} {r.risk_score}/100")
    order = {"critical": 0, "warning": 1}
    reasons = [reason_line(t, t["url_flags"].get(f.code, f.text).format(**f.meta), f.code)
               for f in sorted(r.flags, key=lambda f: order.get(f.level, 2))]
    tail = [f"{t['leads_to']}: {escape(r.final_url[:200])}"] if r.final_url != r.url else []
    return build_caption(head, reasons, tail)


def format_file_result(r: FileResult, lang: str) -> str:
    t = TEXTS[lang]
    head = [f"<b>{t[verdict_of({level for level, _, _ in r.flags})]}</b>",
            f"<code>{escape(r.name[:100])}</code>"]
    reasons = [reason_line(t, t["file_flags"][code], code) for _, code, _ in r.flags
               if code in t["file_flags"]]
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
    return list(dict.fromkeys(u for u in found if u.lower().startswith(("http://", "https://"))))


def image_of(message: Message):
    """Фото или картинка файлом — там может быть QR-код."""
    if message.photo:
        return message.photo[-1]
    doc = message.document
    if doc and (doc.mime_type or "").startswith("image/") and (doc.file_size or 0) <= MAX_IMAGE:
        return doc
    return None


async def url_report(url: str, lang: str):
    """(вердикт, подозрительно ли, подпись, что записать в историю, полный результат)."""
    result = await analyze_url(url, SB_KEY, VT_KEY)
    return (verdict_of({f.level for f in result.flags}), url_is_suspicious(result),
            format_url_result(result, lang), result.domain or url, result)


async def reports(bot: Bot, message: Message, lang: str):
    """Все проверки одного сообщения по очереди."""
    t = TEXTS[lang]
    urls = message_urls(message)
    image = image_of(message)
    if image:
        codes = []
        try:
            buf = io.BytesIO()
            await bot.download(image.file_id, destination=buf)
            codes = read_qr(buf.getvalue())
        except Exception:
            logger.exception("Could not read an image")
        for content in codes[:3]:
            if content.lower().startswith("tg://login"):
                yield ("danger", True, build_caption(
                    [f"<b>{t['danger']}</b>"], [reason_line(t, t["tg_login"], "tg_login")], []), "QR tg://login", None)
            elif content.lower().startswith(("http://", "https://")):
                urls.append(content)
            elif is_private(message):
                yield ("safe", False, f"🔳 <b>{t['qr_found']}</b>\n<code>{escape(content[:600])}</code>\n{t['qr_text']}", "QR", None)
        if not codes and is_private(message) and not urls and message.photo:
            yield (None, False, t["no_qr"], "", None)
    media = message.document or message.video or message.audio or message.voice or message.animation
    if media and not (image and message.document and urls):
        result = await check_file(bot, message, VT_KEY)
        yield (verdict_of({level for level, _, _ in result.flags}), file_is_suspicious(result),
               format_file_result(result, lang), result.name, None)
    signs = scam_signs(message.text or message.caption)
    if signs:
        yield ("warning", True, build_caption(
            [f"<b>{t['warning']}: {t['scam_title']}</b>"],
            [reason_line(t, t["scam"][s], s) for s in signs], []), t["scam_title"], None)
    for url in list(dict.fromkeys(urls))[:5]:
        try:
            yield await url_report(url, lang)
        except Exception:
            logger.exception("URL check failed")
            if is_private(message):
                yield (None, False, t["check_failed"], "", None)


# ---------- кнопки и личные сообщения ----------

@dp.message(CommandStart())
async def cmd_start(message: Message, lang: str) -> None:
    if is_private(message):
        if message.from_user and billing.is_admin(message.from_user.id):
            await admin.reset_state(message)
        await send_sticker(message, "hello")
        await send_screen(message, "menu", lang)


@dp.callback_query(F.data.startswith("screen:"))
async def on_screen(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    await show(call.message, lang, *await screen_for(call.from_user.id, call.data.split(":", 1)[1], lang))


@dp.callback_query(F.data == "mode")
async def on_mode(call: CallbackQuery, lang: str) -> None:
    mode = "me" if await storage.get_alert_mode(call.from_user.id) == "chat" else "chat"
    await storage.save_user(call.from_user.id, "alert_mode", mode)
    await call.answer()
    await show(call.message, lang, *await screen_for(call.from_user.id, "connect", lang))


@dp.callback_query(F.data == "menu_new")
async def on_menu_new(call: CallbackQuery, lang: str) -> None:
    # новое сообщение, чтобы результат проверки остался в чате
    await call.answer()
    if is_private(call.message) and billing.is_admin(call.from_user.id):
        await admin.reset_state(call.message)
    await send_screen(call.message, "menu", lang, call.from_user.id)


@dp.callback_query(F.data.startswith("lang:"))
async def on_lang(call: CallbackQuery) -> None:
    lang = call.data.split(":", 1)[1]
    if lang not in TEXTS:
        return
    await storage.save_user(call.from_user.id, "lang", lang)
    await call.answer(TEXTS[lang]["lang_saved"])
    await show(call.message, lang, *await screen_for(call.from_user.id, "menu", lang))


@dp.callback_query(F.data.startswith("guide:"))
async def on_guide(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    t = TEXTS[lang]
    index = int(call.data.split(":")[1]) % len(t["guides"])
    following = (index + 1) % len(t["guides"])
    await show(call.message, lang, "guide", t["guides"][index][1], keyboard(
        [(t["btn_next"], f"guide:{following}")],
        [(t["btn_back"], "screen:guide"), (t["btn_menu"], "screen:menu")]))


@dp.callback_query(F.data.in_({"history", "history_clear"}))
async def on_history(call: CallbackQuery, lang: str) -> None:
    t = TEXTS[lang]
    if call.data == "history_clear":
        await storage.clear_history(call.from_user.id)
        await call.answer(t["cleared"])
    else:
        await call.answer()
    counts, last = await storage.history(call.from_user.id)
    lines = [t["history"], ""]
    if last:
        lines.append("   ".join(f"{icon} {counts.get(v, 0)}" for v, icon in ICONS.items()))
        lines.append("")
        lines += [f"{ICONS[v]} <code>{escape(target[:60])}</code> · "
                  f"{datetime.fromtimestamp(created, timezone.utc):%d.%m}" for target, v, created in last]
    else:
        lines.append(t["history_empty"])
    rows = [[(t["btn_clear"], "history_clear")]] if last else []
    await show(call.message, lang, "history", "\n".join(lines), keyboard(*rows, [(t["btn_back"], "screen:menu")]))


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
    await call.answer()
    await show(call.message, lang, *quiz_screen(lang, 0, 0))


@dp.callback_query(F.data.startswith("answer:"))
async def on_answer(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    number, score, choice = map(int, call.data.split(":")[1:])
    t = TEXTS[lang]
    right = QUIZ[number][1] == choice
    note = f"{t['quiz_right' if right else 'quiz_wrong']} {t['quiz_why'][number]}"
    await show(call.message, lang, *quiz_screen(lang, number + 1, score + right, note))


# ---------- отчёт, Premium и оплата ----------

def too_fast(user_id: int) -> bool:
    times, now = recent[user_id], time.time()
    while times and now - times[0] > 60:
        times.popleft()
    if len(times) >= RATE_LIMIT and not billing.is_admin(user_id):
        return True
    times.append(now)
    return False


def remember(result: CheckResult) -> int:
    key = secrets.randbits(32)
    report_cache[key] = result
    while len(report_cache) > 1000:
        report_cache.pop(next(iter(report_cache)))
    return key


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
            bad = data.get("listed") or data.get("malicious") or data.get("matches") or data.get("phishing")
            state = f"🔴 {t['d_listed']}" if bad else f"🟢 {t['d_clean']}"
        lines.append(f"{name}: {state}")
    return "\n".join(lines)


def premium_plan_label(lang: str, months: int) -> str:
    t = PREMIUM_TEXTS[lang]
    price = billing.plan_price(months)
    label = f"{t['terms'][months]} · {price} ⭐"
    return label if billing.plan_available(months) else f"{label} · {t['unavailable_short']}"


async def send_premium(message: Message, user_id: int, lang: str) -> None:
    t, pt = TEXTS[lang], PREMIUM_TEXTS[lang]
    until = await storage.premium_until(user_id)
    legacy = await payment_store.legacy_cancel_candidates(user_id)
    if not billing.enabled() and not legacy:
        await send_screen(message, "menu", lang, user_id)
        return
    if until > time.time():
        status = t["status_premium"].format(date=f"{datetime.fromtimestamp(until, timezone.utc):%d.%m.%Y}")
    else:
        status = t["status_free"].format(used=await storage.used_today(user_id), free=billing.FREE_DAILY)
    rows = []
    if billing.enabled():
        for months in billing.TERMS:
            price = billing.plan_price(months)
            data = f"premium_buy:{months}:{price}" if billing.plan_available(months) else "premium_unavailable"
            rows.append([(premium_plan_label(lang, months), data)])
    if legacy:
        rows.append([(pt["cancel"], "cancel_sub")])
    rows += [[(t["btn_invite"], "invite")], [(t["btn_terms"], "terms"), (t["btn_back"], "screen:menu")]]
    caption = t["premium"].format(free=billing.FREE_DAILY, status=status)
    caption += "\n\n" + (pt["note"] if billing.enabled() else pt["free"])
    if legacy:
        caption += "\n\n" + pt["terms_legacy"]
    if billing.enabled() and not all(billing.plan_available(m) for m in billing.TERMS):
        caption += "\n\n" + pt["unavailable"].format(limit=billing.MAX_INVOICE_STARS)
    await show(message, lang, "premium", caption, keyboard(*rows))


@dp.callback_query(F.data == "premium")
async def on_premium(call: CallbackQuery, lang: str) -> None:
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
            title="Link Guard Premium", description=pt["description"].format(term=term),
            payload=payload, currency="XTR", provider_token="", start_parameter="premium",
            prices=[LabeledPrice(label=f"Premium · {term}", amount=price)])
    except TelegramAPIError:
        logger.exception("Could not create prepaid Premium invoice")
        await call.message.answer(pt["changed"])


@dp.callback_query(F.data == "invite")
async def on_invite(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    text = TEXTS[lang]["invite"].format(days=billing.REFERRAL_DAYS, limit=billing.REFERRAL_LIMIT,
                                        link=f"https://t.me/{bot_username}?start=ref_{call.from_user.id}")
    await show(call.message, lang, "premium", text, keyboard([(TEXTS[lang]["btn_back"], "premium")]))


async def reward_referrer(bot: Bot, new_user: int) -> None:
    inviter = referrals.pop(new_user, None)
    if not billing.enabled() or not inviter or inviter == new_user:
        return
    verified, lang = await storage.get_user(inviter)
    if not verified or not await storage.add_referral(inviter, billing.REFERRAL_LIMIT):
        return
    await storage.extend_premium(inviter, billing.REFERRAL_DAYS)
    with suppress(TelegramAPIError):
        await bot.send_message(inviter, TEXTS[lang or "ru"]["invited"].format(days=billing.REFERRAL_DAYS))


def terms_text(lang: str) -> str:
    t, pt = TEXTS[lang], PREMIUM_TEXTS[lang]
    # Localized general safety, privacy and support clauses are unchanged except username disclosure.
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
    await show(call.message, lang, "guide", terms_text(lang), back_kb(lang))


@dp.message(Command("terms", "paysupport"))  # эти команды Telegram требует от платных ботов
async def cmd_terms(message: Message, lang: str) -> None:
    await message.answer(terms_text(lang))


@dp.callback_query(F.data.startswith("details:"))
async def on_details(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    if not await billing.is_premium(call.from_user.id):
        await send_premium(call.message, call.from_user.id, lang)
        return
    result = report_cache.get(int(call.data.split(":")[1]))
    text = format_details(result, lang) if result else TEXTS[lang]["details_gone"]
    await call.message.reply(text, reply_markup=keyboard([(TEXTS[lang]["btn_menu"], "menu_new")]))


@dp.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery) -> None:
    user_id = query.from_user.id
    verified, lang = await storage.get_user(user_id)
    lang = lang if lang in PREMIUM_TEXTS else guess_lang(query.from_user)
    ok = False
    if query.currency == "XTR":
        if query.invoice_payload == "premium":
            ok = await payment_store.approve_legacy(user_id, query.total_amount, billing.legacy_price())
        elif verified:
            quote = await payment_store.invoice(query.invoice_payload, unpaid_only=True)
            if quote and quote[0] == user_id and quote[2] == query.total_amount:
                months = quote[1]
                ok = billing.plan_available(months) and billing.plan_price(months) == quote[2]
                if ok:
                    try:
                        storage.premium_expiry(max(time.time(), await storage.premium_until(user_id)), months, "months")
                    except ValueError:
                        ok = False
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
    await message.answer(TEXTS[lang]["paid"].format(date=date),
                         reply_markup=keyboard([(TEXTS[lang]["btn_menu"], "menu_new")]))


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
    logger.error("Update failed", exc_info=event.exception)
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
    if private and await admin.handle_input(message):
        return
    media = (message.photo or message.document or message.video or message.audio
             or message.voice or message.animation)
    if private and not (media or message_urls(message) or scam_signs(message.text or message.caption)):
        await send_screen(message, "menu", lang)
        return
    progress = None
    if private:
        if too_fast(message.from_user.id):
            await message.answer(TEXTS[lang]["slow"])
            return
        if not await billing.take_check(message.from_user.id):
            t = TEXTS[lang]
            await send_picture(message.answer_photo, lang, "premium", t["limit"].format(free=billing.FREE_DAILY),
                               keyboard([(t["btn_premium"], "premium")], [(t["btn_menu"], "menu_new")]))
            return
        await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        progress = await send_sticker(message, "scan")
    markup = keyboard([(TEXTS[lang]["btn_menu"], "menu_new")]) if private else None
    first = True
    async for verdict, suspicious, text, target, result in reports(bot, message, lang):
        if not (private or suspicious):  # в группах отвечаем только на подозрительное
            continue
        if progress:
            with suppress(TelegramAPIError):
                await progress.delete()
            progress = None
        if verdict is None:
            await message.answer(text, reply_markup=markup)
            continue
        if private:
            await storage.add_check(message.from_user.id, target, verdict)
            if first:
                await send_sticker(message, verdict)
                first = False
        buttons = markup
        if private and result and not result.official:
            t = TEXTS[lang]
            buttons = keyboard([(t["btn_details"], f"details:{remember(result)}")], [(t["btn_menu"], "menu_new")])
        await send_picture(message.answer_photo, lang, verdict, text, buttons)
    if progress:
        with suppress(TelegramAPIError):
            await progress.delete()


# ---------- личные чаты, подключённые через Chat Automation ----------

async def get_connection(bot: Bot, connection_id: str):
    if connection_id not in connections:  # после перезапуска спрашиваем у Telegram
        connections[connection_id] = await bot.get_business_connection(connection_id)
    return connections[connection_id]


@dp.business_connection()
async def on_connection(connection: BusinessConnection, bot: Bot) -> None:
    connections[connection.id] = connection
    _, lang = await storage.get_user(connection.user.id)
    lang = lang or guess_lang(connection.user)
    key = "connected" if connection.is_enabled else "disconnected"
    with suppress(TelegramAPIError):
        await bot.send_message(connection.user_chat_id, TEXTS[lang][key])


async def alert(bot: Bot, message: Message, connection, lang: str, verdict: str, text: str) -> None:
    rights = connection.rights
    can_reply = rights.can_reply if rights else connection.can_reply
    if can_reply and await storage.get_alert_mode(connection.user.id) == "chat":
        try:
            await send_picture(message.reply_photo, lang, verdict, text)
            return
        except TelegramAPIError:
            logger.warning("Cannot reply in a connected chat, alerting the owner")
    header = TEXTS[lang]["from_chat"].format(name=escape(message.chat.full_name[:60]))
    # подпись не должна превысить лимит вместе с заголовком
    while len(header) + len(text) > 1020 and "\n" in text:
        text = text.rsplit("\n", 1)[0]
    await send_picture(partial(bot.send_photo, connection.user_chat_id),
                       lang, verdict, f"{header}\n{text}")


@dp.business_message()
async def on_business_message(message: Message, bot: Bot) -> None:
    connection = await get_connection(bot, message.business_connection_id)
    owner = connection.user.id
    # проверяем только то, что присылают владельцу
    if (not connection.is_enabled or message.chat.id == bot.id or message.sender_business_bot
            or (message.from_user and message.from_user.id == owner)):
        return
    _, lang = await storage.get_user(owner)
    lang = lang or guess_lang(connection.user)
    if not await billing.is_premium(owner):
        if time.time() - premium_notices.get(owner, 0) > 86400:
            premium_notices[owner] = time.time()
            with suppress(TelegramAPIError):
                await bot.send_message(connection.user_chat_id, TEXTS[lang]["chat_needs_premium"],
                                       reply_markup=keyboard([(TEXTS[lang]["btn_premium"], "premium")]))
        return
    async for verdict, suspicious, text, target, _ in reports(bot, message, lang):
        if suspicious:
            await storage.add_check(owner, target, verdict)
            await alert(bot, message, connection, lang, verdict, text)


# ---------- запуск ----------

async def setup_profile(bot: Bot) -> None:
    """Команды, описание и аватарка. Ошибка здесь не должна останавливать бота."""
    try:
        for lang, t in TEXTS.items():
            code = None if lang == "en" else lang  # английский — для всех остальных языков
            labels = {
                "ru": ("Открыть меню", "Условия Premium", "Поддержка по оплате"),
                "en": ("Open menu", "Premium terms", "Payment support"),
                "uk": ("Відкрити меню", "Умови Premium", "Підтримка щодо оплати"),
                "es": ("Abrir menú", "Condiciones Premium", "Soporte de pagos"),
            }[lang]
            await bot.set_my_commands([BotCommand(command=cmd, description=label)
                                       for cmd, label in zip(("start", "terms", "paysupport"), labels)],
                                      language_code=code)
            await bot.set_my_description(t["description"], language_code=code)
            await bot.set_my_short_description(t["short"], language_code=code)
        if not (await bot.get_user_profile_photos(bot.id, limit=1)).total_count:
            await bot.set_my_profile_photo(InputProfilePhotoStatic(photo=FSInputFile(ASSETS / "avatar.jpg")))
    except TelegramAPIError:
        logger.exception("Could not update the bot profile")


async def main() -> None:
    global bot_username
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is not set")
    await storage.init()
    await payment_store.init()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.delete_webhook()
    me = await bot.get_me()
    bot_username = me.username
    if not me.can_connect_to_business:
        logger.warning("Secretary Mode is off in @BotFather: private chats cannot be connected")
    if not me.can_read_all_group_messages:
        logger.warning("Group privacy is on in @BotFather: the bot does not see group messages")
    await setup_profile(bot)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
