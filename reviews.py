"""Anonymous, consented reviews of paid Premium experience.

The SQLite table is private and keyed to immutable Telegram user IDs. The public view
contains only ratings, separately moderated text, and a live paid-receipt badge. No
name, username, amount, charge identifier, internal review ID, or timestamp is rendered
there. A positive or negative rating is counted identically. Text can be held back for
personal data, links or abuse, never rating sentiment. No public text before moderation.
"""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import re
import secrets
import time
import unicodedata

from aiogram import F, Router
from aiogram.enums import ChatType, ParseMode
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import admin_roles
import storage
import menu_ui

MAX_TEXT = 300
SESSION_TTL = 600
MAX_SESSIONS = 4096
PAGE_SIZE = 5
MOD_PAGE_SIZE = 4
MAX_PAGE = 999999
router = Router()

# A paid badge comes from successfully recorded Premium receipts, not from lifetime
# access, a promotional/manual grant, a quote, a referral, or an unmatched receipt.
# Retain the old receipt rows migrated by payment_store.init() (kind='legacy').
_PAID_WHERE = "p.refunded = 0 AND p.stars > 0 AND length(trim(p.charge_id)) > 0 AND p.kind IN ('prepaid','legacy')"
_PAID_QUERY = f"SELECT 1 FROM payments p WHERE p.user_id = ? AND {_PAID_WHERE} LIMIT 1"

