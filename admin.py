"""Панель владельца бота (ADMIN_ID): статистика, платежи, возвраты, рассылка, выдача Premium."""
import asyncio
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
    KeyboardButtonRequestUsers, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove,
)

import billing
import payment_store
import storage

logger = logging.getLogger(__name__)
router = Router()
router.callback_query.filter(F.from_user.func(lambda user: billing.is_admin(user.id)),
                             F.message.func(lambda message: isinstance(message, Message)),
                             F.message.chat.type == ChatType.PRIVATE)
state: dict = {}  # что ждём от администратора: {"step": ..., "message_id": ...}
tasks: set = set()
refunding: set[int] = set()


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


BACK = [("⬅️ Админ-панель", "admin")]
HOME = kb([("📊 Статистика", "admin:stats"), ("💳 Платежи", "admin:payments")],
          [("📣 Рассылка", "admin:broadcast"), ("🎁 Выдать Premium", "admin:grant")],
          [("🏠 Меню", "menu_new")])


async def reset_state(message: Message) -> None:
    """Cancel any pending admin action; remove the private user selection keyboard."""
    had_picker = "grant_share" in state
    state.clear()
    if had_picker:
        await message.answer("Выбор пользователя закрыт.", reply_markup=ReplyKeyboardRemove())


@router.callback_query(F.data == "admin")
async def home(call: CallbackQuery) -> None:
    await call.answer()
    await reset_state(call.message)
    if billing.enabled():
        price = " · ".join(f"{months} мес. — {billing.plan_price(months)} ⭐"
                           for months in billing.TERMS if billing.plan_available(months))
        price = price or "нет доступных тарифов"
    else:
        price = "выключена (PREMIUM_PRICE_STARS не задана)"
    await call.message.answer(f"🛠 <b>Админ-панель</b>\nРазовые тарифы: {price}", reply_markup=HOME)


@router.callback_query(F.data == "admin:stats")
async def stats(call: CallbackQuery) -> None:
    await call.answer()
    s = await storage.stats()
    await call.message.answer(
        f"📊 <b>Статистика</b>\n\n👥 Пользователей: <b>{s['users']}</b>\n⭐ С Premium: <b>{s['premium']}</b>\n"
        f"🔎 Проверок сегодня: <b>{s['today']}</b> от {s['active']} чел.\n"
        f"💰 Звёзд за 30 дней: <b>{s['stars_month']}</b>\n💰 Всего: <b>{s['stars']}</b>",
        reply_markup=kb(BACK))


@router.callback_query(F.data == "admin:payments")
async def payments(call: CallbackQuery) -> None:
    await call.answer()
    rows, lines = [], ["💳 <b>Последние платежи</b>", ""]
    for rowid, user_id, stars, created, refunded in await storage.recent_payments():
        date = f"{datetime.fromtimestamp(created, timezone.utc):%d.%m %H:%M}"
        lines.append(f"#{rowid} · <code>{user_id}</code> · {stars} ⭐ · {date}" + (" · возвращён" if refunded else ""))
        if not refunded:
            rows.append([(f"↩️ Вернуть #{rowid}", f"admin:refund:{rowid}")])
    if len(lines) == 2:
        lines.append("Платежей пока нет.")
    await call.message.answer("\n".join(lines), reply_markup=kb(*rows, BACK))


@router.callback_query(F.data.regexp(r"^admin:refund:[1-9][0-9]{0,18}$"))
async def refund_ask(call: CallbackQuery) -> None:
    await call.answer()
    rowid = int(call.data.rsplit(":", 1)[1])
    if rowid >= 2**63:
        return
    row = await storage.payment(rowid)
    if row and not row[3]:
        await call.message.answer(
            f"Вернуть {row[2]} ⭐ пользователю <code>{row[1]}</code>? "
            "Оставшееся время именно этого платежа будет отозвано, если оно известно.",
            reply_markup=kb([("✅ Да, вернуть", f"admin:refundok:{rowid}")], BACK))


