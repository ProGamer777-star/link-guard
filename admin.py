"""Панель владельца и делегированных администраторов."""
import asyncio
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
    KeyboardButtonRequestUsers, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove,
)

import admin_overview
import admin_roles
import billing
import campaigns
import payment_store
import storage
import menu_ui

logger = logging.getLogger(__name__)
router = Router()
def _private_actor(call: CallbackQuery) -> int | None:
    message = call.message
    user = call.from_user
    if (user and message and message.chat.type == ChatType.PRIVATE
            and message.chat.id == user.id):
        return user.id
    return None


async def _admin_callback(call: CallbackQuery) -> bool:
    actor = _private_actor(call)
    if actor is None:
        return False
    current = await admin_roles.role(actor)
    return current == "owner" or (current == "admin" and call.data in {"admin", "admin:stats", "admin:grant"})


router.callback_query.filter(F.message.func(lambda message: isinstance(message, Message)), _admin_callback)
state: dict[int, dict] = {}  # One isolated pending workflow per immutable Telegram user ID.
refunding: set[int] = set()


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


BACK = [("⬅️ Админ-панель", "admin")]
HOME = kb([("Очередь", "admin:inbox"), ("Обзор", "admin:stats"), ("7 дней", "admin:week")],
          [("Premium и платежи", "admin:section:premium"), ("Рассылки", "admin:section:news")],
          [("Доступ команды", "admin:roles"), ("Сервис", "admin:service")],
          [("← В бот", "menu_new")])
DELEGATE_HOME = kb([("📊 Статистика", "admin:stats"), ("🎁 Выдать Premium", "admin:grant")],
                   [("🏠 Меню", "menu_new")])

async def _allow(call: CallbackQuery, *, owner: bool = False) -> int | None:
    actor = _private_actor(call)
    if actor is None or not (admin_roles.is_owner(actor) if owner else await admin_roles.is_admin(actor)):
        await call.answer("Недостаточно прав.", show_alert=True)
        return None
    return actor


async def reset_state(message: Message) -> None:
    """Cancel only this private chat's pending action and selection keyboard."""
    if message.chat.type != ChatType.PRIVATE:
        return
    flow = state.pop(message.chat.id, {})
    if "grant_share" in flow:
        await message.answer("Выбор пользователя закрыт.", reply_markup=ReplyKeyboardRemove())


@router.callback_query(F.data == "admin")
async def home(call: CallbackQuery) -> None:
    actor = await _allow(call)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    if not await admin_roles.is_admin(actor):
        return
    owner = admin_roles.is_owner(actor)
    text = ("<b>Админ-панель AntiScam</b>\n\n"
            "Открой очередь, чтобы ответить на обращения и проверить отзывы. "
            "В обзоре и отчёте за неделю собрана статистика бота." if owner else
            "<b>Админ-панель AntiScam</b> · Администратор\n\n"
            "Здесь доступны статистика и выдача Premium.")
    await menu_ui.answer(call.message, text, reply_markup=HOME if owner else DELEGATE_HOME)


