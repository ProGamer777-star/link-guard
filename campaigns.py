"""Owner-controlled AntiScam announcements: localized illustrated templates, opt-in and preview."""
import asyncio
import logging
import secrets
import time
from pathlib import Path
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import (TelegramAPIError, TelegramBadRequest, TelegramForbiddenError,
                                TelegramNotFound, TelegramRetryAfter)
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup

import billing
import campaign_runs
import consent
import storage
import menu_ui

router = Router()
logger = logging.getLogger(__name__)
ASSETS = Path(__file__).parent / "assets"
PENDING: dict[int, tuple[str, str, float, int, tuple[int, ...]]] = {}
TASKS: set[asyncio.Task] = set()
# One local in-process dispatch lock; one production replica. Confirmations are non-replayable.
ACTIVE = False

# (illustration, Russian, English, Ukrainian, Spanish); each locale has a concise headline/body.
TEMPLATES = {
    "daily": ("campaign_daily", ("Привычка на каждый день", "Проверь подозрительную ссылку до того, как откроешь её. AntiScam подскажет, на что обратить внимание."), ("A daily safety habit", "Check a suspicious link before opening it. AntiScam shows what to watch for."), ("Щоденна звичка", "Перевір підозріле посилання до відкриття. AntiScam підкаже, на що звернути увагу."), ("Un hábito diario", "Comprueba un enlace sospechoso antes de abrirlo. AntiScam indica qué conviene revisar.")),
    "links": ("link", ("Ссылка от знакомого?", "Даже аккаунт друга могут взломать. Пришли адрес в AntiScam и оцени признаки риска."), ("A link from a friend?", "Even a friend's account can be compromised. Send the address to AntiScam to review risk signals."), ("Посилання від знайомого?", "Навіть акаунт друга можуть зламати. Надішли адресу в AntiScam, щоб перевірити ознаки ризику."), ("¿Un enlace de un amigo?", "Hasta la cuenta de un amigo puede estar comprometida. Envía la dirección a AntiScam para revisar las señales de riesgo.")),
    "files": ("file", ("Не спеши открывать файл", "Незнакомый архив или приложение? Сначала проверь тип файла и признаки риска в AntiScam."), ("Pause before opening a file", "An unfamiliar archive or app? Check the file type and possible risk signals in AntiScam first."), ("Не поспішай відкривати файл", "Незнайомий архів чи застосунок? Спочатку перевір тип та ознаки ризику в AntiScam."), ("Antes de abrir un archivo", "¿Un archivo o una app desconocida? Revisa el tipo y señales de riesgo en AntiScam primero.")),
    "qr": ("link", ("Что скрывает QR-код?", "Отправь скриншот QR в AntiScam. Узнай, что он содержит, прежде чем открывать."), ("What's inside a QR code?", "Send a QR screenshot to AntiScam. See what it contains before opening it."), ("Що приховує QR-код?", "Надішли скриншот QR в AntiScam. Дізнайся, що він містить, перш ніж відкривати."), ("¿Qué hay en ese QR?", "Envía una captura del QR a AntiScam. Descubre qué contiene antes de abrirlo.")),
    "chat": ("connect", ("Меньше риска в переписке", "Настрой защиту подключённых чатов в AntiScam и выбери, где получать предупреждения."), ("Less risk in your chats", "Set up protection for connected chats in AntiScam and choose where alerts appear."), ("Менше ризику в чатах", "Налаштуй захист підключених чатів в AntiScam та обери, де отримувати попередження."), ("Menos riesgo en tus chats", "Configura la protección de chats conectados en AntiScam y elige dónde recibir avisos.")),
    "codes": ("safety", ("Код из SMS — только для тебя", "Никогда не сообщай код входа, даже если его просит «поддержка». Открой центр безопасности AntiScam."), ("Login codes are for you only", "Never share a sign-in code, even with someone claiming to be support. Explore the AntiScam Safety Center."), ("Код входу — лише для тебе", "Нікому не повідомляй код, навіть «підтримці». Відкрий центр безпеки AntiScam."), ("Tus códigos son solo tuyos", "No compartas códigos de acceso, ni con supuestos agentes de soporte. Visita el centro de seguridad de AntiScam.")),
    "scam": ("scam", ("Подозрительное сообщение?", "Если тебя торопят, просят деньги или код, остановись. Проверь текст в AntiScam."), ("Suspicious message?", "If someone rushes you or asks for money or codes, pause. Check the text in AntiScam."), ("Підозріле повідомлення?", "Якщо тебе кваплять, просять гроші чи код — зупинись. Перевір текст в AntiScam."), ("¿Un mensaje sospechoso?", "Si te meten prisa o piden dinero o códigos, detente. Revisa el texto en AntiScam.")),
    "account": ("safety", ("Проверь настройки аккаунта", "Загляни в центр безопасности AntiScam: короткий список действий поможет лучше защитить Telegram."), ("Review your account security", "Open the AntiScam Safety Center for a short checklist to better protect your Telegram account."), ("Перевір налаштування акаунта", "У центрі безпеки AntiScam є короткий список дій для кращого захисту Telegram."), ("Revisa la seguridad de tu cuenta", "Abre el centro de seguridad de AntiScam: una lista breve te ayuda a proteger Telegram.")),
    "premium": ("premium", ("Для тех, кто проверяет чаще", "В AntiScam Premium — больше возможностей: безлимитные проверки и отчёты. Выбери подходящий срок в боте."), ("For frequent checks", "AntiScam Premium offers unlimited checks and reports. Choose a term in the bot."), ("Для частих перевірок", "AntiScam Premium пропонує безлімітні перевірки та звіти. Обери термін у боті."), ("Para quienes revisan a menudo", "AntiScam Premium ofrece comprobaciones ilimitadas e informes. Elige un periodo en el bot.")),
    "referral": ("campaign_referral", ("Пригласи друзей — получи Premium", "За каждые пять новых друзей, подтвердивших регистрацию по твоей ссылке, начисляется месяц Premium."), ("Invite friends, earn Premium", "Earn one month of Premium for every five new friends who verify their registration through your link."), ("Запроси друзів — отримай Premium", "За кожних п’ять нових друзів, які підтвердили реєстрацію за твоїм посиланням, нараховується місяць Premium."), ("Invita a amigos y gana Premium", "Recibe un mes de Premium por cada cinco nuevos amigos que verifiquen su registro con tu enlace.")),
    "free": ("campaign_daily", ("Проверяй бесплатно", "В AntiScam доступно не менее 30 бесплатных проверок в день. Используй их для сомнительных ссылок и файлов."), ("Check for free", "AntiScam includes at least 30 free checks daily. Use them for suspicious links and files."), ("Перевіряй безкоштовно", "AntiScam надає щонайменше 30 безкоштовних перевірок на день. Використовуй їх для сумнівних посилань і файлів."), ("Comprueba gratis", "AntiScam ofrece al menos 30 comprobaciones gratuitas diarias. Úsalas para enlaces y archivos sospechosos.")),
    "guide": ("guide", ("Минутка цифровой грамотности", "Как распознать фишинг или защитить аккаунт? Открой короткие инструкции в AntiScam."), ("A minute of digital literacy", "How can you recognize phishing or protect your account? Explore short AntiScam guides."), ("Хвилина цифрової грамотності", "Як розпізнати фішинг чи захистити акаунт? Відкрий короткі інструкції AntiScam."), ("Un minuto de seguridad digital", "¿Cómo reconocer phishing o proteger tu cuenta? Explora las guías breves de AntiScam.")),
    "quiz": ("guide", ("Проверь свою внимательность", "Сможешь отличить настоящий адрес от подделки? Пройди короткий тест в AntiScam."), ("Test your attention", "Can you tell a real address from a fake one? Try the short AntiScam quiz."), ("Перевір свою уважність", "Чи відрізниш справжню адресу від підробки? Пройди короткий тест AntiScam."), ("Pon a prueba tu atención", "¿Distingues una dirección real de una falsa? Haz el breve test de AntiScam.")),
    "privacy": ("settings", ("Контролируй свои данные", "Посмотри настройки приватности AntiScam и управляй историей собственных проверок."), ("Stay in control of your data", "Review AntiScam privacy settings and manage your own check history."), ("Контролюй свої дані", "Переглянь налаштування приватності AntiScam та керуй історією власних перевірок."), ("Controla tus datos", "Revisa la privacidad de AntiScam y administra tu propio historial.")),
    "news": ("campaign_news", ("AntiScam: что нового", "Загляни в обновлённое меню, выбери проверку или открой центр безопасности. Мы продолжаем улучшать бота."), ("AntiScam: what's new", "Explore the updated menu, choose a check or open the Safety Center. We're continuing to improve the bot."), ("AntiScam: що нового", "Зазирни в оновлене меню, обери перевірку чи відкрий центр безпеки. Ми продовжуємо вдосконалювати бота."), ("AntiScam: novedades", "Explora el menú actualizado, elige una comprobación o abre el centro de seguridad. Seguimos mejorando el bot.")),
    "support": ("about", ("Есть вопрос или идея?", "Открой поддержку прямо в AntiScam. Расскажи, что не получается или чего не хватает."), ("A question or idea?", "Open support directly in AntiScam. Tell us what isn't working or what you'd like to see."), ("Є запитання чи ідея?", "Відкрий підтримку в AntiScam. Розкажи, що не працює чи чого бракує."), ("¿Una pregunta o una idea?", "Abre el soporte en AntiScam. Cuéntanos qué no funciona o qué te gustaría ver.")),
}
CATEGORIES = {
    "checks": ("Проверки", ("daily", "links", "files", "qr", "scam")),
    "safety": ("Безопасность", ("chat", "codes", "account", "guide", "quiz", "privacy")),
    "plans": ("Premium и приглашения", ("premium", "referral", "free")),
    "news": ("Новости и поддержка", ("news", "support")),
}
CTA = {"daily":"screen:link", "links":"screen:link", "files":"screen:file", "qr":"screen:qr",
       "chat":"screen:connect", "codes":"screen:safety", "scam":"screen:scam", "account":"screen:safety",
       "premium":"premium", "referral":"invite", "free":"screen:menu", "guide":"screen:guide",
       "quiz":"quiz:0:0", "privacy":"screen:privacy", "news":"menu_new", "support":"support:home"}