COPY = {
    "ru": {
        "verified_only": "Только подтверждённые покупки", "verified_info": "Оценки покупателей с подтверждённой оплатой без возврата. Учитываются оценки от 1 до 5, даже без опубликованного текста.", "verified_empty": "Нет оценок с действующим подтверждением оплаты.",
        "edit_text": "Изменить текст", "change_rating": "Изменить оценку", "draft_text": "Текст черновика",
        "title": "Отзывы о Premium", "about": "Покупатели Premium оценивают свой опыт. Значок подтверждает оплату без возврата, а не текст отзыва. После возврата оценка остаётся в общей статистике без значка.",
        "summary": "Средняя оценка: {avg}/5 · Всего оценок: {count}", "empty": "Оценок и отзывов пока нет.", "distribution": "Распределение оценок", "paid": "✓ Покупка подтверждена", "anonymous": "Анонимная оценка", "mine": "Ваша оценка: {rating}/5", "write": "Оставить отзыв", "edit": "Изменить свой отзыв", "delete": "Удалить свой отзыв", "need_paid": "Оставить первый отзыв можно после подтверждённой оплаты Premium без возврата.",
        "rate": "Оцените свой опыт покупки и использования Premium от 1 до 5. Любая честная оценка приветствуется.", "prompt": "Напишите об опыте (до {max} символов) или пропустите. Не указывайте имена, контакты, номера, ссылки или чужие личные данные.", "skip": "Без текста", "cancel": "Отмена", "back": "Назад", "menu": "В меню", "prev": "◀️", "next": "▶️", "too_long": "Пришлите обычный текст до {max} символов или выберите «Без текста».", "pii": "Удалите из текста ссылки, контакты, номера и другие личные данные. Затем отправьте текст снова.", "stale": "Эта форма уже закрыта. Откройте отзывы заново.",
        "preview": "Предпросмотр отзыва", "no_text": "Без текста", "consent": "После подтверждения оценка попадёт в общую статистику и будет видна анонимно. Текст появится только после проверки владельцем на оскорбления и личные данные, независимо от оценки. Ваш Telegram ID, оценка и текст сохранятся в закрытой базе; публично ID и имя не показываются. При наличии подтверждённой покупки появится соответствующий значок. Вы можете удалить отзыв; это не удалит уже доставленные сообщения.", "confirm": "Согласен, опубликовать", "saved": "Оценка сохранена. Текст, если есть, ожидает проверки. Спасибо за честный отзыв!", "delete_prompt": "Удалить вашу оценку и текст из базы? Они исчезнут из последующих просмотров и статистики. Уже доставленные сообщения могут остаться.", "delete_confirm": "Да, удалить", "deleted": "Ваш отзыв удалён.",
        "owner_title": "Модерация отзывов", "policy": "Публикуйте допустимые тексты, скрывайте только оскорбления, личные данные или ссылки. Оценка считается независимо от модерации текста. Не скрывайте отзывы за негативное мнение.", "pending": "На проверке", "visible": "Одобренные тексты", "hidden": "Скрытые тексты", "approve": "Показать текст", "hide": "Скрыть текст", "owner_empty": "В этом разделе пока нет текстов.", "moderated": "Текст обновлён. Оценка не изменена.", "owner_back": "Админ-панель", "denied": "Недостаточно прав.", "text_pending": "Текст ожидает проверки", "text_hidden": "Текст не показывается", "text_visible": "Текст опубликован",
        "page_info": "Страница {page} из {pages} · {first}–{last} из {total}", "order": "Сначала последние изменения, независимо от оценки.", "public_no_text": "Нет опубликованного текста.", "my_review": "Мой отзыв", "mine_title": "Ваш отзыв о Premium", "text_none": "Оценка без текста", "paid_absent": "Значок покупки сейчас не отображается: нет подтверждённой оплаты без возврата.", "existing_rating": "Текущая оценка: {rating}/5", "existing_text": "Текущий текст (виден вам)", "keep_text": "Оставить прежний текст", "remove_text": "Убрать текст", "same_text_note": "Статус модерации неизменённого текста сохранится.", "saved_ok": "Отзыв сохранён.", "owner_count": "Всего оценок: {total}. Все оценки учитываются.", "owner_page": "Страница {page} из {pages} · Текстов: {total}", "all_reviews": "Все отзывы",
    },
    "en": {
        "verified_only": "Verified purchases only", "verified_info": "Ratings from buyers with a recorded payment that has not been refunded. All scores from 1 to 5 count, even without published text.", "verified_empty": "No ratings currently have a verified purchase.",
        "edit_text": "Edit text", "change_rating": "Change rating", "draft_text": "Draft text",
        "title": "Premium reviews", "about": "Premium buyers rate their experience. The badge confirms a non-refunded payment, not a reviewer's claims. Ratings remain in the overall total after a refund, without the badge.",
        "summary": "Average: {avg}/5 · Total ratings: {count}", "empty": "There are no ratings or reviews yet.", "distribution": "Rating distribution", "paid": "✓ Purchase verified", "anonymous": "Anonymous rating", "mine": "Your rating: {rating}/5", "write": "Leave a review", "edit": "Edit your review", "delete": "Delete your review", "need_paid": "A first review requires a recorded Premium payment that has not been refunded.",
        "rate": "Rate your experience buying and using Premium from 1 to 5. All honest ratings are welcome.", "prompt": "Describe your experience (up to {max} characters), or skip. Do not include names, contact details, numbers, links or other people's personal data.", "skip": "No text", "cancel": "Cancel", "back": "Back", "menu": "Menu", "prev": "◀️", "next": "▶️", "too_long": "Send plain text of up to {max} characters or select No text.", "pii": "Remove links, contact details, numbers and other personal data, then send the text again.", "stale": "This form is closed. Open Reviews again.",
        "preview": "Review preview", "no_text": "No text", "consent": "After confirming, your anonymous rating will count in the total and be displayed. Text is shown only after the owner checks it for abuse and personal information, regardless of rating. Your Telegram ID, rating and text are stored in the private database; your ID and name are never displayed publicly. A verified purchase badge appears if a recorded payment qualifies. You may delete the review; previously delivered messages may remain.", "confirm": "I agree, publish", "saved": "Rating saved. Any text is awaiting moderation. Thank you for your honest review!", "delete_prompt": "Delete your rating and text from the database? They will be removed from future views and totals. Previously delivered messages may remain.", "delete_confirm": "Yes, delete", "deleted": "Your review has been deleted.",
        "owner_title": "Review moderation", "policy": "Show permissible text; hide only abuse, personal information or links. Ratings always count regardless of text moderation. Never hide criticism merely because it is negative.", "pending": "Pending", "visible": "Approved text", "hidden": "Hidden text", "approve": "Show text", "hide": "Hide text", "owner_empty": "No review text in this section.", "moderated": "Text updated. Rating unchanged.", "owner_back": "Admin panel", "denied": "Not authorized.", "text_pending": "Text awaiting moderation", "text_hidden": "Text not displayed", "text_visible": "Text published",
        "page_info": "Page {page} of {pages} · {first}–{last} of {total}", "order": "Most recently updated first, regardless of rating.", "public_no_text": "No published text.", "my_review": "My review", "mine_title": "Your Premium review", "text_none": "Rating without text", "paid_absent": "The purchase badge is not currently shown: there is no recorded non-refunded payment.", "existing_rating": "Current rating: {rating}/5", "existing_text": "Current text (visible to you)", "keep_text": "Keep current text", "remove_text": "Remove text", "same_text_note": "Unchanged text keeps its moderation status.", "saved_ok": "Review saved.", "owner_count": "Total ratings: {total}. Every rating counts.", "owner_page": "Page {page} of {pages} · Texts: {total}", "all_reviews": "All reviews",
    },
    "uk": {
        "verified_only": "Лише підтверджені покупки", "verified_info": "Оцінки покупців із підтвердженою оплатою без повернення. Враховано всі оцінки від 1 до 5, навіть без опублікованого тексту.", "verified_empty": "Немає оцінок із чинним підтвердженням оплати.",
        "edit_text": "Змінити текст", "change_rating": "Змінити оцінку", "draft_text": "Текст чернетки",
        "title": "Відгуки про Premium", "about": "Покупці Premium оцінюють свій досвід. Позначка підтверджує оплату без повернення, а не текст відгуку. Після повернення коштів оцінка залишається в загальній статистиці без позначки.",
        "summary": "Середня оцінка: {avg}/5 · Усього оцінок: {count}", "empty": "Оцінок і відгуків ще немає.", "distribution": "Розподіл оцінок", "paid": "✓ Купівлю підтверджено", "anonymous": "Анонімна оцінка", "mine": "Ваша оцінка: {rating}/5", "write": "Залишити відгук", "edit": "Змінити свій відгук", "delete": "Видалити свій відгук", "need_paid": "Перший відгук можна залишити після підтвердженої оплати Premium без повернення.",
        "rate": "Оцініть свій досвід купівлі та використання Premium від 1 до 5. Будь-яка чесна оцінка вітається.", "prompt": "Опишіть досвід (до {max} символів) або пропустіть. Не зазначайте імена, контакти, номери, посилання чи чужі особисті дані.", "skip": "Без тексту", "cancel": "Скасувати", "back": "Назад", "menu": "У меню", "prev": "◀️", "next": "▶️", "too_long": "Надішліть звичайний текст до {max} символів або оберіть «Без тексту».", "pii": "Видаліть з тексту посилання, контакти, номери та інші особисті дані. Надішліть його знову.", "stale": "Цю форму вже закрито. Відкрийте відгуки знову.",
        "preview": "Попередній перегляд відгуку", "no_text": "Без тексту", "consent": "Після підтвердження анонімна оцінка буде видима та увійде до загальної статистики. Текст з’явиться лише після перевірки власником на образи й особисті дані, незалежно від оцінки. Ваш Telegram ID, оцінка і текст збережуться у закритій базі; публічно ID та ім’я не показуються. За наявності підтвердженої покупки з’явиться позначка. Відгук можна видалити, але вже надіслані повідомлення можуть залишитися.", "confirm": "Погоджуюсь, опублікувати", "saved": "Оцінку збережено. Текст, якщо є, чекає перевірки. Дякуємо за чесний відгук!", "delete_prompt": "Видалити вашу оцінку і текст із бази? Вони зникнуть із наступних переглядів і статистики. Уже надіслані повідомлення можуть залишитися.", "delete_confirm": "Так, видалити", "deleted": "Ваш відгук видалено.",
        "owner_title": "Модерація відгуків", "policy": "Публікуйте допустимі тексти, приховуйте лише образи, особисті дані або посилання. Оцінка враховується незалежно від модерації тексту. Не приховуйте негативні думки лише за критику.", "pending": "На перевірці", "visible": "Схвалені тексти", "hidden": "Приховані тексти", "approve": "Показати текст", "hide": "Приховати текст", "owner_empty": "У цьому розділі ще немає текстів.", "moderated": "Текст оновлено. Оцінку не змінено.", "owner_back": "Адмін-панель", "denied": "Недостатньо прав.", "text_pending": "Текст чекає перевірки", "text_hidden": "Текст не показується", "text_visible": "Текст опубліковано",
        "page_info": "Сторінка {page} з {pages} · {first}–{last} з {total}", "order": "Спочатку останні зміни, незалежно від оцінки.", "public_no_text": "Немає опублікованого тексту.", "my_review": "Мій відгук", "mine_title": "Ваш відгук про Premium", "text_none": "Оцінка без тексту", "paid_absent": "Позначку купівлі зараз не показано: немає підтвердженої оплати без повернення.", "existing_rating": "Поточна оцінка: {rating}/5", "existing_text": "Поточний текст (видимий вам)", "keep_text": "Залишити попередній текст", "remove_text": "Видалити текст", "same_text_note": "Статус модерації незміненого тексту збережеться.", "saved_ok": "Відгук збережено.", "owner_count": "Усього оцінок: {total}. Усі оцінки враховуються.", "owner_page": "Сторінка {page} з {pages} · Текстів: {total}", "all_reviews": "Усі відгуки",
    },
    "es": {
        "verified_only": "Solo compras verificadas", "verified_info": "Valoraciones de compradores con un pago registrado sin reembolso. Se cuentan todas las notas del 1 al 5, incluso sin texto publicado.", "verified_empty": "Ninguna valoración tiene actualmente una compra verificada.",
        "edit_text": "Editar texto", "change_rating": "Cambiar nota", "draft_text": "Texto del borrador",
        "title": "Opiniones de Premium", "about": "Quienes compran Premium valoran su experiencia. La insignia confirma un pago sin reembolso, no lo que afirma la opinión. Tras un reembolso, la nota sigue contando en el total, sin insignia.",
        "summary": "Media: {avg}/5 · Valoraciones: {count}", "empty": "Todavía no hay valoraciones ni opiniones.", "distribution": "Distribución de valoraciones", "paid": "✓ Compra verificada", "anonymous": "Valoración anónima", "mine": "Tu valoración: {rating}/5", "write": "Deja una opinión", "edit": "Edita tu opinión", "delete": "Elimina tu opinión", "need_paid": "Para dejar una primera opinión se requiere un pago registrado de Premium que no haya sido reembolsado.",
        "rate": "Valora tu experiencia comprando y usando Premium del 1 al 5. Todas las valoraciones sinceras son bienvenidas.", "prompt": "Describe tu experiencia (hasta {max} caracteres) o sáltala. No incluyas nombres, contactos, números, enlaces ni datos personales de otras personas.", "skip": "Sin texto", "cancel": "Cancelar", "back": "Atrás", "menu": "Menú", "prev": "◀️", "next": "▶️", "too_long": "Envía texto de hasta {max} caracteres o elige Sin texto.", "pii": "Quita los enlaces, contactos, números y otros datos personales, y vuelve a enviar el texto.", "stale": "Este formulario está cerrado. Abre Opiniones de nuevo.",
        "preview": "Vista previa de la opinión", "no_text": "Sin texto", "consent": "Al confirmar, tu valoración anónima se mostrará y contará en el total. El texto se mostrará cuando el propietario lo revise por abuso y datos personales, sin importar la valoración. Tu ID de Telegram, la valoración y el texto se guardan en la base de datos privada; tu ID y tu nombre no se muestran públicamente. Si hay un pago que cumple los requisitos, aparecerá una insignia de compra verificada. Puedes eliminar la opinión; los mensajes ya entregados podrían permanecer.", "confirm": "Acepto, publicar", "saved": "Valoración guardada. Si hay texto, está pendiente de revisión. ¡Gracias por tu opinión sincera!", "delete_prompt": "¿Eliminar tu valoración y texto de la base de datos? Desaparecerán de futuras consultas y totales. Los mensajes ya entregados podrían permanecer.", "delete_confirm": "Sí, eliminar", "deleted": "Tu opinión fue eliminada.",
        "owner_title": "Moderación de opiniones", "policy": "Muestra los textos admisibles; oculta solo abusos, datos personales o enlaces. La valoración siempre cuenta, independientemente de la moderación del texto. No ocultes críticas solo por ser negativas.", "pending": "Pendientes", "visible": "Textos aprobados", "hidden": "Textos ocultos", "approve": "Mostrar texto", "hide": "Ocultar texto", "owner_empty": "No hay textos en esta sección.", "moderated": "Texto actualizado. Valoración sin cambios.", "owner_back": "Panel de administración", "denied": "No autorizado.", "text_pending": "Texto pendiente de revisión", "text_hidden": "Texto no visible", "text_visible": "Texto publicado",
        "page_info": "Página {page} de {pages} · {first}–{last} de {total}", "order": "Primero las últimas actualizaciones, sin importar la valoración.", "public_no_text": "Sin texto publicado.", "my_review": "Mi opinión", "mine_title": "Tu opinión sobre Premium", "text_none": "Valoración sin texto", "paid_absent": "La insignia no se muestra en este momento: no hay ningún pago registrado sin reembolso.", "existing_rating": "Valoración actual: {rating}/5", "existing_text": "Texto actual (visible para ti)", "keep_text": "Conservar el texto", "remove_text": "Quitar el texto", "same_text_note": "El texto sin cambios conserva su estado de moderación.", "saved_ok": "Opinión guardada.", "owner_count": "Valoraciones: {total}. Todas cuentan.", "owner_page": "Página {page} de {pages} · Textos: {total}", "all_reviews": "Todas las opiniones",
    },
}