@router.callback_query(F.data == "admin:inbox")
async def inbox(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    try:
        snapshot = await admin_overview.inbox(actor)
    except PermissionError:
        return
    await menu_ui.answer(call.message, admin_overview.format_inbox(snapshot), reply_markup=kb(
        [("Ждут ответа", "support:owner_waiting:0"), ("Все открытые", "support:owner_open:0")],
        [("Отзывы на модерации", "reviews:modlist:pending:0")],
        [("Обновить", "admin:inbox"), *BACK]))


@router.callback_query(F.data.in_({"admin:section:premium", "admin:section:news"}))
async def section(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    if call.data == "admin:section:premium":
        prices = [f"{months} мес. · {billing.plan_price(months)} ⭐" for months in billing.TERMS
                  if billing.plan_available(months)]
        text = ("<b>Premium и платежи</b>\n\n" +
                ("Тарифы в Telegram Stars:\n" + "\n".join(prices) if prices else "Сейчас нет доступных тарифов."))
        rows = [[("Выдать Premium", "admin:grant"), ("Платежи", "admin:payments")]]
    else:
        text = ("<b>Рассылки</b>\n\nВыбери готовую рассылку с картинкой "
                "или напиши свой текст. До подтверждения ничего не отправится.")
        rows = [[("Шаблоны с картинками", "campaigns:home")],
                [("Написать рассылку", "admin:broadcast")]]
    if admin_roles.is_owner(actor):
        await menu_ui.answer(call.message, text, reply_markup=kb(*rows, BACK))


@router.callback_query(F.data == "admin:stats")
async def stats(call: CallbackQuery) -> None:
    actor = await _allow(call)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    owner_view = admin_roles.is_owner(actor)
    try:
        if owner_view:
            snapshot = await admin_overview.owner(actor)
            text = admin_overview.format_owner(snapshot)
            markup = kb([("🔄 Обновить обзор", "admin:stats")],
                        [(f"Обращения · {snapshot.open_support_tickets}", "support:owner"),
                         (f"На модерации · {snapshot.review_texts_pending}", "reviews:owner")],
                        [("👥 Доступ", "admin:roles"), ("📋 Шаблоны", "campaigns:home")],
                        [("💳 Платежи", "admin:payments")], BACK)
        else:
            snapshot = await admin_overview.basic(actor)
            text = admin_overview.format_basic(snapshot)
            markup = kb(BACK)
    except PermissionError:
        return
    if owner_view and not admin_roles.is_owner(actor):
        return
    if not owner_view and not await admin_roles.is_admin(actor):
        return
    await menu_ui.answer(call.message, text, reply_markup=markup)


@router.callback_query(F.data == "admin:week")
async def week(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    try:
        snapshot = await admin_overview.last_week(actor)
    except PermissionError:
        return
    await menu_ui.answer(call.message, admin_overview.format_week(snapshot), reply_markup=kb(
        [("Обновить", "admin:week"), ("Обзор", "admin:stats")], BACK))


@router.callback_query(F.data == "admin:service")
async def service(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    try:
        snapshot = await admin_overview.service(actor)
    except PermissionError:
        return
    await menu_ui.answer(call.message, admin_overview.format_service(snapshot), reply_markup=kb(
        [("Обновить", "admin:service")], BACK))


_PAYMENT_CURSOR = r"(?:f:0|[on]:[1-9][0-9]{0,18})"


def _payment_link(mode: str, direction: str = "f", anchor: int = 0) -> str:
    return f"admin:payments:{mode}:{direction}:{anchor}"


@router.callback_query(F.data == "admin:payments")
@router.callback_query(F.data.regexp(rf"^admin:payments:[acru]:{_PAYMENT_CURSOR}$"))
async def payments(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    mode, direction, anchor = ("a", "f", "0") if call.data == "admin:payments" else call.data.split(":")[2:]
    anchor = int(anchor)
    try:
        page = await admin_overview.payment_history(actor, mode, direction, anchor)
    except (PermissionError, ValueError):
        return
    filters = [(("✓ " if item == mode else "") + label, _payment_link(item))
               for item, label in admin_overview.PAYMENT_FILTERS.items()]
    rows = [filters[:2], filters[2:]]
    if mode != "u":
        # Keep individual account IDs off the list. Each explicit detail is owner-only.
        detail_buttons = [(f"#{entry.record_id} · детали",
                           f"admin:paydetail:{entry.record_id}:{mode}:{direction}:{anchor}")
                          for entry in page.entries]
        rows.extend(detail_buttons[index:index+2] for index in range(0, len(detail_buttons), 2))
    nav = []
    if page.newer is not None:
        nav.append(("← Новее", _payment_link(mode, "n", page.newer)))
    if page.older is not None:
        nav.append(("Старее →", _payment_link(mode, "o", page.older)))
    if nav:
        rows.append(nav)
    rows.append([("Обновить" if direction == "f" else "В начало", _payment_link(mode))])
    if admin_roles.is_owner(actor):
        await menu_ui.answer(call.message, admin_overview.format_payment_history(page),
                             reply_markup=kb(*rows, BACK))


@router.callback_query(F.data.regexp(rf"^admin:paydetail:[1-9][0-9]{{0,18}}:[acr]:{_PAYMENT_CURSOR}$"))
async def payment_detail(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    record, mode, direction, anchor = call.data.split(":")[2:]
    anchor, record_id = int(anchor), int(record)
    if anchor >= 2**63:
        return
    try:
        detail = await admin_overview.payment_detail(actor, record_id)
    except (PermissionError, ValueError):
        return
    rows = []
    if detail is None:
        text = "Платёж больше не найден. Вернись к истории оплат."
    else:
        text = admin_overview.format_payment_detail(detail)
        if detail.entry.state == "confirmed" and detail.account_id is not None:
            # Use the original owner-only refund route and its separate confirmation.
            rows.append([("↩️ Вернуть платёж", f"admin:refund:{record_id}")])
    rows.append([("← История оплат", _payment_link(mode, direction, anchor))])
    if admin_roles.is_owner(actor):
        await menu_ui.answer(call.message, text, reply_markup=kb(*rows, BACK))


@router.callback_query(F.data.regexp(r"^admin:refund:[1-9][0-9]{0,18}$"))
async def refund_ask(call: CallbackQuery) -> None:
    if await _allow(call, owner=True) is None:
        return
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
    if await _allow(call, owner=True) is None:
        return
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


async def _ask_user_share(message: Message, flow: dict, target: str, amount: int | None,
                          unit: str | None, reason: str) -> None:
    request_id = secrets.randbelow(2**31 - 1) + 1
    flow["grant_share"] = dict(request_id=request_id, target=target, amount=amount, unit=unit,
                               expires=time.monotonic() + 600)
    await message.answer(
        f"{reason} Выберите именно {escape(target)} через кнопку ниже. "
        "Если аккаунта нет в списке, попросите его открыть бота и нажать /start "
        "или укажите точный числовой ID.", reply_markup=_share_keyboard(request_id))


async def _resolve_username(bot: Bot, target: str) -> int | None:
    user_id = await storage.user_id_by_username(target)
    if user_id is not None:
        try:
            chat = await bot.get_chat(user_id)
        except TelegramAPIError:
            return None
        if (chat is not None and chat.id == user_id and chat.type == ChatType.PRIVATE
                and storage.normalize_username(chat.username) == storage.normalize_username(target)):
            return user_id
    return None


ROLE_BACK = [("⬅️ Управление доступом", "admin:roles")]
ROLE_HELP = ("Пришлите <code>@username</code> или числовой ID пользователя. "
             "Доступ привязывается к ID, а не изменяемому имени.")
ROLE_ACTIONS = {"role_grant": "Выдать доступ администратора",
                "role_revoke": "Отозвать доступ администратора",
                "role_status": "Проверить роль"}
ROLE_LABELS = {"owner": "Владелец", "admin": "Администратор", None: "Обычный пользователь"}


def _parse_role_target(text: str) -> str:
    target = text.strip()
    if target.startswith("@"):
        if storage.normalize_username(target) is not None:
            return target
    elif re.fullmatch(r"[0-9]{1,16}", target) and 0 < int(target) < 2**52:
        return target
    raise ValueError("Invalid role target")


_TEAM_CURSOR = r"(?:f:0|[np]:[1-9][0-9]{0,15})"


@router.callback_query(F.data == "admin:roles")
@router.callback_query(F.data.regexp(r"^admin:roles:page:[1-9][0-9]{0,5}$"))
@router.callback_query(F.data.regexp(rf"^admin:roles:cursor:{_TEAM_CURSOR}$"))
async def roles(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    legacy = ":page:" in call.data
    direction, raw_anchor = call.data.split(":")[-2:] if ":cursor:" in call.data else ("f", "0")
    try:
        page = await admin_overview.team_page(actor, direction, int(raw_anchor))
    except (PermissionError, ValueError):
        return
    rows = [[("➕ Выдать доступ", "admin:roles:grant"), ("➖ Отозвать", "admin:roles:revoke")],
            [("🔎 Проверить роль", "admin:roles:status")]]
    nav = []
    if page.previous is not None:
        nav.append(("← Предыдущие", f"admin:roles:cursor:p:{page.previous}"))
    if page.following is not None:
        nav.append(("Следующие →", f"admin:roles:cursor:n:{page.following}"))
    if nav:
        rows.append(nav)
    rows.append([("Обновить" if direction == "f" else "В начало", "admin:roles")])
    if admin_roles.is_owner(actor):
        await menu_ui.answer(call.message, admin_overview.format_team_page(page, legacy_navigation=legacy),
                             reply_markup=kb(*rows, BACK))


@router.callback_query(F.data.in_({"admin:roles:grant", "admin:roles:revoke", "admin:roles:status"}))
async def ask_role_input(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    step = "role_" + call.data.rsplit(":", 1)[1]
    state[actor] = {"step": step, "generation": f"owner:{actor}"}
    await call.message.answer(f"<b>{ROLE_ACTIONS[step]}</b>\n{ROLE_HELP}", reply_markup=kb(ROLE_BACK))


async def _finish_role_target(message: Message, actor: int, flow: dict, step: str,
                              target: str, user_id: int, source: str) -> bool:
    if state.get(actor) is not flow or not admin_roles.is_owner(actor):
        return True
    current = await admin_roles.role(user_id)
    if state.get(actor) is not flow:
        return True
    label = f"{escape(target)} (при проверке) · " if target.startswith("@") else ""
    identity = f"{label}<code>{user_id}</code>"
    if step == "role_status":
        text = f"👤 {identity}\nРоль: <b>{ROLE_LABELS[current]}</b>"
    elif current == "owner":
        text = "👑 Роль владельца задаётся ADMIN_ID и не может быть изменена в боте."
    elif step == "role_grant" and current == "admin":
        text = f"У {identity} уже есть доступ администратора."
    elif step == "role_revoke" and current is None:
        text = f"У {identity} нет делегированного доступа."
    else:
        token = secrets.token_urlsafe(16)
        flow["role_confirm"] = dict(token=token, target=target, user_id=user_id, action=step,
                                     source=source, expires=time.monotonic() + 600)
        flow["step"] = "role_confirm"
        if flow.pop("grant_share", None) is not None:
            await message.answer("Получатель выбран.", reply_markup=ReplyKeyboardRemove())
        details = ("Получатель сможет выдавать Premium и смотреть общую статистику. "
                   "Управление ролями, финансами и рассылкой ему недоступно."
                   if step == "role_grant" else "Доступ к админ-панели будет отозван сразу; "
                   "ранее выданный Premium не изменится.")
        await message.answer(f"<b>{ROLE_ACTIONS[step]}?</b>\n{identity}\n\n{details}",
                             reply_markup=kb([("✅ Подтвердить", f"admin:roles:confirm:{token}")], ROLE_BACK))
        return True
    had_picker = flow.pop("grant_share", None) is not None
    state.pop(actor, None)
    if had_picker:
        await message.answer(text, reply_markup=ReplyKeyboardRemove())
        await message.answer("Управление доступом", reply_markup=kb(ROLE_BACK))
    else:
        await message.answer(text, reply_markup=kb(ROLE_BACK))
    return True


@router.callback_query(F.data.regexp(r"^admin:roles:confirm:[A-Za-z0-9_-]{22}$"))
async def confirm_role(call: CallbackQuery) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    flow = state.get(actor, {})
    pending = flow.get("role_confirm")
    token = call.data.rsplit(":", 1)[1]
    if (flow.get("step") != "role_confirm" or not pending or pending["expires"] < time.monotonic()
            or not secrets.compare_digest(pending["token"], token)):
        await call.answer("Подтверждение устарело.", show_alert=True)
        return
    # Consume the token before any await. Duplicate/stale callback delivery cannot apply it twice.
    flow.pop("role_confirm")
    flow["step"] = "busy"
    await call.answer()
    try:
        if pending["source"] == "live":
            latest = await _resolve_username(call.bot, pending["target"])
            if latest != pending["user_id"]:
                await call.message.answer("Имя пользователя изменилось или не подтверждено. Повторите выбор.",
                                          reply_markup=kb(ROLE_BACK))
                return
        if state.get(actor) is not flow:
            return
        target_id = pending["user_id"]
        if pending["action"] == "role_grant":
            changed = await admin_roles.grant_role(actor, target_id,
                                                   pending["target"] if pending["target"].startswith("@") else None)
            text = "✅ Доступ администратора выдан." if changed else "Доступ уже был выдан."
        else:
            changed = await admin_roles.revoke_role(actor, target_id)
            text = "✅ Доступ администратора отозван." if changed else "Доступа уже не было."
        if changed:
            state.pop(target_id, None)
        await call.message.answer(f"{text}\nID: <code>{target_id}</code>", reply_markup=kb(ROLE_BACK))
    except (ValueError, PermissionError):
        await call.message.answer("Не удалось изменить роль.", reply_markup=kb(ROLE_BACK))
    finally:
        if state.get(actor) is flow:
            state.pop(actor, None)


@router.callback_query(F.data.in_({"admin:broadcast", "admin:grant"}))
async def ask_input(call: CallbackQuery) -> None:
    step = call.data.rsplit(":", 1)[1]
    actor = await _allow(call, owner=step == "broadcast")
    if actor is None:
        return
    await call.answer()
    await reset_state(call.message)
    current = await admin_roles.access(actor)
    if current is None:
        return
    state[actor] = {"step": step, "generation": current[1]}
    text = ("📣 Пришлите сообщение для рассылки (текст, фото, что угодно)."
            if step == "broadcast" else f"🎁 {GRANT_HELP}")
    await call.message.answer(text, reply_markup=kb(BACK))


async def handle_input(message: Message) -> bool:
    """Only currently authorized private actors can consume their own pending input."""
    if (message.chat.type != ChatType.PRIVATE or not message.from_user
            or message.chat.id != message.from_user.id):
        return False
    actor = message.from_user.id
    flow = state.get(actor)
    shared = getattr(message, "users_shared", None)
    if not flow:
        if shared is not None:
            await message.answer("Выбор устарел.", reply_markup=ReplyKeyboardRemove())
            return True
        return False
    current = await admin_roles.access(actor)
    if state.get(actor) is not flow:
        return True
    if current is None or flow.get("generation") != current[1]:
        if state.get(actor) is flow:
            state.pop(actor, None)
        await message.answer("Доступ к этому действию отозван.", reply_markup=ReplyKeyboardRemove())
        return True
    step = flow.get("step")
    if step == "busy" or (step == "role_confirm" and shared is not None):
        return True
    if step == "role_confirm":
        await message.answer("Подтвердите изменение роли кнопкой или вернитесь к списку.", reply_markup=kb(ROLE_BACK))
        return True
    if step not in ("grant", "broadcast", *ROLE_ACTIONS):
        return shared is not None
    if step != "grant" and current[0] != "owner":
        if state.get(actor) is flow:
            state.pop(actor, None)
        return True
    if step == "broadcast":
        if shared is not None:
            return True
        flow["step"] = "broadcast_confirm"
        flow["message_id"] = message.message_id
        planned = tuple(uid for uid, _ in await campaigns.recipients())
        if state.get(actor) is not flow:
            return True
        if not planned:
            state.pop(actor, None)
            await message.answer("Нет пользователей, подписанных на новости.", reply_markup=kb(BACK))
            return True
        token = secrets.token_urlsafe(12)
        flow.update(planned=planned, token=token, expires=time.monotonic()+600)
        confirmation = await message.answer(
            f"Отправить это сообщение до {len(planned)} подписчиков новостей? "
            "Состав получателей зафиксирован; отписавшиеся будут исключены.",
            reply_markup=kb([("✅ Отправить", f"admin:send:{token}")], BACK))
        if state.get(actor) is flow:
            flow["confirmation_id"] = confirmation.message_id
        return True

    help_text = GRANT_HELP if step == "grant" else ROLE_HELP
    back = BACK if step == "grant" else ROLE_BACK
    pending = flow.get("grant_share")
    user_id = None
    source = "numeric"
    if shared is not None:
        if pending is None or pending["expires"] < time.monotonic():
            flow.pop("grant_share", None)
            await message.answer(f"Выбор устарел. {help_text}", reply_markup=ReplyKeyboardRemove())
            return True
        if shared.request_id != pending["request_id"]:
            await message.answer("Этот выбор устарел. Используйте текущую кнопку.",
                                 reply_markup=_share_keyboard(pending["request_id"]))
            return True
        target, amount, unit = pending["target"], pending["amount"], pending["unit"]
        if (len(shared.users) != 1
                or storage.normalize_username(shared.users[0].username) != storage.normalize_username(target)
                or not 0 < shared.users[0].user_id < 2**52):
            await _ask_user_share(message, flow, target, amount, unit,
                                  "Выбранный аккаунт не совпадает с указанным @username.")
            return True
        # The service message proves this username/ID at selection even when the recipient never started the bot.
        user_id, source = shared.users[0].user_id, "picker"
    else:
        try:
            if step == "grant":
                target, amount, unit = parse_grant(message.text or "")
            else:
                target, amount, unit = _parse_role_target(message.text or ""), None, None
        except ValueError:
            await message.answer(f"Не понял получателя или срок.\n{help_text}", reply_markup=kb(back))
            return True
    flow["step"] = "busy"
    try:
        if shared is None and target.startswith("@"):
            source = "live"
            user_id = await _resolve_username(message.bot, target)
            if state.get(actor) is not flow:
                return True
            if user_id is None:
                await _ask_user_share(message, flow, target, amount, unit,
                                      "Не удалось подтвердить, кому сейчас принадлежит это имя.")
                return True
        elif shared is None:
            user_id = int(target)
        if state.get(actor) is not flow:
            return True
        if step != "grant":
            return await _finish_role_target(message, actor, flow, step, target, user_id, source)
        try:
            until = await admin_roles.grant_premium(actor, user_id, amount, unit, generation=current[1])
        except PermissionError:
            if state.get(actor) is flow:
                state.pop(actor, None)
            await message.answer("Доступ отозван: Premium не выдан.", reply_markup=ReplyKeyboardRemove())
            return True
        except ValueError:
            await message.answer("Слишком большой или недопустимый срок Premium. Попробуйте другой.",
                                 reply_markup=kb(BACK))
            return True
        had_picker = flow.pop("grant_share", None) is not None
        if state.get(actor) is flow:
            state.pop(actor, None)
        name = f"{escape(target)} · " if target.startswith("@") else ""
        date = datetime.fromtimestamp(until, timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")
        await message.answer(f"✅ Premium выдан.\n{name}<code>{user_id}</code>\nДо: <b>{date}</b>",
                             reply_markup=ReplyKeyboardRemove() if had_picker else kb(BACK))
        if had_picker:
            await message.answer("Вернуться в панель?", reply_markup=kb(BACK))
        return True
    finally:
        if state.get(actor) is flow and flow.get("step") == "busy":
            flow["step"] = step


@router.callback_query(F.data.startswith("admin:send:") | (F.data == "admin:send"))
async def send(call: CallbackQuery, bot: Bot) -> None:
    actor = await _allow(call, owner=True)
    if actor is None:
        return
    flow = state.get(actor, {})
    if (flow.get("step") != "broadcast_confirm" or
            call.data != f"admin:send:{flow.get('token')}" or
            flow.get("confirmation_id") != call.message.message_id or
            flow.get("expires", 0) <= time.monotonic() or not flow.get("planned")):
        await call.answer("Подтверждение устарело. Создайте рассылку заново.", show_alert=True)
        return
    state.pop(actor, None)
    planned, message_id = flow["planned"], flow["message_id"]
    run_id = await campaigns.reserve(actor, "manual", planned)
    if run_id is None:
        await call.answer("Другая рассылка ещё выполняется. Создайте рассылку заново.", show_alert=True)
        return

    async def sender(uid, lang):
        await bot.copy_message(uid, actor, message_id,
                               reply_markup=kb([(campaigns.LABELS[lang][1], "campaigns:off")]))

    campaigns.launch(campaigns.run_delivery(bot, actor, run_id, planned, sender))
    await call.answer("Рассылка запущена")