LANGS = {"ru": 1, "en": 2, "uk": 3, "es": 4}
LABELS = {
    "ru": ("Открыть AntiScam", "Отключить новости", "Новости AntiScam", "Получать советы и новости?", "Подписаться", "Вы подписаны на новости.", "Новости выключены.", "Назад"),
    "en": ("Open AntiScam", "Stop updates", "AntiScam updates", "Receive tips and news?", "Subscribe", "You're subscribed to updates.", "Updates are off.", "Back"),
    "uk": ("Відкрити AntiScam", "Вимкнути новини", "Новини AntiScam", "Отримувати поради й новини?", "Підписатися", "Ви підписані на новини.", "Новини вимкнено.", "Назад"),
    "es": ("Abrir AntiScam", "Desactivar novedades", "Novedades de AntiScam", "¿Recibir consejos y noticias?", "Suscribirse", "Te has suscrito a las novedades.", "Novedades desactivadas.", "Atrás"),
}


def _lang(lang):
    return lang if lang in LANGS else "en"


def render(key, lang):
    lang = _lang(lang)
    picture, *unused = TEMPLATES[key]
    title, body = TEMPLATES[key][LANGS[lang]]
    return ASSETS / lang / f"{picture}.jpg", f"<b>{title}</b>\n\n{body}"


