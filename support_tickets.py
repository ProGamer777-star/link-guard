"""Private, consent-based support inbox and replies; no ordinary chat content is stored."""
import logging
import sqlite3
import secrets
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import (TelegramBadRequest, TelegramForbiddenError,
                                 TelegramNotFound, TelegramRetryAfter, TelegramUnauthorizedError)
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import billing
import storage
import menu_ui

router = Router()
logger = logging.getLogger(__name__)
MAX_TEXT = 1200
DAILY_LIMIT = 3
FOLLOWUP_DAILY_LIMIT = 6
WINDOW = 86400
DRAFT_TTL = 15 * 60
PAGE = 8
RETRYABLE_DELIVERY = ("pending", "failed")
# A returned Telegram API rejection is not a successful message. Network errors,
# timeouts, server errors, process interruption and migrated rows are NOT safe to resend.
DEFINITE_REJECTIONS = (TelegramBadRequest, TelegramForbiddenError, TelegramNotFound,
                       TelegramRetryAfter, TelegramUnauthorizedError)

# SQL expression for a support_tickets row aliased as t. Start the waiting clock
# at the oldest unanswered user message, not at every follow-up. A reply
# acknowledges only follow-ups shown when the owner started composing it.
WAITING_SINCE_SQL = """CASE WHEN NOT EXISTS (
    SELECT 1 FROM support_replies r WHERE r.ticket_id = t.id
) THEN t.created ELSE (
    SELECT MIN(f.created) FROM support_followups f WHERE f.ticket_id = t.id
    AND f.id > (SELECT COALESCE(MAX(r.answered_through), 0)
                FROM support_replies r WHERE r.ticket_id = t.id)
) END"""