COPY["ru"].update({
    "score_text_recheck": "Текущий текст не проходит проверку. После выбора оценки нужно изменить его или оставить оценку без текста.",
    "text_blocked": "Текст не показывается из-за проверки содержимого",
    "status_none": "Ваша оценка уже входит в статистику. Можно добавить пояснение в любой момент.",
    "status_pending": "Оценка уже видна анонимно и учитывается. Текст пока виден только вам и владельцу; публикация возможна только после проверки на личные данные и оскорбления.",
    "status_visible": "Оценка и текст видны анонимно. Изменение только звёзд не меняет статус текста.",
    "status_hidden": "Текст пока не видят другие пользователи. Оценка продолжает учитываться. Можно исправить текст и отправить его на повторную проверку; изменять отрицательную оценку не нужно.",
    "status_blocked": "Текст не проходит актуальную проверку содержимого и пока не показывается. Оценка учитывается. Уберите контакты и недопустимые символы, затем отправьте текст на проверку.",
    "score_only": "Текущая оценка: {rating}/5. Выберите новые звёзды. Текст и его статус останутся прежними, пока вы не измените сам текст.",
    "tab_pending": "На проверке",
    "tab_visible": "Одобрены",
    "tab_hidden": "Скрытые",
    "owner_rating_only": "Оценок без текста: {count}",
    "owner_waiting_since": "Самое давнее изменение среди ожидающих: {date} UTC",
    "owner_queue_empty": "Очередь проверки пуста. Оценки без текста не требуют модерации.",
    "owner_pending_order": "Сначала отзывы с самым давним сохранённым изменением.",
    "owner_history_order": "Сначала последние изменения.",
    "owner_updated": "Обновлено: {date} UTC",
    "requeue": "На перепроверку",
    "requeued": "Текст возвращён на проверку. Он ещё не опубликован; оценка не изменена.",
    "owner_contact_blocked": "Текущая проверка содержимого не разрешает показ текста.",
})
COPY["en"].update({
    "score_text_recheck": "The current text no longer passes validation. After choosing a rating, edit the text or submit the rating without text.",
    "text_blocked": "Text not displayed because of content validation",
    "status_none": "Your rating already counts. You can add an explanation at any time.",
    "status_pending": "Your anonymous rating already counts. Only you and the owner can currently view the text; it can be published only after a check for personal data and abuse.",
    "status_visible": "Your rating and text are displayed anonymously. Changing only the stars does not change the text status.",
    "status_hidden": "The text is not currently shown to other users. Your rating still counts. You can edit the text and send it for another review; there is no need to change a negative rating.",
    "status_blocked": "The text no longer passes current content validation and is not displayed. Your rating still counts. Remove contact details and invalid characters, then submit it for moderation.",
    "score_only": "Current rating: {rating}/5. Choose the new stars. Your text and its status remain unchanged unless you edit the text itself.",
    "tab_pending": "Pending",
    "tab_visible": "Approved",
    "tab_hidden": "Hidden",
    "owner_rating_only": "Ratings without text: {count}",
    "owner_waiting_since": "Oldest saved change in the pending queue: {date} UTC",
    "owner_queue_empty": "The moderation queue is empty. Ratings without text do not need moderation.",
    "owner_pending_order": "Oldest saved review changes first.",
    "owner_history_order": "Most recently updated first.",
    "owner_updated": "Updated: {date} UTC",
    "requeue": "Review again",
    "requeued": "Text returned to moderation. It has not been published; the rating is unchanged.",
    "owner_contact_blocked": "Current content validation prevents this text from being displayed.",
})
COPY["uk"].update({
    "score_text_recheck": "Поточний текст не проходить перевірку. Після вибору оцінки змініть текст або залиште оцінку без тексту.",
    "text_blocked": "Текст не показується через перевірку вмісту",
    "status_none": "Ваша оцінка вже врахована. Можете додати пояснення будь-коли.",
    "status_pending": "Анонімна оцінка вже врахована. Текст поки бачите лише ви та власник; його можна опублікувати лише після перевірки на особисті дані та образи.",
    "status_visible": "Оцінка і текст видимі анонімно. Зміна лише зірок не змінює статус тексту.",
    "status_hidden": "Текст поки не бачать інші користувачі. Оцінка й далі враховується. Можете виправити текст і надіслати його на повторну перевірку; змінювати негативну оцінку не потрібно.",
    "status_blocked": "Текст не проходить актуальну перевірку вмісту й поки не показується. Оцінка враховується. Видаліть контакти та недопустимі символи і надішліть текст на перевірку.",
    "score_only": "Поточна оцінка: {rating}/5. Оберіть нові зірки. Текст і його статус не зміняться, якщо не редагувати сам текст.",
    "tab_pending": "На перевірці",
    "tab_visible": "Схвалені",
    "tab_hidden": "Приховані",
    "owner_rating_only": "Оцінок без тексту: {count}",
    "owner_waiting_since": "Найдавніша збережена зміна серед текстів на перевірці: {date} UTC",
    "owner_queue_empty": "Черга перевірки порожня. Оцінки без тексту не потребують модерації.",
    "owner_pending_order": "Спочатку відгуки з найдавнішими змінами.",
    "owner_history_order": "Спочатку останні зміни.",
    "owner_updated": "Оновлено: {date} UTC",
    "requeue": "Перевірити знову",
    "requeued": "Текст повернуто на перевірку. Його ще не опубліковано; оцінку не змінено.",
    "owner_contact_blocked": "Поточна перевірка вмісту не дозволяє показати текст.",
})
COPY["es"].update({
    "score_text_recheck": "El texto actual no cumple la validación. Después de elegir la valoración, edítalo o envía la valoración sin texto.",
    "text_blocked": "Texto no visible por la validación del contenido",
    "status_none": "Tu valoración ya cuenta. Puedes añadir una explicación en cualquier momento.",
    "status_pending": "Tu valoración anónima ya cuenta. Por ahora solo tú y el propietario podéis ver el texto; puede publicarse solo tras revisar datos personales y abusos.",
    "status_visible": "Tu valoración y tu texto se muestran de forma anónima. Cambiar solo las estrellas no cambia el estado del texto.",
    "status_hidden": "Otros usuarios no ven el texto en este momento. Tu valoración sigue contando. Puedes editar el texto y enviarlo a otra revisión; no hace falta cambiar una valoración negativa.",
    "status_blocked": "El texto ya no cumple la validación actual y no se muestra. Tu valoración sigue contando. Elimina datos de contacto y caracteres no válidos y envíalo a moderación.",
    "score_only": "Valoración actual: {rating}/5. Elige las nuevas estrellas. Tu texto y su estado no cambian a menos que edites el texto.",
    "tab_pending": "Pendientes",
    "tab_visible": "Aprobados",
    "tab_hidden": "Ocultos",
    "owner_rating_only": "Valoraciones sin texto: {count}",
    "owner_waiting_since": "Cambio guardado más antiguo en la cola pendiente: {date} UTC",
    "owner_queue_empty": "No hay textos pendientes. Las valoraciones sin texto no requieren moderación.",
    "owner_pending_order": "Primero las valoraciones actualizadas hace más tiempo.",
    "owner_history_order": "Primero las últimas actualizaciones.",
    "owner_updated": "Actualización: {date} UTC",
    "requeue": "Revisar de nuevo",
    "requeued": "Texto devuelto a moderación. No se ha publicado; la valoración no ha cambiado.",
    "owner_contact_blocked": "La validación actual del contenido impide mostrar el texto.",
})