@router.callback_query(F.data.regexp(r"^admin:refundok:[1-9][0-9]{0,18}$"))
async def refund(call: CallbackQuery, bot: Bot) -> None:
    await call.answer()
    rowid = int(call.data.rsplit(":", 1)[1])
    if rowid >= 2**63 or rowid in refunding:
        return
    refunding.add(rowid)
    try:
        row = await storage.payment(rowid)
        if not row or row[3]:
            return
        charge_id, user_id, stars, _ = row
        try:
            refunded = await bot.refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
        except TelegramAPIError as error:
            await call.message.answer(f"Telegram отказал в возврате: {escape(error.message)}",
                                      reply_markup=kb(BACK))
            return
        if not refunded:
            await call.message.answer("Telegram не подтвердил возврат.", reply_markup=kb(BACK))
            return
        known, _ = await payment_store.refund_entitlement(rowid)
        note = (" Остаток времени по платежу скорректирован." if known else
                " У старого платежа нет точных данных о сроке доступа; Premium оставлен без изменений.")
        if await payment_store.is_legacy_charge(charge_id):
            try:
                canceled = await bot.edit_user_star_subscription(
                    user_id=user_id, telegram_payment_charge_id=charge_id, is_canceled=True)
            except TelegramAPIError:
                canceled = False
            if canceled:
                await payment_store.mark_legacy_canceled(charge_id)
            else:
                note += " Автопродление старой подписки не удалось отменить; проверьте его отдельно."
        await call.message.answer(f"Вернул {stars} ⭐.{note}", reply_markup=kb(BACK))
    finally:
        refunding.discard(rowid)


GRANT_HELP = ("Пришлите ID пользователя или @username и срок.\n"
              "Например: <code>123456789 30</code>, <code>@username 2 месяца</code>, "
              "<code>@username 1 год</code> или <code>@username 12h</code>.\n"
              "Число без единиц означает дни. Для @username бот проверит имя "
              "или предложит выбрать пользователя в Telegram.")

_GRANT_UNITS = {
    alias: unit
    for unit, aliases in (
        ("hours", ("h", "hr", "hrs", "hour", "hours", "ч", "час", "часа", "часов")),
        ("days", ("d", "day", "days", "д", "дн", "день", "дня", "дней", "сутки", "суток")),
        ("months", ("m", "mo", "mos", "month", "months", "м", "мес", "месяц", "месяца", "месяцев")),
        ("years", ("y", "yr", "yrs", "year", "years", "г", "год", "года", "годов", "лет")),
    )
    for alias in aliases
}


def parse_grant(text: str) -> tuple[str, int, str]:
    match = re.fullmatch(r"\s*(\S+)\s+([0-9]{1,12})\s*([^\W\d_]+)?\s*", text)
    if not match:
        raise ValueError("Invalid grant syntax")
    target, count, suffix = match.groups()
    if target.startswith("@"):
        if storage.normalize_username(target) is None:
            raise ValueError("Invalid username")
    elif not re.fullmatch(r"[0-9]{1,16}", target) or not 0 < int(target) < 2**52:
        raise ValueError("Invalid Telegram user ID")
    amount = int(count)
    unit = _GRANT_UNITS.get((suffix or "days").lower())
    if not amount or not unit:
        raise ValueError("Invalid grant duration")
    return target, amount, unit


def _share_keyboard(request_id: int) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="👤 Выбрать пользователя", request_users=KeyboardButtonRequestUsers(
            request_id=request_id, user_is_bot=False, max_quantity=1, request_username=True))]],
        one_time_keyboard=True, resize_keyboard=True,
    )


async def _ask_user_share(message: Message, target: str, amount: int, unit: str, reason: str) -> None:
    # Only a Telegram users_shared service message with this fresh request ID can complete the grant.
    request_id = secrets.randbelow(2**31 - 1) + 1
    state["grant_share"] = dict(request_id=request_id, target=target, amount=amount, unit=unit,
                                expires=time.monotonic() + 600)
    await message.answer(
        f"{reason} Выберите именно {escape(target)} через кнопку ниже. "
        "Если его нет в списке, попросите его открыть бота и нажать /start "
        "или отправьте точный числовой ID и срок.", reply_markup=_share_keyboard(request_id))


@router.callback_query(F.data.in_({"admin:broadcast", "admin:grant"}))
async def ask_input(call: CallbackQuery) -> None:
    await call.answer()
    await reset_state(call.message)
    state["step"] = call.data.split(":")[1]
    text = ("📣 Пришлите сообщение для рассылки (текст, фото, что угодно)."
            if state["step"] == "broadcast" else f"🎁 {GRANT_HELP}")
    await call.message.answer(text, reply_markup=kb(BACK))