COPY = {
    "ru": {
        "home": "📨 <b>Поддержка</b>\n\nЗадайте вопрос владельцу бота или проверьте свои обращения. До 3 новых обращений и 6 дополнений к открытым обращениям за 24 часа.",
        "new": "Написать обращение", "mine": "Мои обращения", "back": "Назад", "menu": "Меню",
        "owner": "📥 <b>Обращения пользователей</b>", "open_list": "Открытые", "all_list": "Все",
        "write": "Напишите текст обращения (до {max} символов). Не отправляйте пароли, коды входа, токены или платёжные данные.",
        "reply_write": "Напишите ответ на обращение #{id} (до {max} символов). Не отправляйте пароли, коды или секретные данные.",
        "preview": "<b>Проверьте обращение</b>\n\n{body}\n\nПосле подтверждения текст и ваш Telegram ID будут сохранены и доступны владельцу бота.",
        "reply_preview": "<b>Проверьте ответ на #{id}</b>\n\n{body}\n\nОтвет будет отправлен только автору этого обращения и сохранён в нём.",
        "close_preview": "Закрыть обращение #{id}? Переписка останется доступна, но новые сообщения в неё отправить нельзя.",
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
        "home": "📨 <b>Support</b>\n\nAsk the bot owner a question or check your tickets. Up to 3 new tickets and 6 follow-ups to open tickets per 24 hours.",
        "new": "New ticket", "mine": "My tickets", "back": "Back", "menu": "Menu",
        "owner": "📥 <b>User support tickets</b>", "open_list": "Open", "all_list": "All",
        "write": "Send your request (up to {max} characters). Do not send passwords, login codes, tokens or payment details.",
        "reply_write": "Write a reply to ticket #{id} (up to {max} characters). Do not send passwords, codes or secrets.",
        "preview": "<b>Review your request</b>\n\n{body}\n\nAfter confirmation, this text and your Telegram ID will be stored and visible to the bot owner.",
        "reply_preview": "<b>Review reply to #{id}</b>\n\n{body}\n\nThe reply will be sent only to this ticket's sender and stored in it.",
        "close_preview": "Close ticket #{id}? The conversation remains available, but no new messages can be added.",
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
        "home": "📨 <b>Підтримка</b>\n\nПоставте запитання власнику бота або перевірте свої звернення. До 3 нових звернень та 6 доповнень до відкритих звернень за 24 години.",
        "new": "Нове звернення", "mine": "Мої звернення", "back": "Назад", "menu": "Меню",
        "owner": "📥 <b>Звернення користувачів</b>", "open_list": "Відкриті", "all_list": "Усі",
        "write": "Напишіть звернення (до {max} символів). Не надсилайте паролі, коди входу, токени чи платіжні дані.",
        "reply_write": "Напишіть відповідь на звернення #{id} (до {max} символів). Не надсилайте паролі, коди або секрети.",
        "preview": "<b>Перевірте звернення</b>\n\n{body}\n\nПісля підтвердження текст і ваш Telegram ID будуть збережені та доступні власнику бота.",
        "reply_preview": "<b>Перевірте відповідь на #{id}</b>\n\n{body}\n\nВідповідь буде надіслано лише автору цього звернення і збережено в ньому.",
        "close_preview": "Закрити звернення #{id}? Листування залишиться доступним, але нові повідомлення додати не можна.",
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
        "home": "📨 <b>Soporte</b>\n\nPregunta al propietario del bot o consulta tus solicitudes. Hasta 3 solicitudes nuevas y 6 mensajes de seguimiento en solicitudes abiertas cada 24 horas.",
        "new": "Nueva solicitud", "mine": "Mis solicitudes", "back": "Atrás", "menu": "Menú",
        "owner": "📥 <b>Solicitudes de usuarios</b>", "open_list": "Abiertas", "all_list": "Todas",
        "write": "Escribe tu solicitud (hasta {max} caracteres). No envíes contraseñas, códigos de acceso, tokens ni datos de pago.",
        "reply_write": "Escribe una respuesta a #{id} (hasta {max} caracteres). No envíes contraseñas, códigos ni secretos.",
        "preview": "<b>Revisa tu solicitud</b>\n\n{body}\n\nAl confirmar, el texto y tu ID de Telegram se guardarán y serán visibles para el propietario del bot.",
        "reply_preview": "<b>Revisa la respuesta a #{id}</b>\n\n{body}\n\nLa respuesta se enviará solo al autor de esta solicitud y se guardará en ella.",
        "close_preview": "¿Cerrar solicitud #{id}? La conversación seguirá disponible, pero no se podrán añadir mensajes.",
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


# Additional copy for durable delivery state and reply history.
COPY["ru"].update({
    "resolve_ticket": "Решено", "resolve_preview": "Закрыть своё обращение #{id}? Переписка останется доступна, но ни вы, ни поддержка больше не сможете добавлять в неё сообщения. Новое обращение можно создать отдельно.",
    "resolved_by_user": "✅ Обращение #{id} отмечено решённым и закрыто. Переписка сохранена.", "already_closed": "Обращение уже закрыто.", "closed_date": "Закрыто: {date} UTC",
    "latest_reply_link": "Открыть последний ответ", "followup_link": "Открыть дополнение",
    "late_followup": "Пока готовился ответ, поступило новое дополнение. Обращение осталось в очереди без ответа.",
    "latest_messages": "Последние сообщения",
    "reply_context": "Последнее сообщение от пользователя",
    "recent_hint": "Сначала обращения с недавними сообщениями. Дата последнего сообщения (UTC) указана в строке обращения.",
    "conversation": "Переписка",
    "add_followup": "Дополнить обращение",
    "followup_item": "Дополнение #{id}",
    "followup_write": "Напишите дополнение к обращению #{id} (до {max} символов, до {limit} дополнений за 24 часа). Не отправляйте пароли, коды входа, токены или платёжные данные.",
    "followup_preview": "<b>Проверьте дополнение к #{id}</b>\n\n{body}\n\nПосле подтверждения текст, ID и время сохранятся в обращении. Их увидите только вы и владелец бота. В уведомлении владельцу будет номер обращения, не сам текст.",
    "followup_saved": "✅ Дополнение к обращению #{id} сохранено. Владелец сможет прочитать его в переписке.",
    "followup_limit": "Лимит дополнений: {limit} за 24 часа. Попробуйте позже.",
    "latest_followup": "Последнее дополнение пользователя",
    "followup_long": "Полный текст доступен в переписке.",
    "new_followup_owner": "📨 Новое дополнение к обращению #{id}. Откройте его в панели поддержки.",
    "retry_followup_preview": "Повторить уведомление о дополнении #{id} в ваш личный чат? Предыдущая отправка не состоялась либо не начиналась.",
    "retry_followup_sent": "✅ Telegram принял уведомление о дополнении #{id}.",
    "retry_followup_failed": "Telegram отклонил уведомление. Дополнение сохранено.",
    "retry_followup_unknown": "Исход отправки уведомления не подтверждён. Повтор недоступен, дополнение сохранено.",
    "role_support": "Поддержка",
    "role_user": "Пользователь",
    "role_you": "Вы",
    "message_saved": "Сохранено",
    "thread_hint": "Сообщения по порядку, от первого к последнему. Нажмите номер сообщения, чтобы прочитать его полностью.",
    "waiting_hint": "Сначала обращения с самым давним сообщением без ответа. Указана дата ожидания (UTC).",
    "waiting_empty": "Нет открытых обращений, ожидающих ответа.",
    "thread_latest_label": "Последнее дополнение",
    "waiting_tab": "Без ответа", "state_waiting": "Ждёт ответа", "state_answered": "Есть ответ",
    "view_ticket": "Открыть обращение",
    "history": "История ответов", "reply_item": "Ответ #{id}", "delivery": "Доставка ответа", "notify": "Уведомление владельца",
    "delivery_pending": "ещё не отправлялось", "delivery_sent": "Telegram принял сообщение", "delivery_failed": "Telegram отклонил отправку",
    "delivery_unknown": "исход неизвестен; повтор недоступен", "retry": "Повторить отправку", "retry_notify": "Повторить уведомление",
    "retry_notify_preview": "Повторить уведомление об обращении #{id} в ваш личный чат? Предыдущая отправка не состоялась либо не начиналась.",
    "retry_reply_preview": "Повторить отправку сохранённого ответа #{id} только автору обращения? Предыдущая отправка не состоялась либо не начиналась.",
    "notify_sent": "✅ Telegram принял уведомление об обращении #{id}.", "notify_failed": "Telegram отклонил уведомление. Обращение сохранено.",
    "notify_unknown": "Исход отправки уведомления не подтверждён. Повтор недоступен, обращение сохранено.",
    "reply_unknown": "Ответ сохранён в обращении #{id}, но исход доставки неизвестен. Повтор отключён, чтобы не отправить дубль.",
    "latest_long": "Полный ответ доступен в истории ответов.",
})
COPY["en"].update({
    "resolve_ticket": "Mark resolved", "resolve_preview": "Close your ticket #{id}? You can still read the conversation, but neither you nor support can add new messages to it. You can create a separate ticket later.",
    "resolved_by_user": "✅ Ticket #{id} is marked resolved and closed. The conversation remains available.", "already_closed": "This ticket is already closed.", "closed_date": "Closed: {date} UTC",
    "latest_reply_link": "Read latest reply", "followup_link": "Read full follow-up",
    "late_followup": "Another follow-up arrived while this reply was being composed. The ticket is still in the unanswered queue.",
    "latest_messages": "Latest messages",
    "reply_context": "Latest message from the user",
    "recent_hint": "Updated conversations first. Each ticket shows its last message date (UTC).",
    "conversation": "Conversation",
    "add_followup": "Add a follow-up",
    "followup_item": "Follow-up #{id}",
    "followup_write": "Add more detail to ticket #{id} (up to {max} characters, {limit} follow-ups per 24 hours). Do not send passwords, login codes, tokens or payment details.",
    "followup_preview": "<b>Review your follow-up to #{id}</b>\n\n{body}\n\nAfter confirming, the text, your ID and the time remain in the ticket. Only you and the bot owner can view these records. The owner receives the ticket number, not the message text, in the notification.",
    "followup_saved": "✅ Your follow-up to ticket #{id} is saved. The owner can read it in the conversation.",
    "followup_limit": "Follow-up limit: {limit} per 24 hours. Please try again later.",
    "latest_followup": "Latest user follow-up",
    "followup_long": "See the conversation for the full text.",
    "new_followup_owner": "📨 New follow-up to ticket #{id}. Open it in your support inbox.",
    "retry_followup_preview": "Retry the notification for follow-up #{id} to your private chat? The previous send was rejected or not attempted.",
    "retry_followup_sent": "✅ Telegram accepted the notification for follow-up #{id}.",
    "retry_followup_failed": "Telegram rejected the notification. The follow-up is saved.",
    "retry_followup_unknown": "Notification outcome is unconfirmed. Retrying is disabled; the follow-up is saved.",
    "role_support": "Support",
    "role_user": "User",
    "role_you": "You",
    "message_saved": "Saved",
    "thread_hint": "Messages in chronological order. Tap a message number to read the full text.",
    "waiting_hint": "Oldest unanswered message first. The date shown is when waiting began (UTC).",
    "waiting_empty": "No open tickets are waiting for an answer.",
    "thread_latest_label": "Latest follow-up",
    "waiting_tab": "Unanswered", "state_waiting": "Awaiting reply", "state_answered": "Reply available",
    "view_ticket": "View ticket",
    "history": "Reply history", "reply_item": "Reply #{id}", "delivery": "Reply delivery", "notify": "Owner notification",
    "delivery_pending": "not attempted", "delivery_sent": "accepted by Telegram", "delivery_failed": "rejected by Telegram",
    "delivery_unknown": "outcome unknown; no retry", "retry": "Retry sending", "retry_notify": "Retry notification",
    "retry_notify_preview": "Retry the notification for ticket #{id} to your private chat? The previous send was rejected or not attempted.",
    "retry_reply_preview": "Retry sending saved reply #{id} only to the ticket sender? The previous send was rejected or not attempted.",
    "notify_sent": "✅ Telegram accepted the notification for ticket #{id}.", "notify_failed": "Telegram rejected the notification. The ticket is saved.",
    "notify_unknown": "Notification outcome is unconfirmed. Retrying is disabled; the ticket is saved.",
    "reply_unknown": "Reply saved to ticket #{id}, but delivery is uncertain. Retrying is disabled to avoid duplicates.",
    "latest_long": "The complete reply is available in reply history.",
})
COPY["uk"].update({
    "resolve_ticket": "Вирішено", "resolve_preview": "Закрити своє звернення #{id}? Листування залишиться доступним, але ні ви, ні підтримка більше не зможете додавати в нього повідомлення. Нове звернення можна створити окремо.",
    "resolved_by_user": "✅ Звернення #{id} позначено вирішеним і закрито. Листування збережено.", "already_closed": "Звернення вже закрито.", "closed_date": "Закрито: {date} UTC",
    "latest_reply_link": "Відкрити останню відповідь", "followup_link": "Відкрити доповнення",
    "late_followup": "Поки готувалася відповідь, надійшло нове доповнення. Звернення залишилося в черзі без відповіді.",
    "latest_messages": "Останні повідомлення",
    "reply_context": "Останнє повідомлення користувача",
    "recent_hint": "Спочатку звернення з недавніми повідомленнями. У рядку звернення зазначено дату останнього повідомлення (UTC).",
    "conversation": "Листування",
    "add_followup": "Доповнити звернення",
    "followup_item": "Доповнення #{id}",
    "followup_write": "Напишіть доповнення до звернення #{id} (до {max} символів, до {limit} доповнень за 24 години). Не надсилайте паролі, коди входу, токени чи платіжні дані.",
    "followup_preview": "<b>Перевірте доповнення до #{id}</b>\n\n{body}\n\nПісля підтвердження текст, ID та час збережуться у зверненні. Їх бачите лише ви та власник бота. Сповіщення власнику містить номер звернення, а не сам текст.",
    "followup_saved": "✅ Доповнення до звернення #{id} збережено. Власник зможе прочитати його в листуванні.",
    "followup_limit": "Ліміт доповнень: {limit} за 24 години. Спробуйте пізніше.",
    "latest_followup": "Останнє доповнення користувача",
    "followup_long": "Повний текст доступний у листуванні.",
    "new_followup_owner": "📨 Нове доповнення до звернення #{id}. Відкрийте його в панелі підтримки.",
    "retry_followup_preview": "Повторити сповіщення про доповнення #{id} у ваш особистий чат? Попереднє надсилання відхилено або не розпочато.",
    "retry_followup_sent": "✅ Telegram прийняв сповіщення про доповнення #{id}.",
    "retry_followup_failed": "Telegram відхилив сповіщення. Доповнення збережено.",
    "retry_followup_unknown": "Результат надсилання не підтверджено. Повтор недоступний, доповнення збережено.",
    "role_support": "Підтримка",
    "role_user": "Користувач",
    "role_you": "Ви",
    "message_saved": "Збережено",
    "thread_hint": "Повідомлення від першого до останнього. Натисніть номер повідомлення, щоб прочитати його повністю.",
    "waiting_hint": "Спочатку звернення з найдавнішим повідомленням без відповіді. Зазначено дату початку очікування (UTC).",
    "waiting_empty": "Немає відкритих звернень, які чекають на відповідь.",
    "thread_latest_label": "Останнє доповнення",
    "waiting_tab": "Без відповіді", "state_waiting": "Чекає на відповідь", "state_answered": "Є відповідь",
    "view_ticket": "Відкрити звернення",
    "history": "Історія відповідей", "reply_item": "Відповідь #{id}", "delivery": "Доставка відповіді", "notify": "Сповіщення власнику",
    "delivery_pending": "ще не надсилалося", "delivery_sent": "Telegram прийняв повідомлення", "delivery_failed": "Telegram відхилив надсилання",
    "delivery_unknown": "результат невідомий; повтор недоступний", "retry": "Повторити надсилання", "retry_notify": "Повторити сповіщення",
    "retry_notify_preview": "Повторити сповіщення про звернення #{id} у ваш особистий чат? Попереднє надсилання відхилено або не розпочато.",
    "retry_reply_preview": "Повторити надсилання збереженої відповіді #{id} лише автору звернення? Попереднє надсилання відхилено або не розпочато.",
    "notify_sent": "✅ Telegram прийняв сповіщення про звернення #{id}.", "notify_failed": "Telegram відхилив сповіщення. Звернення збережено.",
    "notify_unknown": "Результат надсилання не підтверджено. Повтор недоступний, звернення збережено.",
    "reply_unknown": "Відповідь збережено у зверненні #{id}, але результат доставки невідомий. Повтор вимкнено, щоб уникнути дубля.",
    "latest_long": "Повна відповідь доступна в історії відповідей.",
})
COPY["es"].update({
    "resolve_ticket": "Resolver", "resolve_preview": "¿Cerrar tu solicitud #{id}? Podrás leer la conversación, pero ni tú ni soporte podréis añadir mensajes. Puedes crear otra solicitud más adelante.",
    "resolved_by_user": "✅ La solicitud #{id} se ha marcado como resuelta y cerrada. La conversación sigue disponible.", "already_closed": "La solicitud ya está cerrada.", "closed_date": "Cierre: {date} UTC",
    "latest_reply_link": "Leer última respuesta", "followup_link": "Leer seguimiento completo",
    "late_followup": "Llegó otro mensaje de seguimiento mientras se preparaba la respuesta. La solicitud sigue en la cola sin respuesta.",
    "latest_messages": "Últimos mensajes",
    "reply_context": "Último mensaje del usuario",
    "recent_hint": "Primero las conversaciones actualizadas. Cada solicitud muestra la fecha de su último mensaje (UTC).",
    "conversation": "Conversación",
    "add_followup": "Añadir un mensaje",
    "followup_item": "Seguimiento #{id}",
    "followup_write": "Añade información a la solicitud #{id} (hasta {max} caracteres y {limit} mensajes de seguimiento en 24 horas). No envíes contraseñas, códigos de inicio de sesión, tokens ni datos de pago.",
    "followup_preview": "<b>Revisa tu mensaje para #{id}</b>\n\n{body}\n\nAl confirmar, el texto, tu ID y la hora se guardan en la solicitud. Solo tú y el propietario del bot pueden ver estos datos. El aviso al propietario contiene el número de la solicitud, no el texto del mensaje.",
    "followup_saved": "✅ Se ha guardado tu mensaje para la solicitud #{id}. El propietario puede leerlo en la conversación.",
    "followup_limit": "Límite de seguimiento: {limit} mensajes cada 24 horas. Inténtalo más tarde.",
    "latest_followup": "Último mensaje del usuario",
    "followup_long": "El texto completo está en la conversación.",
    "new_followup_owner": "📨 Nuevo mensaje para la solicitud #{id}. Ábrelo en el panel de soporte.",
    "retry_followup_preview": "¿Reintentar el aviso del seguimiento #{id} a tu chat privado? El envío anterior fue rechazado o no se inició.",
    "retry_followup_sent": "✅ Telegram aceptó el aviso del seguimiento #{id}.",
    "retry_followup_failed": "Telegram rechazó el aviso. El mensaje se ha guardado.",
    "retry_followup_unknown": "No se confirmó el resultado del aviso. No se puede reintentar; el mensaje se ha guardado.",
    "role_support": "Soporte",
    "role_user": "Usuario",
    "role_you": "Tú",
    "message_saved": "Guardado",
    "thread_hint": "Mensajes en orden cronológico. Toca un número de mensaje para leerlo completo.",
    "waiting_hint": "Primero el mensaje sin respuesta más antiguo. Se muestra la fecha en que empezó la espera (UTC).",
    "waiting_empty": "No hay solicitudes abiertas pendientes de respuesta.",
    "thread_latest_label": "Último seguimiento",
    "waiting_tab": "Sin respuesta", "state_waiting": "Espera respuesta", "state_answered": "Con respuesta",
    "view_ticket": "Ver solicitud",
    "history": "Historial de respuestas", "reply_item": "Respuesta #{id}", "delivery": "Entrega de respuesta", "notify": "Aviso al propietario",
    "delivery_pending": "envío no iniciado", "delivery_sent": "aceptado por Telegram", "delivery_failed": "rechazado por Telegram",
    "delivery_unknown": "resultado desconocido; sin reintento", "retry": "Reintentar envío", "retry_notify": "Reintentar aviso",
    "retry_notify_preview": "¿Reintentar el aviso de la solicitud #{id} a tu chat privado? El envío anterior fue rechazado o no se inició.",
    "retry_reply_preview": "¿Reintentar la respuesta guardada #{id} solo al autor de la solicitud? El envío anterior fue rechazado o no se inició.",
    "notify_sent": "✅ Telegram aceptó el aviso de la solicitud #{id}.", "notify_failed": "Telegram rechazó el aviso. La solicitud se ha guardado.",
    "notify_unknown": "No se confirmó el resultado del aviso. El reintento está desactivado; la solicitud se ha guardado.",
    "reply_unknown": "Respuesta guardada en #{id}, pero se desconoce el resultado de la entrega. El reintento está desactivado para evitar duplicados.",
    "latest_long": "La respuesta completa está disponible en el historial.",
})


def _t(lang):
    return COPY.get(lang, COPY["en"])


def _kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


def _private(message, user_id):
    chat = getattr(message, "chat", None)
    return chat is not None and chat.type == ChatType.PRIVATE and chat.id == user_id


def _bounded(body):
    # Shared by chat and web: reject non-text controls and invalid Unicode before
    # SQLite/Telegram encoding, and bound even an entirely padded raw submission.
    if not isinstance(body, str) or len(body) > 4096:
        return False
    stripped = body.strip()
    return (1 <= len(stripped) <= MAX_TEXT
            and all(c in "\n\r\t" or unicodedata.category(c) not in ("Cc", "Cs") for c in stripped))


def _nonce_ok(nonce):
    return isinstance(nonce, str) and 0 < len(nonce) <= 256 and nonce.isascii() and all(c.isprintable() for c in nonce)


def _record_id(value):
    return type(value) is int and 0 < value < 2**63


def _decimal_arg(raw, *, minimum, maximum):
    if (not isinstance(raw, str) or not 1 <= len(raw) <= len(str(maximum))
            or not raw.isascii() or not raw.isdigit()):
        raise ValueError("Malformed support argument")
    value = int(raw)
    if not minimum <= value <= maximum:
        raise ValueError("Out-of-range support argument")
    return value


@dataclass(frozen=True)
class Ticket:
    id: int
    user_id: int
    lang: str
    body: str
    created: float
    status: str
    latest_reply: str | None = None
    notify_state: str = "unknown"
    notify_owner_id: int | None = None
    latest_reply_state: str | None = None
    waiting_since: float | None = None
    latest_followup_id: int | None = None
    latest_followup_body: str | None = None
    thread_count: int = 1
    latest_followup_created: float | None = None
    latest_reply_created: float | None = None
    latest_reply_id: int | None = None
    closed_at: float | None = None


@dataclass(frozen=True)
class SupportReply:
    id: int
    ticket_id: int
    body: str
    created: float
    delivery_state: str


@dataclass(frozen=True)
class Followup:
    id: int
    ticket_id: int
    body: str
    created: float
    notify_state: str
    notify_owner_id: int | None


@dataclass(frozen=True)
class Draft:
    kind: str
    token: str
    timestamp: float
    ticket_id: int | None = None
    body: str | None = None
    reply_id: int | None = None
    through_followup_id: int = 0


# Unconfirmed text lives only here, never in the SQLite database. A restart safely invalidates previews.
USER_DRAFT_KINDS = frozenset(("new", "followup", "resolve"))
_drafts: dict[int, Draft] = {}


def _new_draft(user_id, kind, ticket_id=None, body=None, reply_id=None, through_followup_id=0):
    now = time.time()
    for key in list(_drafts):
        if now - _drafts[key].timestamp >= DRAFT_TTL:
            _drafts.pop(key, None)
    if len(_drafts) >= 2048:
        _drafts.pop(next(iter(_drafts)), None)
    draft = Draft(kind, secrets.token_urlsafe(18), now, ticket_id, body, reply_id, through_followup_id)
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


def has_user_draft(user_id: int) -> bool:
    """Only a user's own support submission or closure can bypass onboarding for their rights."""
    draft = _draft_for(user_id)
    return bool(draft and draft.kind in USER_DRAFT_KINDS)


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
        await db.execute("CREATE TABLE IF NOT EXISTS support_followups "
                         "(id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, "
                         "ticket_id INTEGER NOT NULL, body TEXT NOT NULL, created REAL NOT NULL, "
                         "notify_state TEXT NOT NULL DEFAULT 'pending', notify_owner_id INTEGER NOT NULL)")
        await db.execute("CREATE INDEX IF NOT EXISTS support_followups_ticket ON support_followups (ticket_id, id)")
        await db.execute("CREATE INDEX IF NOT EXISTS support_followups_created ON support_followups (ticket_id, created)")
        # Old rows never recorded delivery; do not assume rejection and resend them.
        for table, additions in (
            ("support_tickets", (("notify_state", "TEXT NOT NULL DEFAULT 'unknown'"),
                                 ("notify_owner_id", "INTEGER"))),
            ("support_replies", (("delivery_state", "TEXT NOT NULL DEFAULT 'unknown'"),
                                 ("answered_through", "INTEGER NOT NULL DEFAULT 0"))),
        ):
            async with db.execute(f"PRAGMA table_info({table})") as cur:
                columns = {row[1] for row in await cur.fetchall()}
            for name, declaration in additions:
                if name not in columns:
                    await db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
        await db.execute("CREATE INDEX IF NOT EXISTS support_replies_ack ON support_replies (ticket_id, answered_through)")


async def _one(db, sql, *args):
    async with db.execute(sql, args) as cur:
        return await cur.fetchone()


async def _rate_count(db, user_id, now):
    row = await _one(db, "SELECT COUNT(*) FROM support_tickets WHERE user_id = ? AND created > ?", user_id, now - WINDOW)
    return row[0]


async def submit_ticket(user_id: int, lang: str, body: str, nonce: str):
    """Only called after explicit confirmation. Return (ticket id, newly created) or None at rate limit."""
    owner_id = billing.ADMIN_ID
    if not owner_id or type(user_id) is not int or not 0 < user_id < 2**52 or not _bounded(body) or not _nonce_ok(nonce):
        raise ValueError("Invalid support submission")
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        existing = await _one(db, "SELECT id,user_id,body FROM support_tickets WHERE nonce = ?", nonce)
        if existing:
            return (existing[0], False) if existing[1] == user_id and existing[2] == body.strip() else None
        now = time.time()
        if await _rate_count(db, user_id, now) >= DAILY_LIMIT:
            return None
        cur = await db.execute("INSERT INTO support_tickets (nonce,user_id,lang,body,created,notify_state,notify_owner_id) "
                               "VALUES (?,?,?,?,?,'pending',?)",
                               (nonce, user_id, lang if lang in COPY else "en", body.strip(), now, owner_id))
        return cur.lastrowid, True


async def ticket_for(viewer_id: int, ticket_id: int, *, owner: bool = False) -> Ticket | None:
    if (owner and not billing.is_admin(viewer_id)) or not _record_id(ticket_id):
        return None
    async with storage._db() as db:
        private_fields = ("t.notify_state,t.notify_owner_id,"
                          "(SELECT delivery_state FROM support_replies WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1)"
                          if owner else "'unknown',NULL,NULL")
        sql = ("SELECT t.id,t.user_id,t.lang,t.body,t.created,t.status,"
               "(SELECT body FROM support_replies WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1), "
               + private_fields + f", {WAITING_SINCE_SQL}, "
               "(SELECT id FROM support_followups WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1), "
               "(SELECT body FROM support_followups WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1), "
               "1 + (SELECT COUNT(*) FROM support_followups WHERE ticket_id = t.id) "
               "+ (SELECT COUNT(*) FROM support_replies WHERE ticket_id = t.id), "
               "(SELECT created FROM support_followups WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1), "
               "(SELECT created FROM support_replies WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1), "
               "(SELECT id FROM support_replies WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1), "
               "t.closed_at FROM support_tickets t WHERE t.id = ?")
        args = (ticket_id,)
        if not owner:
            sql += " AND t.user_id = ?"
            args += (viewer_id,)
        row = await _one(db, sql, *args)
        return Ticket(*row) if row else None


async def reply_for(viewer_id: int, reply_id: int, *, owner: bool = False) -> SupportReply | None:
    if (owner and not billing.is_admin(viewer_id)) or not _record_id(reply_id):
        return None
    state = "r.delivery_state" if owner else "'unknown'"
    async with storage._db() as db:
        sql = (f"SELECT r.id,r.ticket_id,r.body,r.created,{state} "
               "FROM support_replies r JOIN support_tickets t ON t.id = r.ticket_id WHERE r.id = ?")
        args = (reply_id,)
        if not owner:
            sql += " AND t.user_id = ?"
            args += (viewer_id,)
        row = await _one(db, sql, *args)
        return SupportReply(*row) if row else None


async def followup_for(viewer_id: int, followup_id: int, *, owner: bool = False) -> Followup | None:
    if (owner and not billing.is_admin(viewer_id)) or not _record_id(followup_id):
        return None
    fields = "f.notify_state,f.notify_owner_id" if owner else "'unknown',NULL"
    sql = (f"SELECT f.id,f.ticket_id,f.body,f.created,{fields} "
           "FROM support_followups f JOIN support_tickets t ON t.id = f.ticket_id WHERE f.id = ?")
    args = (followup_id,)
    if not owner:
        sql += " AND t.user_id = ?"
        args += (viewer_id,)
    async with storage._db() as db:
        row = await _one(db, sql, *args)
        return Followup(*row) if row else None


async def _followup_count(db, user_id, now):
    row = await _one(db, "SELECT COUNT(*) FROM support_followups f "
                     "JOIN support_tickets t ON t.id = f.ticket_id WHERE t.user_id = ? AND f.created > ?",
                     user_id, now - WINDOW)
    return row[0]


async def limits_for_user(user_id: int) -> dict:
    """Current private support quotas (advisory; confirmation rechecks them in its write transaction)."""
    if type(user_id) is not int or not 0 < user_id < 2**52:
        raise ValueError("Invalid support user")
    now = time.time()
    async with storage._db() as db:
        await db.execute("BEGIN")
        new_count = await _rate_count(db, user_id, now)
        followup_count = await _followup_count(db, user_id, now)
    return {
        "available": bool(billing.ADMIN_ID),
        "new_remaining": max(0, DAILY_LIMIT - new_count),
        "followup_remaining": max(0, FOLLOWUP_DAILY_LIMIT - followup_count),
        "new_limit": DAILY_LIMIT,
        "followup_limit": FOLLOWUP_DAILY_LIMIT,
        "window_sec": WINDOW,
        "max_text": MAX_TEXT,
    }


async def save_followup(user_id: int, ticket_id: int, body: str, nonce: str):
    """Only after the author confirms. No notification or row without ownership and open status."""
    owner_id = billing.ADMIN_ID
    if (type(user_id) is not int or not 0 < user_id < 2**52 or not owner_id or not _record_id(ticket_id)
            or not _bounded(body) or not _nonce_ok(nonce)):
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        ticket = await _one(db, "SELECT user_id,status FROM support_tickets WHERE id = ?", ticket_id)
        if not ticket or ticket[0] != user_id:
            return None
        existing = await _one(db, "SELECT ticket_id,id,body FROM support_followups WHERE nonce = ?", nonce)
        if existing:
            return (existing[1], False) if existing[0] == ticket_id and existing[2] == body.strip() else None
        if ticket[1] != "open":
            return None
        now = time.time()
        if await _followup_count(db, user_id, now) >= FOLLOWUP_DAILY_LIMIT:
            return None
        cur = await db.execute("INSERT INTO support_followups "
                               "(nonce,ticket_id,body,created,notify_state,notify_owner_id) "
                               "VALUES (?,?,?,?,'pending',?)",
                               (nonce, ticket_id, body.strip(), now, owner_id))
        return cur.lastrowid, True


async def _conversation_page(viewer_id, ticket_id, page, *, owner=False):
    if ((owner and not billing.is_admin(viewer_id)) or not _record_id(ticket_id)
            or type(page) is not int or not 0 <= page <= 10000):
        return [], False
    # Redact transport state before selecting records for a user-facing view.
    original_state = "notify_state" if owner else "'unknown'"
    followup_state = "f.notify_state" if owner else "'unknown'"
    reply_state = "r.delivery_state" if owner else "'unknown'"
    permitted = "SELECT * FROM support_tickets WHERE id = ?"
    args = (ticket_id,)
    if not owner:
        permitted += " AND user_id = ?"
        args += (viewer_id,)
    sql = f"""WITH permitted AS ({permitted}), entries(kind,id,created,body,state) AS (
        SELECT 'initial',id,created,body,{original_state} FROM permitted
        UNION ALL
        SELECT 'followup',f.id,f.created,f.body,{followup_state} FROM support_followups f
        JOIN permitted t ON t.id=f.ticket_id
        UNION ALL
        SELECT 'reply',r.id,r.created,r.body,{reply_state} FROM support_replies r
        JOIN permitted t ON t.id=r.ticket_id
    ) SELECT kind,id,created,body,state FROM entries
       ORDER BY CASE kind WHEN 'initial' THEN 0 ELSE 1 END, created ASC,
                CASE kind WHEN 'followup' THEN 0 ELSE 1 END, id ASC
       LIMIT ? OFFSET ?"""
    rows = await storage._rows(sql, *args, PAGE + 1, PAGE * page)
    return rows[:PAGE], len(rows) > PAGE


async def _reply_page(viewer_id: int, ticket_id: int, page: int, *, owner=False):
    if owner and not billing.is_admin(viewer_id):
        return [], False
    state = "r.delivery_state" if owner else "'unknown'"
    sql = (f"SELECT r.id,r.created,{state} FROM support_replies r "
           "JOIN support_tickets t ON t.id = r.ticket_id WHERE t.id = ?")
    args = (ticket_id,)
    if not owner:
        sql += " AND t.user_id = ?"
        args += (viewer_id,)
    sql += " ORDER BY r.id DESC LIMIT ? OFFSET ?"
    rows = await storage._rows(sql, *args, PAGE + 1, PAGE * page)
    return rows[:PAGE], len(rows) > PAGE


async def _list_for(viewer_id, page, owner=False, all_status=False, *, waiting_only=False):
    if ((owner and not billing.is_admin(viewer_id)) or (waiting_only and not owner)
            or type(page) is not int or not 0 <= page <= 10000):
        return [], False
    activity = ("MAX(t.created, COALESCE((SELECT created FROM support_followups "
                "WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1),t.created), "
                "COALESCE((SELECT created FROM support_replies "
                "WHERE ticket_id = t.id ORDER BY id DESC LIMIT 1),t.created))")
    sql, args = (f"SELECT t.id,t.status,({activity}) AS activity_at, "
                 f"({WAITING_SINCE_SQL}) AS waiting_since FROM support_tickets t", ())
    if not owner:
        sql += " WHERE t.user_id = ?"
        args = (viewer_id,)
    elif waiting_only:
        sql += f" WHERE t.status = 'open' AND ({WAITING_SINCE_SQL}) IS NOT NULL"
    elif not all_status:
        sql += " WHERE t.status = 'open'"
    sql += " ORDER BY waiting_since ASC,t.id ASC" if waiting_only else " ORDER BY activity_at DESC,t.id DESC"
    rows = await storage._rows(sql + " LIMIT ? OFFSET ?", *args, PAGE + 1, PAGE * page)
    return [(tid, status, waiting if waiting_only else activity_at, waiting is None)
            for tid, status, activity_at, waiting in rows[:PAGE]], len(rows) > PAGE


async def close_ticket(owner_id: int, ticket_id: int) -> bool:
    if not billing.is_admin(owner_id):
        return False
    async with storage._db() as db:
        cur = await db.execute("UPDATE support_tickets SET status = 'closed', closed_at = ? WHERE id = ? AND status = 'open'",
                               (time.time(), ticket_id))
        return cur.rowcount == 1


async def close_own_ticket(uid: int, tid: int) -> bool:
    """Close exactly the authenticated author's open ticket after their confirmation."""
    if type(uid) is not int or not 0 < uid < 2**52 or not _record_id(tid):
        return False
    async with storage._db() as db:
        cur = await db.execute("UPDATE support_tickets SET status='closed',closed_at=? "
                               "WHERE id=? AND user_id=? AND status='open'", (time.time(), tid, uid))
        return cur.rowcount == 1


async def save_reply(owner_id: int, ticket_id: int, body: str, nonce: str, *, through_followup_id: int = 0):
    """Only after owner confirms. Return (user_id, lang, newly created, reply_id)."""
    if (not billing.is_admin(owner_id) or not _record_id(ticket_id) or not _bounded(body) or not _nonce_ok(nonce)
            or type(through_followup_id) is not int or not 0 <= through_followup_id < 2**63):
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db, "SELECT user_id,lang,status FROM support_tickets WHERE id = ?", ticket_id)
        if not row or row[2] != "open":
            return None
        existing = await _one(db, "SELECT ticket_id,id FROM support_replies WHERE nonce = ?", nonce)
        if existing:
            return (row[0], row[1], False, existing[1]) if existing[0] == ticket_id else None
        if through_followup_id and not await _one(db, "SELECT 1 FROM support_followups WHERE ticket_id = ? AND id = ?",
                                                   ticket_id, through_followup_id):
            return None
        cur = await db.execute("INSERT INTO support_replies "
                               "(nonce,ticket_id,body,created,delivery_state,answered_through) "
                               "VALUES (?,?,?,?,'pending',?)", (nonce, ticket_id, body.strip(), time.time(),
                                                               through_followup_id))
        return row[0], row[1], True, cur.lastrowid


async def _claim_notification(ticket_id: int):
    """Durably claim exactly one send to the owner selected when the ticket was created."""
    owner_id = billing.ADMIN_ID
    if not owner_id:
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db, "SELECT t.notify_owner_id, u.lang FROM support_tickets t "
                         "LEFT JOIN users u ON u.id = t.notify_owner_id WHERE t.id = ? "
                         "AND t.notify_owner_id = ? AND t.notify_state IN ('pending','failed')", ticket_id, owner_id)
        if not row:
            return None
        await db.execute("UPDATE support_tickets SET notify_state = 'sending' WHERE id = ?", (ticket_id,))
        return row[0], row[1] or "ru"