def _kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=data)
                                                for text, data in row] for row in rows])


def _private(call):
    return (call.message is not None and call.message.chat.type == ChatType.PRIVATE
            and call.message.chat.id == call.from_user.id)


def _owner(call):
    return _private(call) and billing.is_admin(call.from_user.id)


async def init():
    await campaign_runs.init()
    async with storage._db() as db:
        await db.execute("CREATE TABLE IF NOT EXISTS campaign_subscribers (user_id INTEGER PRIMARY KEY, opted_in INTEGER NOT NULL CHECK(opted_in IN (0,1)))")


async def set_news(user_id, enabled):
    async with storage._db() as db:
        await db.execute("INSERT INTO campaign_subscribers(user_id,opted_in) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET opted_in=excluded.opted_in", (user_id, int(enabled)))


async def has_news(user_id):
    rows = await storage._rows("SELECT opted_in FROM campaign_subscribers WHERE user_id=?", user_id)
    return bool(rows and rows[0][0])


async def recipients():
    return await storage._rows("SELECT u.id,u.lang FROM users u JOIN campaign_subscribers c ON u.id=c.user_id JOIN legal_decisions ld ON ld.user_id=u.id AND ld.version=? AND ld.accepted=1 WHERE u.verified=1 AND c.opted_in=1 ORDER BY u.id", consent.legal.VERSION)