async def handle_input(message: Message) -> bool:
    """Ответ администратора на вопрос панели. False — это обычное сообщение."""
    if (message.chat.type != ChatType.PRIVATE or not message.from_user
            or not billing.is_admin(message.from_user.id)):
        return False
    step = state.get("step")
    shared = getattr(message, "users_shared", None)
    if step == "grant_busy":
        return True
    if step != "grant" and shared is not None:
        return True  # Never interpret a stale selection message as a broadcast or ordinary input.
    if step not in ("broadcast", "grant"):
        return False
    if step == "grant":
        pending = state.get("grant_share")
        user_id = None
        if shared is not None:
            if pending is None or pending["expires"] < time.monotonic():
                state.pop("grant_share", None)
                await message.answer(f"Выбор устарел. {GRANT_HELP}", reply_markup=ReplyKeyboardRemove())
                return True
            if shared.request_id != pending["request_id"]:
                await message.answer("Этот выбор устарел. Используйте текущую кнопку.",
                                     reply_markup=_share_keyboard(pending["request_id"]))
                return True
            target, amount, unit = pending["target"], pending["amount"], pending["unit"]
            if (len(shared.users) != 1
                    or storage.normalize_username(shared.users[0].username) != storage.normalize_username(target)
                    or not 0 < shared.users[0].user_id < 2**52):
                await _ask_user_share(message, target, amount, unit,
                                      "Выбранный аккаунт не совпадает с указанным @username.")
                return True
            # The current Telegram picker result proves the selected username and immutable user ID,
            # even if getChat is unavailable because the selected user has never opened the bot.
            user_id = shared.users[0].user_id
        else:
            try:
                target, amount, unit = parse_grant(message.text or "")
            except ValueError:
                await message.answer(f"Не понял срок или получателя.\n{GRANT_HELP}", reply_markup=kb(BACK))
                return True
        state["step"] = "grant_busy"
        complete = False
        try:
            if shared is None and target.startswith("@"):
                user_id = await storage.user_id_by_username(target)
                if user_id is not None:
                    # Only Telegram can verify current ownership; the cached username alone is unsafe.
                    try:
                        chat = await message.bot.get_chat(user_id)
                    except TelegramAPIError:
                        chat = None
                    if (chat is None or chat.id != user_id or chat.type != ChatType.PRIVATE
                            or storage.normalize_username(chat.username) != storage.normalize_username(target)):
                        user_id = None
                if user_id is None:
                    await _ask_user_share(message, target, amount, unit,
                                          "Не удалось подтвердить, кому сейчас принадлежит это имя.")
                    return True
            elif shared is None:
                user_id = int(target)
            try:
                until = await storage.grant_premium(user_id, amount, unit)
            except ValueError:
                await message.answer("Слишком большой или недопустимый срок Premium. Попробуйте другой.",
                                     reply_markup=kb(BACK))
                return True
            complete = True
            had_picker = state.pop("grant_share", None) is not None
            name = f"{escape(target)} · " if target.startswith("@") else ""
            date = datetime.fromtimestamp(until, timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")
            markup = ReplyKeyboardRemove() if had_picker else kb(BACK)
            await message.answer(f"✅ Premium выдан.\n{name}<code>{user_id}</code>\nДо: <b>{date}</b>",
                                 reply_markup=markup)
            if had_picker:
                await message.answer("Вернуться в панель?", reply_markup=kb(BACK))
            return True
        finally:
            if state.get("step") == "grant_busy":
                if complete:
                    state.pop("step")
                else:
                    state["step"] = "grant"
    state.pop("step")
    state.update(message_id=message.message_id)
    count = len(await storage.all_user_ids())
    await message.answer(f"Отправить это сообщение {count} пользователям?",
                         reply_markup=kb([("✅ Отправить", "admin:send")], BACK))
    return True


async def _broadcast(bot: Bot, chat_id: int, message_id: int) -> None:
    sent = 0
    for user_id in await storage.all_user_ids():
        for _ in range(2):
            try:
                await bot.copy_message(user_id, chat_id, message_id)
                sent += 1
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
                continue
            except TelegramAPIError:
                logger.info("Broadcast skipped a user")
            break
        await asyncio.sleep(0.05)  # лимит Telegram на массовые сообщения
    await bot.send_message(chat_id, f"📣 Рассылка готова: доставлено {sent}.", reply_markup=kb(BACK))


@router.callback_query(F.data == "admin:send")
async def send(call: CallbackQuery, bot: Bot) -> None:
    message_id = state.pop("message_id", None)
    await call.answer()
    if not message_id:
        return
    task = asyncio.create_task(_broadcast(bot, call.message.chat.id, message_id))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    await call.message.answer("Рассылаю…")