async def _claim_followup(followup_id: int):
    """Claim an owner notification, bound to the owner selected at submission."""
    owner_id = billing.ADMIN_ID
    if not owner_id:
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db, "SELECT f.notify_owner_id,u.lang,f.ticket_id FROM support_followups f "
                         "LEFT JOIN users u ON u.id=f.notify_owner_id WHERE f.id = ? "
                         "AND f.notify_owner_id = ? AND f.notify_state IN ('pending','failed')",
                         followup_id, owner_id)
        if not row:
            return None
        await db.execute("UPDATE support_followups SET notify_state='sending' WHERE id = ?", (followup_id,))
        return row[0], row[1] or "ru", row[2]


async def _claim_reply(owner_id: int, reply_id: int):
    if not billing.is_admin(owner_id):
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db, "SELECT t.user_id,COALESCE(u.lang,t.lang),t.id,r.body,t.status FROM support_replies r "
                         "JOIN support_tickets t ON t.id = r.ticket_id LEFT JOIN users u ON u.id = t.user_id "
                         "WHERE r.id = ? AND r.delivery_state IN ('pending','failed')", reply_id)
        if not row:
            return None
        await db.execute("UPDATE support_replies SET delivery_state = 'sending' WHERE id = ?", (reply_id,))
        return row


