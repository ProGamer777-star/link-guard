"""Панель владельца бота (ADMIN_ID): статистика, платежи, возвраты, рассылка, выдача Premium."""
import asyncio
import logging
from contextlib import suppress
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import billing
import storage

logger = logging.getLogger(__name__)
router = Router()
router.callback_query.filter(F.from_user.func(lambda user: billing.is_admin(user.id)))
state: dict = {}  # что ждём от администратора: {"step": ..., "message_id": ...}
tasks: set = set()


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


BACK = [("⬅️ Админ-панель", "admin")]
HOME = kb([("📊 Статистика", "admin:stats"), ("💳 Платежи", "admin:payments")],
          [("📣 Рассылка", "admin:broadcast"), ("🎁 Выдать Premium", "admin:grant")],
          [("🏠 Меню", "menu_new")])


@router.callback_query(F.data == "admin")
async def home(call: CallbackQuery) -> None:
    state.clear()
    await call.answer()
    price = f"{billing.PRICE} ⭐ в месяц" if billing.enabled() else "выключена (PREMIUM_PRICE_STARS не задана)"
    await call.message.answer(f"🛠 <b>Админ-панель</b>\nПодписка: {price}", reply_markup=HOME)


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


@router.callback_query(F.data.startswith("admin:refund:"))
async def refund_ask(call: CallbackQuery) -> None:
    await call.answer()
    rowid = int(call.data.rsplit(":", 1)[1])
    row = await storage.payment(rowid)
    if row:
        await call.message.answer(
            f"Вернуть {row[2]} ⭐ пользователю <code>{row[1]}</code>? Premium будет отключён.",
            reply_markup=kb([("✅ Да, вернуть", f"admin:refundok:{rowid}")], BACK))


@router.callback_query(F.data.startswith("admin:refundok:"))
async def refund(call: CallbackQuery, bot: Bot) -> None:
    await call.answer()
    rowid = int(call.data.rsplit(":", 1)[1])
    row = await storage.payment(rowid)
    if not row or row[3]:
        return
    charge_id, user_id, stars, _ = row
    try:
        await bot.refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
    except TelegramAPIError as error:
        await call.message.answer(f"Telegram отказал в возврате: {error.message}", reply_markup=kb(BACK))
        return
    with suppress(TelegramAPIError):
        await bot.edit_user_star_subscription(user_id=user_id, telegram_payment_charge_id=charge_id,
                                              is_canceled=True)
    await storage.mark_refunded(rowid)
    await storage.save_user(user_id, "premium_until", 0)
    await call.message.answer(f"Вернул {stars} ⭐.", reply_markup=kb(BACK))


@router.callback_query(F.data.in_({"admin:broadcast", "admin:grant"}))
async def ask_input(call: CallbackQuery) -> None:
    await call.answer()
    state.clear()
    state["step"] = call.data.split(":")[1]
    text = ("📣 Пришлите сообщение для рассылки (текст, фото, что угодно)."
            if state["step"] == "broadcast" else "🎁 Пришлите: ID пользователя и число дней.\nНапример: 123456789 30")
    await call.message.answer(text, reply_markup=kb(BACK))


async def handle_input(message: Message) -> bool:
    """Ответ администратора на вопрос панели. False — это обычное сообщение."""
    if not billing.is_admin(message.from_user.id) or state.get("step") not in ("broadcast", "grant"):
        return False
    step = state.pop("step")
    if step == "grant":
        parts = (message.text or "").split()
        if len(parts) != 2 or not all(p.isdigit() for p in parts) or not 0 < int(parts[1]) <= 3650:
            await message.answer("Не понял. Пример: 123456789 30", reply_markup=kb(BACK))
            return True
        await storage.extend_premium(int(parts[0]), int(parts[1]))
        await message.answer("Готово, Premium выдан.", reply_markup=kb(BACK))
        return True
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