async def recipient_language(user_id):
    rows = await storage._rows("SELECT u.lang FROM users u JOIN campaign_subscribers c ON u.id=c.user_id JOIN legal_decisions ld ON ld.user_id=u.id AND ld.version=? AND ld.accepted=1 WHERE u.id=? AND u.verified=1 AND c.opted_in=1",consent.legal.VERSION,user_id)
    return _lang(rows[0][0]) if rows else None


def cancel_pending(user_id):
    PENDING.pop(user_id, None)


@router.callback_query(F.data.in_({"campaigns:news", "campaigns:on", "campaigns:off"}))
async def news(call: CallbackQuery, lang: str):
    if not _private(call):
        await call.answer(); return
    await call.answer()
    t = LABELS[_lang(lang)]
    uid = call.from_user.id
    cancel_pending(uid)
    if call.data in ("campaigns:on", "campaigns:off"):
        await set_news(uid, call.data.endswith(":on"))
    enabled = await has_news(uid)
    await menu_ui.answer(call.message, f"<b>{t[2]}</b>\n\n{t[5] if enabled else t[6]}\n{t[3]}",
                              reply_markup=_kb([(t[1], "campaigns:off")] if enabled else [(t[4], "campaigns:on")], [(t[7], "screen:settings")]))


@router.callback_query(F.data == "campaigns:home")
async def home(call: CallbackQuery):
    if not _owner(call):
        await call.answer("Нет доступа", show_alert=True); return
    PENDING.pop(call.from_user.id, None)
    await call.answer()
    rows = [[(f"{name} · {len(keys)}", f"campaigns:category:{key}")] for key,(name,keys) in CATEGORIES.items()]
    rows.append([("История отправок", "campaigns:history")])
    rows.append([("Назад", "admin")])
    await menu_ui.answer(call.message, f"<b>Рассылки AntiScam</b>\n\n{len(TEMPLATES)} готовых шаблонов с картинками, на четырёх языках. Получат только пользователи, подписавшиеся на новости. Доступно: {len(await recipients())}.\n\nВыберите тему для предпросмотра; без подтверждения ничего не отправится.", reply_markup=_kb(*rows))


@router.callback_query(F.data.startswith("campaigns:category:"))
async def category(call: CallbackQuery):
    if not _owner(call):
        await call.answer("Нет доступа", show_alert=True); return
    selected = CATEGORIES.get(call.data.rsplit(":",1)[-1])
    if selected is None:
        await call.answer("Тема не найдена", show_alert=True); return
    cancel_pending(call.from_user.id)
    await call.answer()
    name, keys = selected
    rows = [[(TEMPLATES[key][1][0], f"campaigns:preview:{key}")] for key in keys]
    await menu_ui.answer(call.message, f"<b>Рассылки · {name}</b>\nВыберите шаблон.", reply_markup=_kb(*rows, [("Все темы", "campaigns:home")]))


@router.callback_query(F.data.startswith("campaigns:preview:"))
async def preview(call: CallbackQuery):
    if not _owner(call):
        await call.answer("Нет доступа", show_alert=True); return
    key = call.data.rsplit(":",1)[-1]
    if key not in TEMPLATES:
        await call.answer("Шаблон не найден", show_alert=True); return
    await call.answer()
    token = secrets.token_urlsafe(12)
    uid = call.from_user.id
    cancel_pending(uid)
    picture, caption = render(key,"ru")
    planned = tuple(user_id for user_id,_ in await recipients())
    if not planned:
        markup = _kb([("Назад, нет получателей", "campaigns:home")])
    else:
        markup = _kb([(f"Отправить · до {len(planned)}", f"campaigns:confirm:{token}")],[("Назад, не отправлять","campaigns:home")])
    sent = await menu_ui.photo(call.message, FSInputFile(picture), caption=f"<b>ПРЕДПРОСМОТР</b> · получателей: {len(planned)}\n\n{caption}", reply_markup=markup)
    if planned:
        PENDING[uid] = (key, token, time.monotonic()+600, sent.message_id, planned)