def _t(lang):
    return COPY.get(lang, COPY["en"])


def _valid_id(value):
    return type(value) is int and 0 < value < 2**52


def _actor(message, user) -> int | None:
    chat = getattr(message, "chat", None)
    uid = getattr(user, "id", None)
    if (_valid_id(uid) and not getattr(user, "is_bot", False)
            and getattr(chat, "type", None) == ChatType.PRIVATE and getattr(chat,"id",None) == uid
            and callable(getattr(message, "answer", None))):
        return uid
    return None


# Obvious handles, links and contact/identification numbers are rejected before
# preview. Normalization defeats invisible joiners/full-width tricks in this check.
# Remaining natural-language identifiers and abuse require human text moderation.
_CONTACT = re.compile(r"@|(?:https?://|tg://|www\.)|(?:\b[^\W_][\w-]*\.)+[^\W\d_]{2,}\b|(?:\d[\s()+.\-]*){7,}", re.I)


def contains_contact(text):
    key = unicodedata.normalize("NFKC", text)
    key = "".join(c for c in key if unicodedata.category(c) != "Cf")
    return bool(_CONTACT.search(key))


def normalize_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise ValueError("too_long")
    if any(not c.isprintable() and not c.isspace() and c != '\u200d' for c in text):
        raise ValueError("pii")
    normalized = " ".join(unicodedata.normalize("NFC",text).split())
    if len(normalized) > MAX_TEXT or not normalized:
        raise ValueError("too_long")
    if contains_contact(normalized):
        raise ValueError("pii")
    return normalized