async def _finish_delivery(kind: str, record_id: int, state: str) -> str:
    # The claim was committed before sending. If status cannot be saved, 'sending' is
    # deliberately treated as unknown, never as retryable, even after a restart.
    sql = {
        "notification": "UPDATE support_tickets SET notify_state = ? WHERE id = ? AND notify_state = 'sending'",
        "followup": "UPDATE support_followups SET notify_state = ? WHERE id = ? AND notify_state = 'sending'",
        "reply": "UPDATE support_replies SET delivery_state = ? WHERE id = ? AND delivery_state = 'sending'",
    }[kind]
    try:
        async with storage._db() as db:
            cur = await db.execute(sql, (state, record_id))
            if cur.rowcount != 1:
                return "unknown"
    except sqlite3.Error:
        logger.warning("Support %s %s outcome could not be recorded", kind, record_id)
        return "unknown"
    return state


async def _send_claimed(bot, *, kind, record_id, recipient, text, markup):
    try:
        await bot.send_message(recipient, text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
        state = "sent"
    except DEFINITE_REJECTIONS as error:
        logger.info("Support %s %s rejected (%s)", kind, record_id, type(error).__name__)
        state = "failed"
    except Exception as error:
        # Do not log the body or Telegram exception text: it may contain user material.
        # A connection timeout or server error might be reported after the server accepted the message.
        logger.warning("Support %s %s outcome unknown (%s)", kind, record_id, type(error).__name__)
        state = "unknown"
    return await _finish_delivery(kind, record_id, state)


async def _deliver_notification(bot, ticket_id: int):
    try:
        claim = await _claim_notification(ticket_id)
    except sqlite3.Error:
        logger.warning("Support notification %s could not be claimed", ticket_id)
        return "unknown"
    if not claim:
        return None
    recipient, lang = claim
    if not billing.is_admin(recipient):
        # Ownership changed before dispatch; no API call was attempted.
        await _finish_delivery("notification", ticket_id, "pending")
        return None
    t = _t(lang)
    return await _send_claimed(bot, kind="notification", record_id=ticket_id, recipient=recipient,
                               text=t["new_owner"].format(id=ticket_id),
                               markup=_kb([(t["detail"].format(id=ticket_id), f"support:owner_read:{ticket_id}")]))


async def _deliver_followup(bot, followup_id: int):
    try:
        claim = await _claim_followup(followup_id)
    except sqlite3.Error:
        logger.warning("Support follow-up %s could not be claimed", followup_id)
        return "unknown"
    if not claim:
        return None
    recipient, lang, ticket_id = claim
    if not billing.is_admin(recipient):
        await _finish_delivery("followup", followup_id, "pending")
        return None
    t = _t(lang)
    # Private content remains in the ticket; only its numeric pointer is announced.
    return await _send_claimed(bot, kind="followup", record_id=followup_id, recipient=recipient,
                               text=t["new_followup_owner"].format(id=ticket_id),
                               markup=_kb([(t["followup_item"].format(id=followup_id), f"support:owner_followup_read:{followup_id}")],
                                          [(t["detail"].format(id=ticket_id), f"support:owner_read:{ticket_id}")]))


async def _deliver_reply(bot, owner_id: int, reply_id: int):
    try:
        claim = await _claim_reply(owner_id, reply_id)
    except sqlite3.Error:
        logger.warning("Support reply %s could not be claimed", reply_id)
        return "unknown"
    if not claim:
        return None
    recipient, lang, ticket_id, body, ticket_status = claim
    if not billing.is_admin(owner_id):
        await _finish_delivery("reply", reply_id, "pending")
        return None
    t = _t(lang)
    rows = [[(t["detail"].format(id=ticket_id), f"support:read:{ticket_id}")]]
    if ticket_status == "open":
        rows.append([(t["add_followup"], f"support:followup:{ticket_id}"),
                     (t["resolve_ticket"], f"support:resolve:{ticket_id}")])
    return await _send_claimed(bot, kind="reply", record_id=reply_id, recipient=recipient,
                               text=t["reply_user"].format(id=ticket_id, body=escape(body)), markup=_kb(*rows))


def _status_label(t, state):
    key = state if state in ("pending", "sent", "failed") else "unknown"
    return t[f"delivery_{key}"]


def _ticket_state(t, status, has_reply):
    if status != "open":
        return t["state_closed"]
    return t["state_answered"] if has_reply else t["state_waiting"]


def _user_ticket_actions(t, ticket_id):
    return [(t["add_followup"], f"support:followup:{ticket_id}"),
            (t["resolve_ticket"], f"support:resolve:{ticket_id}")]


def _last_conversation_page(ticket):
    return min(10000, max(0, (ticket.thread_count - 1) // PAGE))


def _conversation_links(t, ticket, owner):
    route = f"support:{'owner_' if owner else ''}conversation:{ticket.id}"
    row = [(t["conversation"], f"{route}:0")]
    last = _last_conversation_page(ticket)
    if last:
        row.append((t["latest_messages"], f"{route}:{last}"))
    return row


def _confirm_kb(t, draft):
    return _kb([(t["confirm"], f"support:confirm:{draft.token}"), (t["cancel"], f"support:cancel:{draft.token}")])


async def _answer(message, text, markup=None):
    return await message.answer(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)


async def _show_home(message, lang):
    t = _t(lang)
    await menu_ui.answer(message, t["home"], reply_markup=_kb([(t["new"], "support:new")], [(t["mine"], "support:mine:0")], [(t["menu"], "menu_new")]), parse_mode="HTML", disable_web_page_preview=True)


async def _show_list(message, user_id, lang, page=0, owner=False, all_status=False, *, waiting_only=False):
    t = _t(lang)
    items, more = await _list_for(user_id, page, owner, all_status, waiting_only=waiting_only)
    prefix = "mine"
    if owner:
        prefix = "owner_waiting" if waiting_only else "owner_all" if all_status else "owner_open"
    action = "owner_read" if owner else "read"
    origin = f":{prefix}:{page}" if page or waiting_only or all_status else ""
    rows = []
    for ticket_id, status, created, has_reply in items:
        date = datetime.fromtimestamp(created, timezone.utc).strftime("%Y-%m-%d")
        label = f"#{ticket_id} · {_ticket_state(t, status, has_reply)} · {date}"
        rows.append([(label, f"support:{action}:{ticket_id}{origin}")])
    nav = []
    if page:
        nav.append((t["prev"], f"support:{prefix}:{page - 1}"))
    if more:
        nav.append((t["next"], f"support:{prefix}:{page + 1}"))
    if nav:
        rows.append(nav)
    if owner:
        tabs = (("owner_waiting", "waiting_tab"), ("owner_open", "open_list"), ("owner_all", "all_list"))
        rows.append([(t[label], f"support:{key}:0") for key, label in tabs if key != prefix])
        rows.append([(t["back"], "admin")])
        current = next(t[label] for key, label in tabs if key == prefix)
        title = f"{t['owner']} · {current}"
        if waiting_only and items:
            title += "\n" + t["waiting_hint"]
    else:
        rows.append([(t["back"], "support:home")])
        title = f"<b>{t['mine']}</b>"
    if items and not waiting_only:
        title += "\n\n" + t["recent_hint"]
    elif not items:
        title += "\n\n" + t["waiting_empty" if waiting_only and not page else "empty"]
    await menu_ui.answer(message, title, reply_markup=_kb(*rows), parse_mode="HTML", disable_web_page_preview=True)


async def _show_ticket(message, viewer, ticket_id, lang, owner=False, *, back=None):
    t = _t(lang)
    ticket = await ticket_for(viewer, ticket_id, owner=owner)
    if ticket is None:
        await _answer(message, t["denied"])
        return
    date = datetime.fromtimestamp(ticket.created, timezone.utc).strftime("%Y-%m-%d %H:%M")
    text = f"<b>{t['detail'].format(id=ticket.id)}</b> · {_ticket_state(t, ticket.status, ticket.waiting_since is None)}\n{date} UTC"
    if ticket.status == "closed" and ticket.closed_at is not None:
        closed = datetime.fromtimestamp(ticket.closed_at, timezone.utc).strftime("%Y-%m-%d %H:%M")
        text += "\n" + t["closed_date"].format(date=closed)
    if owner:
        text += f"\n{t['sender']}: <code>{ticket.user_id}</code>"
        text += f"\n{t['notify']}: {_status_label(t, ticket.notify_state)}"
    text += "\n\n" + escape(ticket.body)
    rows = []
    overflow_links = []
    prefix = "owner_" if owner else ""
    if ticket.latest_followup_id:
        when = datetime.fromtimestamp(ticket.latest_followup_created, timezone.utc).strftime("%Y-%m-%d %H:%M")
        heading = f"\n\n<b>{t['latest_followup'] if owner else t['thread_latest_label']}</b> · {when} UTC"
        full = heading + "\n" + escape(ticket.latest_followup_body or "")
        if len((text + full).encode("utf-16-le")) // 2 <= 3800:
            text += full
        else:
            text += heading + "\n" + t["followup_long"]
            overflow_links.append((t["followup_link"], f"support:{prefix}followup_read:{ticket.latest_followup_id}"))
    if ticket.latest_reply:
        when = datetime.fromtimestamp(ticket.latest_reply_created, timezone.utc).strftime("%Y-%m-%d %H:%M")
        preview = f"\n\n<b>{t['latest']}</b> · {when} UTC"
        if owner:
            preview += f" · {_status_label(t, ticket.latest_reply_state)}"
        full = preview + "\n" + escape(ticket.latest_reply)
        if len((text + full).encode("utf-16-le")) // 2 <= 3800:
            text += full
        else:
            text += preview + "\n" + t["latest_long"]
            overflow_links.append((t["latest_reply_link"], f"support:{prefix}reply_read:{ticket.latest_reply_id}"))
    rows.append(_conversation_links(t, ticket, owner))
    if overflow_links:
        rows.append(overflow_links)
    if not owner and ticket.status == "open":
        rows.append(_user_ticket_actions(t, ticket_id))
    if owner and ticket.status == "open":
        rows.append([(t["reply"], f"support:owner_reply:{ticket_id}"), (t["close"], f"support:owner_close:{ticket_id}")])
    if owner and ticket.notify_owner_id == viewer and ticket.notify_state in RETRYABLE_DELIVERY:
        rows.append([(t["retry_notify"], f"support:owner_retry_notify:{ticket_id}")])
    rows.append([(t["back"], back or ("support:owner" if owner else "support:mine:0"))])
    await menu_ui.answer(message, text, reply_markup=_kb(*rows), disposable=False, parse_mode="HTML", disable_web_page_preview=True)


async def _show_history(message, viewer, ticket_id, page, lang, owner=False):
    t = _t(lang)
    if not await ticket_for(viewer, ticket_id, owner=owner):
        await _answer(message, t["denied"])
        return
    replies, more = await _reply_page(viewer, ticket_id, page, owner=owner)
    action = "owner_reply_read" if owner else "reply_read"
    history = "owner_history" if owner else "history"
    rows = []
    for reply_id, created, state in replies:
        date = datetime.fromtimestamp(created, timezone.utc).strftime("%Y-%m-%d %H:%M")
        label = f"{t['reply_item'].format(id=reply_id)} · {date} UTC"
        if owner:
            label += {"sent": " ✅", "failed": " ⚠️", "pending": " ⏳"}.get(state, " ❔")
        rows.append([(label, f"support:{action}:{reply_id}")])
    nav = []
    if page:
        nav.append((t["prev"], f"support:{history}:{ticket_id}:{page - 1}"))
    if more:
        nav.append((t["next"], f"support:{history}:{ticket_id}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([(t["back"], f"support:{'owner_read' if owner else 'read'}:{ticket_id}")])
    text = f"<b>{t['history']}</b> · {t['detail'].format(id=ticket_id)}"
    if not replies:
        text += "\n\n" + t["empty"]
    await menu_ui.answer(message, text, reply_markup=_kb(*rows), parse_mode="HTML", disable_web_page_preview=True)


async def _show_conversation(message, viewer, ticket_id, page, lang, owner=False):
    t = _t(lang)
    ticket = await ticket_for(viewer, ticket_id, owner=owner)
    if not ticket:
        await _answer(message, t["denied"])
        return
    prefix = "owner_" if owner else ""
    route = f"support:{prefix}conversation:{ticket_id}"
    page = min(page, _last_conversation_page(ticket))
    entries, more = await _conversation_page(viewer, ticket_id, page, owner=owner)
    lines = [f"<b>{t['conversation']}</b> · {t['detail'].format(id=ticket_id)}",
             _ticket_state(t, ticket.status, ticket.waiting_since is None), "", t["thread_hint"]]
    rows = []
    user_label = t["role_user" if owner else "role_you"]
    for n, (kind, record_id, created, body, state) in enumerate(entries, page * PAGE + 1):
        role = t["role_support"] if kind == "reply" else user_label
        date = datetime.fromtimestamp(created, timezone.utc).strftime("%Y-%m-%d %H:%M")
        if kind == "initial":
            action = f"support:{prefix}read:{record_id}:{prefix}conversation:{page}"
        elif kind == "reply":
            action = f"support:{prefix}reply_read:{record_id}:{page}"
        else:
            action = f"support:{prefix}followup_read:{record_id}:{page}"
        # This is a synopsis, not a second place where the entire private ticket is copied.
        collapsed = " ".join(body.split())
        excerpt = collapsed if len(collapsed) <= 120 else collapsed[:119].rstrip() + "…"
        state_label = ({"sent": "✓", "failed": "⚠", "pending": "…", "sending": "?"}.get(state, "?")
                       if owner else t["state_answered"] if kind == "reply" else t["message_saved"])
        lines.extend(["", f"<b>{n}. {role}</b> · {date} UTC" + (f" · {state_label}" if state_label else ""),
                      escape(excerpt)])
        rows.append([(f"{n}. {role} · {date}" + (f" {state_label}" if state_label else ""), action)])
    if not entries:
        lines.extend(["", t["empty"]])
    if owner and entries:
        # Keep the status legend short and explicit; unknown is never displayed as delivered.
        lines.extend(["", f"✓ {t['delivery_sent']} · ⚠ {t['delivery_failed']}",
                      f"… {t['delivery_pending']} · ? {t['delivery_unknown']}"])
    nav = []
    if page:
        nav.append((t["prev"], f"{route}:{page-1}"))
    if more:
        nav.append((t["next"], f"{route}:{page+1}"))
    if nav:
        rows.append(nav)
    last = _last_conversation_page(ticket)
    if page < last:
        rows.append([(t["latest_messages"], f"{route}:{last}")])
    if ticket.status == "open":
        rows.append([(t["reply"], f"support:owner_reply:{ticket_id}")] if owner else
                    _user_ticket_actions(t, ticket_id))
    rows.append([(t["back"], f"support:{prefix}read:{ticket_id}")])
    await menu_ui.answer(message, "\n".join(lines), reply_markup=_kb(*rows), parse_mode="HTML",
                         disable_web_page_preview=True)


async def _show_followup(message, viewer, followup_id, lang, owner=False, *, conversation_page=0):
    t = _t(lang)
    msg = await followup_for(viewer, followup_id, owner=owner)
    if not msg:
        await _answer(message, t["denied"])
        return
    date = datetime.fromtimestamp(msg.created, timezone.utc).strftime("%Y-%m-%d %H:%M")
    text = f"<b>{t['followup_item'].format(id=msg.id)}</b> · {t['detail'].format(id=msg.ticket_id)}\n{date} UTC"
    rows = []
    if owner:
        text += f"\n{t['notify']}: {_status_label(t, msg.notify_state)}"
        if msg.notify_owner_id == viewer and msg.notify_state in RETRYABLE_DELIVERY:
            rows.append([(t["retry_notify"], f"support:owner_retry_followup:{msg.id}")])
    else:
        text += f"\n{t['message_saved']}"
    text += "\n\n" + escape(msg.body)
    ticket = await ticket_for(viewer, msg.ticket_id, owner=owner)
    if ticket and ticket.status == "open":
        rows.append([(t["reply"], f"support:owner_reply:{msg.ticket_id}")] if owner else
                    _user_ticket_actions(t, msg.ticket_id))
    prefix = "owner_" if owner else ""
    rows.append([(t["conversation"], f"support:{prefix}conversation:{msg.ticket_id}:{conversation_page}")])
    await menu_ui.answer(message, text, reply_markup=_kb(*rows), disposable=False, parse_mode="HTML",
                         disable_web_page_preview=True)


async def _show_reply(message, viewer, reply_id, lang, owner=False, *, conversation_page=None):
    t = _t(lang)
    reply = await reply_for(viewer, reply_id, owner=owner)
    if not reply:
        await _answer(message, t["denied"])
        return
    date = datetime.fromtimestamp(reply.created, timezone.utc).strftime("%Y-%m-%d %H:%M")
    text = f"<b>{t['reply_item'].format(id=reply.id)}</b> · {t['detail'].format(id=reply.ticket_id)}\n{date} UTC"
    rows = []
    if owner:
        text += f"\n{t['delivery']}: {_status_label(t, reply.delivery_state)}"
        if reply.delivery_state in RETRYABLE_DELIVERY:
            rows.append([(t["retry"], f"support:owner_retry_reply:{reply.id}")])
    text += "\n\n" + escape(reply.body)
    if conversation_page is None:
        rows.append([(t["back"], f"support:{'owner_history' if owner else 'history'}:{reply.ticket_id}:0")])
    else:
        prefix = "owner_" if owner else ""
        rows.append([(t["conversation"], f"support:{prefix}conversation:{reply.ticket_id}:{conversation_page}")])
    await menu_ui.answer(message, text, reply_markup=_kb(*rows), disposable=False, parse_mode="HTML", disable_web_page_preview=True)


def _action_preview(t, draft):
    if draft.kind == "close":
        return t["close_preview"].format(id=draft.ticket_id)
    if draft.kind == "resolve":
        return t["resolve_preview"].format(id=draft.ticket_id)
    if draft.kind == "retry_notify":
        return t["retry_notify_preview"].format(id=draft.ticket_id)
    if draft.kind == "retry_followup":
        return t["retry_followup_preview"].format(id=draft.reply_id)
    return t["retry_reply_preview"].format(id=draft.reply_id) + "\n\n" + escape(draft.body or "")


async def handle_input(message: Message, lang: str) -> bool:
    user = getattr(message, "from_user", None)
    if not user or not _private(message, user.id):
        return False
    draft = _draft_for(user.id)
    if not draft:
        return False
    t = _t(lang)
    if draft.kind not in USER_DRAFT_KINDS and not billing.is_admin(user.id):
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
    if draft.kind in ("close", "resolve", "retry_notify", "retry_reply", "retry_followup"):
        await _answer(message, _action_preview(t, draft), _confirm_kb(t, draft))
        return True
    if not _bounded(body):
        await _answer(message, t["invalid"].format(max=MAX_TEXT), _kb([(t["cancel"], f"support:cancel:{draft.token}")]))
        return True
    fresh = _new_draft(user.id, draft.kind, draft.ticket_id, body.strip(),
                       through_followup_id=draft.through_followup_id)
    if fresh.kind in ("reply", "followup"):
        text = t[f"{fresh.kind}_preview"].format(id=fresh.ticket_id, body=escape(fresh.body))
    else:
        text = t["preview"].format(body=escape(fresh.body))
    await _answer(message, text, _confirm_kb(t, fresh))
    return True


async def _confirm(call, lang, token):
    user_id, message = call.from_user.id, call.message
    t = _t(lang)
    draft = _draft_for(user_id)
    if not draft or draft.token != token or (draft.kind in ("new", "reply", "followup") and not draft.body):
        await call.answer(t["expired"], show_alert=True)
        return
    if draft.kind not in USER_DRAFT_KINDS and not billing.is_admin(user_id):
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
            await _deliver_notification(call.bot, ticket_id)
        await _answer(message, t["saved"].format(id=ticket_id),
                      _kb([(t["view_ticket"], f"support:read:{ticket_id}")], [(t["mine"], "support:mine:0")]))
    elif draft.kind == "followup":
        if not billing.ADMIN_ID:
            await _answer(message, t["unavailable"])
            return
        try:
            result = await save_followup(user_id, draft.ticket_id, draft.body, draft.token)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        if not result:
            ticket = await ticket_for(user_id, draft.ticket_id)
            if ticket and ticket.status == "open":
                async with storage._db() as db:
                    limited = await _followup_count(db, user_id, time.time()) >= FOLLOWUP_DAILY_LIMIT
                reason = t["followup_limit"].format(limit=FOLLOWUP_DAILY_LIMIT) if limited else t["denied"]
            else:
                reason = t["already_closed"] if ticket else t["denied"]
            rows = [_conversation_links(t, ticket, False)] if ticket else []
            rows.append([(t["mine"], "support:mine:0")])
            await _answer(message, reason, _kb(*rows))
            return
        followup_id, created = result
        if created:
            await _deliver_followup(call.bot, followup_id)
        ticket = await ticket_for(user_id, draft.ticket_id)
        rows = [[(t["followup_item"].format(id=followup_id), f"support:followup_read:{followup_id}")]]
        if ticket:
            rows.append(_conversation_links(t, ticket, False))
        await _answer(message, t["followup_saved"].format(id=draft.ticket_id), _kb(*rows))
    elif draft.kind == "resolve":
        try:
            changed = await close_own_ticket(user_id, draft.ticket_id)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        ticket = await ticket_for(user_id, draft.ticket_id)
        if changed:
            text = t["resolved_by_user"].format(id=draft.ticket_id)
        else:
            text = t["already_closed"] if ticket and ticket.status == "closed" else t["denied"]
        rows = [_conversation_links(t, ticket, False)] if ticket else []
        rows.append([(t["mine"], "support:mine:0")])
        await _answer(message, text, _kb(*rows))
    elif draft.kind == "close":
        try:
            closed = await close_ticket(user_id, draft.ticket_id)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        ticket = await ticket_for(user_id, draft.ticket_id, owner=True)
        text = (t["closed"].format(id=draft.ticket_id) if closed else
                t["already_closed"] if ticket and ticket.status == "closed" else t["denied"])
        rows = [_conversation_links(t, ticket, True)] if ticket else []
        rows.append([(t["back"], "support:owner")])
        await _answer(message, text, _kb(*rows))
    elif draft.kind == "reply":
        try:
            result = await save_reply(user_id, draft.ticket_id, draft.body, draft.token,
                                      through_followup_id=draft.through_followup_id)
        except sqlite3.Error:
            _drafts.setdefault(user_id, draft)
            raise
        if not result:
            ticket = await ticket_for(user_id, draft.ticket_id, owner=True)
            reason = t["already_closed"] if ticket and ticket.status == "closed" else t["denied"]
            rows = [_conversation_links(t, ticket, True)] if ticket else []
            rows.append([(t["back"], "support:owner_waiting:0")])
            await _answer(message, reason, _kb(*rows))
            return
        _, _, created, reply_id = result
        state = await _deliver_reply(call.bot, user_id, reply_id) if created else None
        key = {"sent": "reply_sent", "failed": "reply_failed"}.get(state, "reply_unknown")
        ticket = await ticket_for(user_id, draft.ticket_id, owner=True)
        rows = [_conversation_links(t, ticket, True)] if ticket else []
        text = t[key].format(id=draft.ticket_id)
        if ticket and ticket.status == "open" and ticket.waiting_since is not None:
            text += "\n\n" + t["late_followup"]
            if ticket.latest_followup_id:
                rows.append([(t["followup_link"], f"support:owner_followup_read:{ticket.latest_followup_id}")])
        rows.append([(t["back"], "support:owner_waiting:0")])
        await _answer(message, text, _kb(*rows))
    elif draft.kind == "retry_notify":
        state = await _deliver_notification(call.bot, draft.ticket_id)
        key = {"sent": "notify_sent", "failed": "notify_failed", "unknown": "notify_unknown"}.get(state, "denied")
        await _answer(message, t[key].format(id=draft.ticket_id),
                      _kb([(t["back"], f"support:owner_read:{draft.ticket_id}")]))
    elif draft.kind == "retry_followup":
        state = await _deliver_followup(call.bot, draft.reply_id)
        key = {"sent": "retry_followup_sent", "failed": "retry_followup_failed",
               "unknown": "retry_followup_unknown"}.get(state, "denied")
        await _answer(message, t[key].format(id=draft.reply_id),
                      _kb([(t["back"], f"support:owner_followup_read:{draft.reply_id}")]))
    elif draft.kind == "retry_reply":
        state = await _deliver_reply(call.bot, user_id, draft.reply_id)
        key = {"sent": "reply_sent", "failed": "reply_failed", "unknown": "reply_unknown"}.get(state, "denied")
        await _answer(message, t[key].format(id=draft.ticket_id),
                      _kb([(t["back"], f"support:owner_reply_read:{draft.reply_id}")]))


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
    if action in ("home", "new", "owner") and len(parts) != 2:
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
        if draft.kind not in USER_DRAFT_KINDS and not billing.is_admin(user_id):
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer(t["cancelled"], show_alert=True)
        if draft.kind == "new":
            await _show_home(message, lang)
        elif draft.kind in ("followup", "resolve"):
            await _show_ticket(message, user_id, draft.ticket_id, lang)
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
    if action in ("home", "owner", "owner_open", "owner_all", "owner_waiting", "mine", "read", "owner_read", "owner_reply", "owner_close",
                  "history", "owner_history", "reply_read", "owner_reply_read", "owner_retry_notify", "owner_retry_reply",
                  "conversation", "owner_conversation", "followup", "resolve", "followup_read", "owner_followup_read",
                  "owner_retry_followup"):
        _drafts.pop(user_id, None)
    if action == "home":
        await call.answer()
        await _show_home(message, lang)
        return
    if action == "owner":
        await call.answer()
        await _show_list(message, user_id, lang, owner=True)
        return
    if action in ("history", "owner_history", "conversation", "owner_conversation"):
        try:
            if len(parts) != 4:
                raise ValueError
            ticket_id = _decimal_arg(parts[2], minimum=1, maximum=2**63-1)
            page = _decimal_arg(parts[3], minimum=0, maximum=10000)
        except ValueError:
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer()
        if action in ("conversation", "owner_conversation"):
            await _show_conversation(message, user_id, ticket_id, page, lang, owner=action == "owner_conversation")
        else:
            await _show_history(message, user_id, ticket_id, page, lang, owner=action == "owner_history")
        return
    back = None
    conversation_page = None
    if action in ("reply_read", "owner_reply_read", "followup_read", "owner_followup_read") and len(parts) == 4:
        try:
            conversation_page = _decimal_arg(parts[3], minimum=0, maximum=10000)
        except ValueError:
            await call.answer(t["denied"], show_alert=True)
            return
        arg = parts[2]
    if action in ("read", "owner_read") and len(parts) == 5:
        routes = (("owner_open", "owner_all", "owner_waiting", "owner_conversation")
                  if action == "owner_read" else ("mine", "conversation"))
        try:
            if parts[3] not in routes:
                raise ValueError
            page = _decimal_arg(parts[4], minimum=0, maximum=10000)
            arg = parts[2]
            origin_id = _decimal_arg(arg, minimum=1, maximum=2**63-1)
        except ValueError:
            await call.answer(t["denied"], show_alert=True)
            return
        back = (f"support:{parts[3]}:{origin_id}:{page}" if parts[3].endswith("conversation")
                else f"support:{parts[3]}:{page}")
    list_actions = ("mine", "owner_open", "owner_all", "owner_waiting")
    try:
        number = (_decimal_arg(arg, minimum=0, maximum=10000) if action in list_actions else
                  _decimal_arg(arg, minimum=1, maximum=2**63-1))
    except ValueError:
        await call.answer(t["denied"], show_alert=True)
        return
    if action in list_actions:
        await call.answer()
        await _show_list(message, user_id, lang, number, owner=action != "mine",
                         all_status=action == "owner_all", waiting_only=action == "owner_waiting")
    elif action in ("read", "owner_read"):
        await call.answer()
        await _show_ticket(message, user_id, number, lang, owner=action == "owner_read", back=back)
    elif action in ("reply_read", "owner_reply_read"):
        await call.answer()
        await _show_reply(message, user_id, number, lang, owner=action == "owner_reply_read",
                          conversation_page=conversation_page)
    elif action in ("followup_read", "owner_followup_read"):
        await call.answer()
        await _show_followup(message, user_id, number, lang, owner=action == "owner_followup_read",
                             conversation_page=conversation_page or 0)
    elif action == "followup":
        ticket = await ticket_for(user_id, number)
        if not billing.ADMIN_ID:
            await call.answer(t["unavailable"], show_alert=True)
            return
        if not ticket or ticket.status != "open":
            await call.answer(t["already_closed"] if ticket else t["denied"], show_alert=True)
            return
        async with storage._db() as db:
            at_limit = await _followup_count(db, user_id, time.time()) >= FOLLOWUP_DAILY_LIMIT
        if at_limit:
            await call.answer(t["followup_limit"].format(limit=FOLLOWUP_DAILY_LIMIT), show_alert=True)
            return
        draft = _new_draft(user_id, "followup", number)
        await call.answer()
        await _answer(message, t["followup_write"].format(id=number, max=MAX_TEXT, limit=FOLLOWUP_DAILY_LIMIT),
                      _kb([(t["cancel"], f"support:cancel:{draft.token}")]))
    elif action == "resolve":
        ticket = await ticket_for(user_id, number)
        if not ticket or ticket.status != "open":
            await call.answer(t["already_closed"] if ticket else t["denied"], show_alert=True)
            return
        draft = _new_draft(user_id, "resolve", number)
        await call.answer()
        await _answer(message, _action_preview(t, draft), _confirm_kb(t, draft))
    elif action == "owner_retry_followup":
        msg = await followup_for(user_id, number, owner=True)
        if not msg or msg.notify_owner_id != user_id or msg.notify_state not in RETRYABLE_DELIVERY:
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer()
        draft = _new_draft(user_id, "retry_followup", msg.ticket_id, reply_id=number)
        await _answer(message, _action_preview(t, draft), _confirm_kb(t, draft))
    elif action == "owner_retry_notify":
        ticket = await ticket_for(user_id, number, owner=True)
        if not ticket or ticket.notify_owner_id != user_id or ticket.notify_state not in RETRYABLE_DELIVERY:
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer()
        draft = _new_draft(user_id, "retry_notify", number)
        await _answer(message, _action_preview(t, draft), _confirm_kb(t, draft))
    elif action == "owner_retry_reply":
        reply = await reply_for(user_id, number, owner=True)
        if not reply or reply.delivery_state not in RETRYABLE_DELIVERY:
            await call.answer(t["denied"], show_alert=True)
            return
        await call.answer()
        draft = _new_draft(user_id, "retry_reply", reply.ticket_id, body=reply.body, reply_id=number)
        await _answer(message, _action_preview(t, draft), _confirm_kb(t, draft))
    elif action in ("owner_reply", "owner_close"):
        ticket = await ticket_for(user_id, number, owner=True)
        if not ticket or ticket.status != "open":
            await call.answer(t["already_closed"] if ticket else t["denied"], show_alert=True)
            return
        await call.answer()
        kind = "reply" if action == "owner_reply" else "close"
        draft = _new_draft(user_id, kind, number, through_followup_id=ticket.latest_followup_id or 0)
        if kind == "reply":
            text = t["reply_write"].format(id=number, max=MAX_TEXT)
            context = ticket.latest_followup_body if ticket.latest_followup_id else ticket.body
            text += f"\n\n<b>{t['reply_context']}</b>\n{escape(context or '')}"
            await _answer(message, text, _kb([(t["cancel"], f"support:cancel:{draft.token}")]))
        else:
            await _answer(message, t["close_preview"].format(id=number), _confirm_kb(t, draft))
    else:
        await call.answer(t["denied"], show_alert=True)