@router.callback_query(F.data == "campaigns:history")
async def history(call: CallbackQuery):
    if not _owner(call):
        await call.answer("Нет доступа", show_alert=True); return
    cancel_pending(call.from_user.id)
    await call.answer()
    rows = await campaign_runs.recent(call.from_user.id)
    lines = ["<b>История рассылок</b>", "Последние 10 запусков. Неясная доставка никогда не повторяется автоматически."]
    labels = {"completed": "Завершена", "interrupted": "Прервана", "running": "Идёт"}
    for rid, kind, when, status, planned, started, sent, skipped, unknown in rows:
        title = TEMPLATES[kind][1][0] if kind in TEMPLATES else "Ручная рассылка"
        date = datetime.fromtimestamp(when, timezone.utc).strftime("%d.%m %H:%M UTC")
        unknown += started-sent-skipped-unknown
        lines.append(f"<b>#{rid} · {title}</b> · {date}\n{labels[status]} · доставлено {sent}/{planned}, "
                     f"пропущено {skipped}, неясно {unknown}, не начато {planned-started}.")
    if not rows:
        lines.append("Пока нет запусков.")
    await menu_ui.answer(call.message, "\n\n".join(lines), reply_markup=_kb([("Обновить", "campaigns:history")],
                                                                  [("Назад", "campaigns:home")]))


async def reserve(owner, kind, planned):
    """One local sender for both manual and template campaigns; persisted before scheduling."""
    global ACTIVE
    if ACTIVE:
        return None
    ACTIVE = True
    try:
        run_id = await campaign_runs.begin(owner, kind, len(planned))
        if run_id is not None:
            return run_id
    except BaseException:
        ACTIVE = False
        raise
    ACTIVE = False
    return None


async def run_delivery(bot, owner, run_id, planned, sender):
    """Only retry a definite Telegram 429; reconcile eligibility before each attempt."""
    global ACTIVE
    completed = False
    try:
        for uid in planned:
            await campaign_runs.started(run_id)
            outcome = "skipped"
            for attempt in range(2):
                lang = await recipient_language(uid)
                if lang is None:
                    break
                try:
                    await sender(uid, lang)
                    outcome = "sent"
                    break
                except TelegramRetryAfter as e:
                    if attempt or not 0 <= e.retry_after <= 300:
                        break
                    await asyncio.sleep(e.retry_after+0.5)
                except (TelegramBadRequest, TelegramForbiddenError, TelegramNotFound):
                    break
                except TelegramAPIError:
                    outcome = "uncertain"
                    break
            await campaign_runs.result(run_id, outcome)
            await asyncio.sleep(.075)
        completed = True
    except Exception:
        logger.exception("Campaign interrupted")
    finally:
        try:
            result = await campaign_runs.finish(run_id, completed=completed)
        finally:
            ACTIVE = False
    if result:
        status, planned_n, started, sent, skipped, uncertain = result
        label = "завершена" if status == "completed" else "прервана"
        try:
            await bot.send_message(owner, f"Рассылка #{run_id} {label}. Доставлено: {sent}/{planned_n}. "
                                   f"Пропущено: {skipped}. Неясно: {uncertain}. Не начато: {planned_n-started}.",
                                   reply_markup=_kb([("История отправок", "campaigns:history")]))
        except TelegramAPIError:
            logger.info("Campaign summary could not be delivered")


async def _deliver(bot: Bot, owner_id: int, key: str, planned: tuple[int, ...], run_id: int):
    async def sender(uid, lang):
        t = LABELS[lang]
        picture, caption = render(key,lang)
        markup = _kb([(t[0],CTA[key])],[(t[1],"campaigns:off")])
        await bot.send_photo(uid, FSInputFile(picture), caption=caption, reply_markup=markup)
    await run_delivery(bot, owner_id, run_id, planned, sender)


def launch(coro):
    task = asyncio.create_task(coro)
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)


@router.callback_query(F.data.startswith("campaigns:confirm:"))
async def confirm(call: CallbackQuery, bot: Bot):
    if not _owner(call):
        await call.answer("Нет доступа", show_alert=True); return
    uid = call.from_user.id
    pending = PENDING.get(uid)
    if (not pending or pending[1] != call.data.rsplit(":",1)[-1]
            or pending[2] < time.monotonic() or pending[3] != call.message.message_id):
        await call.answer("Предпросмотр устарел. Откройте шаблон снова.",show_alert=True); return
    # Consume the exact confirmation before any await to prevent double activation.
    PENDING.pop(uid, None)
    run_id = await reserve(uid, pending[0], pending[4])
    if run_id is None:
        await call.answer("Другая рассылка ещё выполняется. Откройте шаблон снова.",show_alert=True); return
    launch(_deliver(bot,uid,pending[0],pending[4],run_id))
    await call.answer("Рассылка запущена")