def _can_keep_text(body):
    if not isinstance(body,str) or not body or contains_contact(body):
        return False
    try:
        normalize_text(body)
        return True
    except ValueError:
        return False


def text_is_public(body, state):
    """Match the public rendering guard, including previously visible legacy text."""
    return state == "visible" and _can_keep_text(body)


def _display_state(body, state):
    return "blocked" if state != "none" and not _can_keep_text(body) else state


async def init():
    async with storage._db() as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS premium_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            body TEXT NOT NULL CHECK (length(body) <= 300),
            text_state TEXT NOT NULL CHECK (text_state IN ('none','pending','visible','hidden')),
            revision TEXT NOT NULL, updated_at REAL NOT NULL)""")
        await db.execute("CREATE INDEX IF NOT EXISTS premium_reviews_order ON premium_reviews(updated_at DESC,id DESC)")
        await db.execute("CREATE INDEX IF NOT EXISTS premium_reviews_state ON premium_reviews(text_state,updated_at,id)")


async def _one(db, statement, params=()):
    async with db.execute(statement, params) as cur:
        return await cur.fetchone()


async def has_paid(user_id):
    if not _valid_id(user_id):
        return False
    async with storage._db() as db:
        return bool(await _one(db, _PAID_QUERY, (user_id,)))


async def own_review(user_id):
    if not _valid_id(user_id):
        return None
    async with storage._db() as db:
        return await _one(db, "SELECT rating,body,text_state,revision FROM premium_reviews WHERE user_id = ?", (user_id,))


async def _save_confirmed(user_id, rating, body, submitted, *, expected_revision=None):
    """Store only after owner-bound confirmation; one row per paid reviewer.

    Previous reviewers may edit their own experience even if later refunded, but a
    new review requires a qualifying receipt at write time. Refund removes the badge.
    """
    if not _valid_id(user_id) or type(rating) is not int or not 1 <= rating <= 5:
        raise ValueError("invalid rating")
    if body:
        body = normalize_text(body)
    else:
        body = ""
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        exists = await _one(db, "SELECT revision,rating,body FROM premium_reviews WHERE user_id = ?", (user_id,))
        if expected_revision is not None and (exists[0] if exists else "") != expected_revision:
            return False  # A newer edit, moderation or deletion invalidated this preview.
        if not exists and not await _one(db, _PAID_QUERY, (user_id,)):
            return False
        if exists and exists[1] == rating and exists[2] == body:
            # A confirmed no-op must not bump ordering, rotate the revision, or
            # disturb the pending queue. This matches the web idempotency path.
            return True
        # New text must be moderated again; identical text retains its prior status.
        # Changing a rating cannot publish hidden/pending text or demote visible text.
        cur = await db.execute("""INSERT INTO premium_reviews(user_id,rating,body,text_state,revision,updated_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET rating=excluded.rating,
            body=excluded.body,text_state=CASE WHEN excluded.body = '' THEN 'none'
                WHEN premium_reviews.body = excluded.body THEN premium_reviews.text_state
                ELSE excluded.text_state END,revision=excluded.revision,updated_at=excluded.updated_at
            WHERE excluded.updated_at >= premium_reviews.updated_at""",
            (user_id,rating,body,"pending" if body else "none",secrets.token_urlsafe(12),submitted))
        return cur.rowcount == 1


async def _delete_own(user_id, revision):
    if not _valid_id(user_id):
        return False
    async with storage._db() as db:
        cur = await db.execute("DELETE FROM premium_reviews WHERE user_id = ? AND revision = ?",(user_id,revision))
        return cur.rowcount == 1


@dataclass(frozen=True)
class PublicReview:
    rating: int
    text: str
    paid: bool


def _last_page(total, per_page):
    return min(MAX_PAGE, max(0,(total-1)//per_page))


async def _public_data(page, *, clamp=False, verified_only=False):
    if type(page) is not int or not 0 <= page <= MAX_PAGE:
        raise ValueError("invalid page")
    paid = f"EXISTS (SELECT 1 FROM payments p WHERE p.user_id = r.user_id AND {_PAID_WHERE})"
    source = "FROM premium_reviews r" + (f" WHERE {paid}" if verified_only else "")
    async with storage._db() as db:
        await db.execute("BEGIN")
        async with db.execute(f"SELECT r.rating, COUNT(*) {source} GROUP BY r.rating") as cur:
            counts = dict(await cur.fetchall())
        total = sum(counts.values())
        if clamp:
            page = min(page,_last_page(total,PAGE_SIZE))
        if page*PAGE_SIZE >= total:
            return counts,total,[],page
        async with db.execute(f"""SELECT r.rating,CASE WHEN r.text_state='visible' THEN r.body ELSE '' END,
            {'1' if verified_only else paid} {source} ORDER BY r.updated_at DESC,r.id DESC LIMIT ? OFFSET ?""",
            (PAGE_SIZE, page*PAGE_SIZE)) as cur:
            rows = [PublicReview(rating, text if text_is_public(text, "visible") else "", bool(paid))
                    for rating,text,paid in await cur.fetchall()]
    return counts,total,rows,page


async def public_page(page=0):
    """Never return identity, payment amount/id, moderation data, or timestamps."""
    counts,total,rows,_=await _public_data(page)
    return counts,total,rows


async def _moderate(owner, review_id, revision, action):
    # Deliberately never delete, rewrite or hide ratings in moderation.
    if not admin_roles.is_owner(owner) or action not in ("show","hide","queue"):
        return False
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db,"SELECT body,text_state FROM premium_reviews WHERE id=? AND revision=?",(review_id,revision))
        if not row or not admin_roles.is_owner(owner):
            return False
        body,state = row
        if action=="show" and (state != "pending" or not _can_keep_text(body)):
            return False
        if action=="hide" and state not in ("pending","visible"):
            return False
        if action=="queue" and (state != "hidden" or not _can_keep_text(body)):
            return False
        state_after={"show":"visible","hide":"hidden","queue":"pending"}[action]
        cur = await db.execute("UPDATE premium_reviews SET text_state=?,revision=? WHERE id=? AND revision=?",
            (state_after,secrets.token_urlsafe(12),review_id,revision))
        return cur.rowcount == 1


@dataclass
class Draft:
    stage: str
    token: str
    expires: float
    rating: int = 0
    body: str = ""
    revision: str = ""
    message_id: int = 0


class Sessions:
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        self.items=OrderedDict()

    def cancel(self, user_id):
        self.items.pop(user_id,None)

    def start(self,user_id,stage,*,rating=0,body="",revision=""):
        self.cancel(user_id)
        now=self.clock()
        for uid,draft in tuple(self.items.items()):
            if draft.expires<=now:
                self.cancel(uid)
        draft=Draft(stage,secrets.token_urlsafe(12),now+SESSION_TTL,rating,body,revision)
        self.items[user_id]=draft
        while len(self.items)>MAX_SESSIONS:
            self.items.popitem(last=False)
        return draft

    def get(self,user_id,stage):
        draft=self.items.get(user_id)
        if draft and draft.expires<=self.clock():
            self.cancel(user_id)
            return None
        return draft if draft and draft.stage==stage and draft.message_id else None

    def bind(self,user_id,draft,message_id):
        if (self.items.get(user_id) is draft and not draft.message_id and draft.expires>self.clock()
                and type(message_id) is int and message_id>0):
            draft.message_id=message_id
            return True
        return False

    def consume(self,user_id,stage,token,message_id):
        draft=self.get(user_id,stage)
        if not draft or draft.token!=token or draft.message_id!=message_id:
            return None
        self.cancel(user_id)
        return draft


sessions=Sessions()


def cancel_input(user_id):
    """Close unsubmitted text and consent state when another feature takes over."""
    sessions.cancel(user_id)


def _kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text,callback_data=data)
        for text,data in row] for row in rows])


def _back(t):
    return [(t["back"],"reviews:home")]


def _stars(rating):
    return "★"*rating+"☆"*(5-rating)


async def _send_draft(message, uid, draft, text, markup):
    try:
        sent=await message.answer(text,reply_markup=markup,parse_mode=ParseMode.HTML)
    except BaseException:
        if sessions.items.get(uid) is draft:
            sessions.cancel(uid)
        raise
    sessions.bind(uid,draft,getattr(sent,"message_id",None))


def _distribution(counts,total):
    """All ratings, including without published text. Bars supplement exact counts."""
    lines=[]
    for score in range(5,0,-1):
        count=counts.get(score,0)
        blocks=round(10*count/total) if total else 0
        share=100*count/total if total else 0
        bar="■"*blocks+"□"*(10-blocks)
        lines.append(f"{score}★  {bar}  {count} ({share:.1f}%)")
    return lines


async def _show_public(message, uid, lang, page=0, *, verified_only=False):
    t=_t(lang)
    counts,total,items,page=await _public_data(page,clamp=True,verified_only=verified_only)
    prefix="reviews:verified" if verified_only else "reviews:page"
    lines=[f"<b>{t['title']}</b>",t["verified_info" if verified_only else "about"],""]
    if total:
        avg=sum(score*n for score,n in counts.items())/total
        lines.extend([f"<b>{t['summary'].format(avg=f'{avg:.2f}',count=total)}</b>",
                      t["distribution"],*_distribution(counts,total),"",
                      t["page_info"].format(page=page+1,pages=_last_page(total,PAGE_SIZE)+1,
                          first=page*PAGE_SIZE+1,last=page*PAGE_SIZE+len(items),total=total),
                      t["order"],""])
        for item in items:
            label=t["paid"] if item.paid else t["anonymous"]
            lines.append(f"<b>{_stars(item.rating)}</b> · {label}")
            lines.append(escape(item.text) if item.text else f"<i>{t['public_no_text']}</i>")
            lines.append("")
    else:
        lines.append(t["verified_empty" if verified_only else "empty"])
    rows=[]
    nav=[]
    if page>0:
        nav.append((t["prev"],f"{prefix}:{page-1}"))
    if page<_last_page(total,PAGE_SIZE):
        nav.append((t["next"],f"{prefix}:{page+1}"))
    if nav:
        rows.append(nav)
    if verified_only:
        rows.append([(t["all_reviews"],"reviews:home")])
    elif total:
        rows.append([(t["verified_only"],"reviews:verified:0")])
    own=await own_review(uid)
    if own:
        lines.extend([t["mine"].format(rating=own[0]),t[f"text_{_display_state(own[1],own[2])}"]])
        rows.append([(t["my_review"],"reviews:mine")])
    elif await has_paid(uid):
        rows.append([(t["write"],"reviews:write")])
    else:
        lines.append(t["need_paid"])
    rows.append([(t["menu"],"menu_new")])
    await menu_ui.answer(message, "\n".join(lines).strip(),reply_markup=_kb(*rows),parse_mode=ParseMode.HTML)


async def _show_own(message,uid,lang,*,saved=False):
    t=_t(lang)
    own=await own_review(uid)
    if not own:
        await _show_public(message,uid,lang)
        return
    rating,body,state,_=own
    state=_display_state(body,state)
    lines=[f"<b>{t['mine_title']}</b>"]
    if saved:
        lines.append(t["saved_ok"])
    lines.extend(["",f"<b>{_stars(rating)} ({rating}/5)</b>",
                  t["paid"] if await has_paid(uid) else t["paid_absent"],"",f"<b>{t[f'text_{state}']}</b>",
                  t[f"status_{state}"]])
    if body:
        lines.extend(["",f"<b>{t['existing_text']}</b>",escape(body)])
    await menu_ui.answer(message,"\n".join(lines),reply_markup=_kb(
        [(t["change_rating"],"reviews:edit_score"),(t["edit_text"],"reviews:edit_body")],
        [(t["delete"],"reviews:delete")],
        [(t["all_reviews"],"reviews:home"),(t["menu"],"menu_new")]),parse_mode=ParseMode.HTML,
        disposable=not saved)


async def _ask_rating(message,uid,lang):
    t=_t(lang)
    own=await own_review(uid)
    if not own and not await has_paid(uid):
        await message.answer(t["need_paid"],reply_markup=_kb(_back(t)))
        return
    draft=sessions.start(uid,"rate",body=own[1] if own else "",revision=own[3] if own else "")
    row=[(str(n)+"★"+(" ✓" if own and own[0]==n else ""),f"reviews:rate:{draft.token}:{n}") for n in range(1,6)]
    text=t["rate"] if not own else t["existing_rating"].format(rating=own[0])+"\n\n"+t["rate"]
    await _send_draft(message,uid,draft,text,_kb(row,[(t["cancel"],"reviews:mine" if own else "reviews:home")]))


async def _ask_score(message,uid,lang,rating,body,revision,*,from_preview=False):
    """Edit just the score; preserve even hidden/pending text until explicit confirmation."""
    t=_t(lang)
    draft=sessions.start(uid,"rescore",rating=rating,body=body,revision=revision)
    row=[(str(n)+"★"+(" ✓" if n==rating else ""),f"reviews:score:{draft.token}:{n}") for n in range(1,6)]
    back=(t["back"],f"reviews:score:{draft.token}:{rating}") if from_preview else (t["cancel"],"reviews:mine")
    prompt=t["rate"] if from_preview else t["score_only"].format(rating=rating)
    if body and not _can_keep_text(body):
        prompt=t["rate"]+"\n\n"+t["score_text_recheck"]
    await _send_draft(message,uid,draft,prompt,_kb(row,[back]))


def _text_markup(t,draft):
    rows=[]
    if _can_keep_text(draft.body):
        rows.append([(t["keep_text"],f"reviews:keep:{draft.token}")])
    rows.extend([[(t["remove_text"] if draft.body else t["skip"],f"reviews:skip:{draft.token}")],
                 [(t["cancel"],"reviews:mine" if draft.revision else "reviews:home")]])
    return _kb(*rows)


async def _ask_text(message,uid,lang,rating,*,body="",revision="",from_preview=False):
    t=_t(lang)
    draft=sessions.start(uid,"text",rating=rating,body=body,revision=revision)
    text=t["prompt"].format(max=MAX_TEXT)
    if body:
        label=t["draft_text" if from_preview else "existing_text"]
        text += f"\n\n<b>{label}</b>\n{escape(body)}"
        if not from_preview:
            text += "\n" + (t["same_text_note"] if _can_keep_text(body) else t["status_blocked"])
    await _send_draft(message,uid,draft,text,_text_markup(t,draft))


async def _preview(message,uid,lang,rating,body,*,revision=""):
    t=_t(lang)
    draft=sessions.start(uid,"confirm",rating=rating,body=body,revision=revision)
    text=f"<b>{t['preview']}</b>\n\n{_stars(rating)} ({rating}/5)\n{escape(body) if body else t['no_text']}\n\n{t['consent']}"
    await _send_draft(message,uid,draft,text,_kb([(t["confirm"],f"reviews:publish:{draft.token}")],
        [(t["edit_text"],f"reviews:revise:{draft.token}"),(t["change_rating"],f"reviews:rescore:{draft.token}")],
        [(t["cancel"],"reviews:mine" if revision else "reviews:home")]))


async def handle_input(message: Message, lang: str) -> bool:
    uid=_actor(message,getattr(message,"from_user",None))
    if uid is None:
        return False
    draft=sessions.get(uid,"text")
    if not draft:
        return False
    msg_id=getattr(message,"message_id",None)
    if type(msg_id) is not int or msg_id<=draft.message_id:
        return False
    reply=getattr(message,"reply_to_message",None)
    if reply and getattr(reply,"message_id",None)!=draft.message_id:
        return False
    t=_t(lang)
    try:
        if getattr(message,"forward_origin",None):
            raise ValueError("pii")
        body=normalize_text(message.text)
    except ValueError as error:
        key=str(error)
        # Replace the prompt and bind its new token to the new message, so both
        # retrying the text and skipping work without reviving an obsolete button.
        if sessions.items.get(uid) is draft:
            retry=sessions.start(uid,"text",rating=draft.rating,body=draft.body,revision=draft.revision)
            await _send_draft(message,uid,retry,t[key].format(max=MAX_TEXT),_text_markup(t,retry))
        return True
    if sessions.consume(uid,"text",draft.token,draft.message_id) is None:
        return True
    await _preview(message,uid,lang,draft.rating,body,revision=draft.revision)
    return True


_MOD_STATES=("pending","visible","hidden")
_MOD_CODES={"p":"pending","v":"visible","h":"hidden"}


def _owner_tabs(t,counts,*,current=None):
    rows=[(f"{'✓ ' if status==current else ''}{t[f'tab_{status}']} ({counts.get(status,0)})",
           f"reviews:modlist:{status}:0") for status in _MOD_STATES]
    return [[rows[0]],rows[1:]]


def _utc_date(value):
    try:
        return datetime.fromtimestamp(value,timezone.utc).strftime("%Y-%m-%d %H:%M")
    except (ValueError,TypeError,OverflowError,OSError):
        return None


async def _owner_home(message,lang):
    t=_t(lang)
    async with storage._db() as db:
        async with db.execute("SELECT text_state,COUNT(*),MIN(updated_at) FROM premium_reviews GROUP BY text_state") as cur:
            groups=await cur.fetchall()
    counts={state:count for state,count,_ in groups}
    oldest=next((since for state,_,since in groups if state=="pending"),None)
    rows=_owner_tabs(t,counts)
    rows.append([(t["owner_back"],"admin")])
    lines=[f"<b>{t['owner_title']}</b>","",t["owner_count"].format(total=sum(counts.values())),
           t["owner_rating_only"].format(count=counts.get("none",0))]
    if oldest is None:
        lines.extend(["",t["owner_queue_empty"]])
    elif (date := _utc_date(oldest)):
        lines.extend(["",t["owner_waiting_since"].format(date=date)])
    lines.extend(["",t["policy"]])
    await menu_ui.answer(message, "\n".join(lines),reply_markup=_kb(*rows),parse_mode=ParseMode.HTML)


async def _owner_list(message,lang,status,page):
    t=_t(lang)
    if status not in _MOD_STATES or type(page) is not int or not 0<=page<=MAX_PAGE:
        raise ValueError("invalid moderation page")
    async with storage._db() as db:
        await db.execute("BEGIN")
        async with db.execute("SELECT text_state,COUNT(*) FROM premium_reviews GROUP BY text_state") as cur:
            counts=dict(await cur.fetchall())
        total=counts.get(status,0)
        page=min(page,_last_page(total,MOD_PAGE_SIZE))
        order="ASC" if status=="pending" else "DESC"
        async with db.execute(f"SELECT id,rating,body,revision,updated_at FROM premium_reviews WHERE text_state=? ORDER BY updated_at {order},id {order} LIMIT ? OFFSET ?",
                              (status,MOD_PAGE_SIZE,page*MOD_PAGE_SIZE)) as cur:
            items=await cur.fetchall()
    lines=[f"<b>{t['owner_title']} · {t[status]}</b>",t["owner_count"].format(total=sum(counts.values())),
           t["owner_page"].format(page=page+1,pages=_last_page(total,MOD_PAGE_SIZE)+1,total=total),
           t["owner_pending_order" if status=="pending" else "owner_history_order"],"",t["policy"],""]
    rows=[]
    for review_id,rating,body,revision,updated in items:
        lines.append(f"<b>#{review_id} · {_stars(rating)}</b>")
        if (date := _utc_date(updated)):
            lines.append(t["owner_updated"].format(date=date))
        lines.append(escape(body))
        flagged=not _can_keep_text(body)
        if flagged:
            lines.append(f"<i>{t['owner_contact_blocked']}</i>")
        lines.append("")
        actions=[]
        context=f":{status[0]}:{page}"
        if status=="pending" and not flagged:
            actions.append((f"{t['approve']} #{review_id}",f"reviews:mod:show:{review_id}:{revision}{context}"))
        if status in ("pending","visible"):
            actions.append((f"{t['hide']} #{review_id}",f"reviews:mod:hide:{review_id}:{revision}{context}"))
        if status=="hidden" and not flagged:
            actions.append((f"{t['requeue']} #{review_id}",f"reviews:mod:queue:{review_id}:{revision}{context}"))
        if actions:
            rows.append(actions)
    if not items:
        lines.append(t["owner_queue_empty" if status=="pending" else "owner_empty"])
    nav=[]
    if page:
        nav.append((t["prev"],f"reviews:modlist:{status}:{page-1}"))
    if page<_last_page(total,MOD_PAGE_SIZE):
        nav.append((t["next"],f"reviews:modlist:{status}:{page+1}"))
    if nav:
        rows.append(nav)
    rows.extend(_owner_tabs(t,counts,current=status))
    rows.append([(t["back"],"reviews:owner"),(t["owner_back"],"admin")])
    await menu_ui.answer(message, "\n".join(lines).strip(),reply_markup=_kb(*rows),parse_mode=ParseMode.HTML)


_TOKEN=r"[A-Za-z0-9_-]{16}"


@router.callback_query(F.data.startswith("reviews:"))
async def on_callback(call: CallbackQuery, lang: str):
    t=_t(lang)
    uid=_actor(call.message,call.from_user)
    if uid is None:
        await call.answer(t["denied"],show_alert=True)
        return
    data=call.data or ""
    mid=call.message.message_id
    if data=="reviews:owner" or data.startswith(("reviews:modlist:","reviews:mod:")):
        if not admin_roles.is_owner(uid):
            await call.answer(t["denied"],show_alert=True)
            return
        sessions.cancel(uid)
        if data=="reviews:owner":
            await call.answer()
            await _owner_home(call.message,lang)
            return
        result=re.fullmatch(r"reviews:modlist:(pending|visible|hidden):([0-9]{1,6})",data)
        if result:
            await call.answer()
            await _owner_list(call.message,lang,result[1],int(result[2]))
            return
        result=re.fullmatch(rf"reviews:mod:(show|hide|queue):([1-9][0-9]{{0,18}}):({_TOKEN})(?::([pvh]):([0-9]{{1,6}}))?",data)
        if result and int(result[2])<2**63:
            changed=await _moderate(uid,int(result[2]),result[3],result[1])
            notice=t["requeued"] if result[1]=="queue" else t["moderated"]
            await call.answer(notice if changed else t["stale"],show_alert=not changed)
            if result[4]:
                await _owner_list(call.message,lang,_MOD_CODES[result[4]],int(result[5]))
            elif changed:
                await _owner_home(call.message,lang)  # old already-delivered callback
            return
    if data=="reviews:home" or re.fullmatch(r"reviews:(?:page|verified):[0-9]{1,6}",data):
        sessions.cancel(uid)
        await call.answer()
        await _show_public(call.message,uid,lang,0 if data=="reviews:home" else int(data.rsplit(":",1)[1]),
                           verified_only=data.startswith("reviews:verified:"))
        return
    if data=="reviews:mine":
        sessions.cancel(uid)
        await call.answer()
        await _show_own(call.message,uid,lang)
        return
    if data=="reviews:write":
        sessions.cancel(uid)
        await call.answer()
        await _ask_rating(call.message,uid,lang)
        return
    if data in ("reviews:edit_score", "reviews:edit_body"):
        sessions.cancel(uid)
        own=await own_review(uid)
        if not own:
            await call.answer(t["stale"],show_alert=True)
            await _show_public(call.message,uid,lang)
            return
        await call.answer()
        rating,body,_,revision=own
        if data=="reviews:edit_score":
            await _ask_score(call.message,uid,lang,rating,body,revision)
        else:
            await _ask_text(call.message,uid,lang,rating,body=body,revision=revision)
        return
    if data=="reviews:delete":
        sessions.cancel(uid)
        own=await own_review(uid)
        if own:
            await call.answer()
            draft=sessions.start(uid,"delete",revision=own[3])
            await _send_draft(call.message,uid,draft,t["delete_prompt"],_kb(
                [(t["delete_confirm"],f"reviews:erase:{draft.token}")],[(t["cancel"],"reviews:mine")]))
            return
    m=re.fullmatch(rf"reviews:rate:({_TOKEN}):([1-5])",data)
    if m:
        draft=sessions.consume(uid,"rate",m[1],mid)
        if draft:
            await call.answer()
            await _ask_text(call.message,uid,lang,int(m[2]),body=draft.body,revision=draft.revision)
            return
    m=re.fullmatch(rf"reviews:(skip|keep):({_TOKEN})",data)
    if m:
        draft=sessions.get(uid,"text")
        if draft and (m[1]=="skip" or _can_keep_text(draft.body)):
            draft=sessions.consume(uid,"text",m[2],mid)
            if draft:
                await call.answer()
                await _preview(call.message,uid,lang,draft.rating,draft.body if m[1]=="keep" else "",
                               revision=draft.revision)
                return
    m=re.fullmatch(rf"reviews:revise:({_TOKEN})",data)
    if m:
        draft=sessions.consume(uid,"confirm",m[1],mid)
        if draft:
            await call.answer()
            await _ask_text(call.message,uid,lang,draft.rating,body=draft.body,revision=draft.revision,
                            from_preview=True)
            return
    m=re.fullmatch(rf"reviews:rescore:({_TOKEN})",data)
    if m:
        draft=sessions.consume(uid,"confirm",m[1],mid)
        if draft:
            await call.answer()
            await _ask_score(call.message,uid,lang,draft.rating,draft.body,draft.revision,from_preview=True)
            return
    m=re.fullmatch(rf"reviews:score:({_TOKEN}):([1-5])",data)
    if m:
        draft=sessions.consume(uid,"rescore",m[1],mid)
        if draft:
            await call.answer()
            if draft.body and not _can_keep_text(draft.body):
                await _ask_text(call.message,uid,lang,int(m[2]),body=draft.body,revision=draft.revision)
            else:
                await _preview(call.message,uid,lang,int(m[2]),draft.body,revision=draft.revision)
            return
    m=re.fullmatch(rf"reviews:publish:({_TOKEN})",data)
    if m:
        draft=sessions.consume(uid,"confirm",m[1],mid)
        if draft:
            submitted=time.time()
            saved=await _save_confirmed(uid,draft.rating,draft.body,submitted,expected_revision=draft.revision)
            if saved:
                await call.answer()
                await _show_own(call.message,uid,lang,saved=True)
            else:
                reason=t["need_paid"] if not draft.revision and not await has_paid(uid) else t["stale"]
                await call.answer(reason,show_alert=True)
                await _show_own(call.message,uid,lang)
            return
    m=re.fullmatch(rf"reviews:erase:({_TOKEN})",data)
    if m:
        draft=sessions.consume(uid,"delete",m[1],mid)
        if draft:
            deleted=await _delete_own(uid,draft.revision)
            await call.answer(t["deleted"] if deleted else t["stale"],show_alert=not deleted)
            await _show_public(call.message,uid,lang)
            return
    await call.answer(t["stale"],show_alert=True)
