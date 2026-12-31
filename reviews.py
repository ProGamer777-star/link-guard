"""Anonymous, consented reviews of paid Premium experience.

The SQLite table is private and keyed to immutable Telegram user IDs. The public view
contains only ratings, separately moderated text, and a live paid-receipt badge. No
name, username, amount, charge identifier, internal review ID, or timestamp is rendered
there. A positive or negative rating is counted identically. Text can be held back for
personal data, links or abuse, never rating sentiment. No public text before moderation.
"""
from collections import OrderedDict
from dataclasses import dataclass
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

MAX_TEXT = 300
SESSION_TTL = 600
MAX_SESSIONS = 4096
PAGE_SIZE = 5
MOD_PAGE_SIZE = 4
MAX_PAGE = 9999
router = Router()

# A paid badge comes from successfully recorded Premium receipts, not from lifetime
# access, a promotional/manual grant, a quote, a referral, or an unmatched receipt.
# Retain the old receipt rows migrated by payment_store.init() (kind='legacy').
_PAID_WHERE = "p.refunded = 0 AND p.stars > 0 AND length(trim(p.charge_id)) > 0 AND p.kind IN ('prepaid','legacy')"
_PAID_QUERY = f"SELECT 1 FROM payments p WHERE p.user_id = ? AND {_PAID_WHERE} LIMIT 1"

COPY = {
    "ru": {
        "title": "Отзывы о Premium", "about": "Здесь только отзывы о реальной покупке Premium. Значок подтверждает сохранённую оплату без возврата, но не достоверность описанного опыта.",
        "summary": "Средняя оценка: {avg}/5 · Всего оценок: {count}", "empty": "Оценок и отзывов пока нет.", "distribution": "Распределение оценок", "paid": "✓ Покупка подтверждена", "anonymous": "Анонимная оценка", "mine": "Ваша оценка: {rating}/5", "write": "Оставить отзыв", "edit": "Изменить свой отзыв", "delete": "Удалить свой отзыв", "need_paid": "Оставить первый отзыв можно после подтверждённой оплаты Premium без возврата.",
        "rate": "Оцените свой опыт покупки и использования Premium от 1 до 5. Любая честная оценка приветствуется.", "prompt": "Напишите об опыте (до {max} символов) или пропустите. Не указывайте имена, контакты, номера, ссылки или чужие личные данные.", "skip": "Без текста", "cancel": "Отмена", "back": "Назад", "menu": "В меню", "prev": "◀️", "next": "▶️", "too_long": "Пришлите обычный текст до {max} символов или выберите «Без текста».", "pii": "Удалите из текста ссылки, контакты, номера и другие личные данные. Затем отправьте текст снова.", "stale": "Эта форма уже закрыта. Откройте отзывы заново.",
        "preview": "Предпросмотр отзыва", "no_text": "Без текста", "consent": "После подтверждения оценка попадёт в общую статистику и будет видна анонимно. Текст появится только после проверки владельцем на оскорбления и личные данные, независимо от оценки. Ваш Telegram ID, оценка и текст сохранятся в закрытой базе; публично ID и имя не показываются. При наличии подтверждённой покупки появится соответствующий значок. Вы можете удалить отзыв; это не удалит уже доставленные сообщения.", "confirm": "Согласен, опубликовать", "saved": "Оценка сохранена. Текст, если есть, ожидает проверки. Спасибо за честный отзыв!", "delete_prompt": "Удалить вашу оценку и текст из базы? Они исчезнут из последующих просмотров и статистики. Уже доставленные сообщения могут остаться.", "delete_confirm": "Да, удалить", "deleted": "Ваш отзыв удалён.",
        "owner_title": "Модерация отзывов", "policy": "Публикуйте допустимые тексты, скрывайте только оскорбления, личные данные или ссылки. Оценка считается независимо от модерации текста. Не скрывайте отзывы за негативное мнение.", "pending": "На проверке", "visible": "Опубликованные тексты", "hidden": "Скрытые тексты", "approve": "Показать текст", "hide": "Скрыть текст", "owner_empty": "В этом разделе пока нет текстов.", "moderated": "Текст обновлён. Оценка не изменена.", "owner_back": "Админ-панель", "denied": "Недостаточно прав.", "text_pending": "Текст ожидает проверки", "text_hidden": "Текст не показывается", "text_visible": "Текст опубликован",
    },
    "en": {
        "title": "Premium reviews", "about": "Reviews of actual Premium purchases. The badge confirms a recorded, non-refunded payment, not the truth of someone's reported experience.",
        "summary": "Average: {avg}/5 · Total ratings: {count}", "empty": "There are no ratings or reviews yet.", "distribution": "Rating distribution", "paid": "✓ Purchase verified", "anonymous": "Anonymous rating", "mine": "Your rating: {rating}/5", "write": "Leave a review", "edit": "Edit your review", "delete": "Delete your review", "need_paid": "A first review requires a recorded Premium payment that has not been refunded.",
        "rate": "Rate your experience buying and using Premium from 1 to 5. All honest ratings are welcome.", "prompt": "Describe your experience (up to {max} characters), or skip. Do not include names, contact details, numbers, links or other people's personal data.", "skip": "No text", "cancel": "Cancel", "back": "Back", "menu": "Menu", "prev": "◀️", "next": "▶️", "too_long": "Send plain text of up to {max} characters or select No text.", "pii": "Remove links, contact details, numbers and other personal data, then send the text again.", "stale": "This form is closed. Open Reviews again.",
        "preview": "Review preview", "no_text": "No text", "consent": "After confirming, your anonymous rating will count in the total and be displayed. Text is shown only after the owner checks it for abuse and personal information, regardless of rating. Your Telegram ID, rating and text are stored in the private database; your ID and name are never displayed publicly. A verified purchase badge appears if a recorded payment qualifies. You may delete the review; previously delivered messages may remain.", "confirm": "I agree, publish", "saved": "Rating saved. Any text is awaiting moderation. Thank you for your honest review!", "delete_prompt": "Delete your rating and text from the database? They will be removed from future views and totals. Previously delivered messages may remain.", "delete_confirm": "Yes, delete", "deleted": "Your review has been deleted.",
        "owner_title": "Review moderation", "policy": "Show permissible text; hide only abuse, personal information or links. Ratings always count regardless of text moderation. Never hide criticism merely because it is negative.", "pending": "Pending", "visible": "Published text", "hidden": "Hidden text", "approve": "Show text", "hide": "Hide text", "owner_empty": "No review text in this section.", "moderated": "Text updated. Rating unchanged.", "owner_back": "Admin panel", "denied": "Not authorized.", "text_pending": "Text awaiting moderation", "text_hidden": "Text not displayed", "text_visible": "Text published",
    },
    "uk": {
        "title": "Відгуки про Premium", "about": "Тут лише відгуки про реальну покупку Premium. Позначка підтверджує збережену оплату без повернення, а не правдивість описаного досвіду.",
        "summary": "Середня оцінка: {avg}/5 · Усього оцінок: {count}", "empty": "Оцінок і відгуків ще немає.", "distribution": "Розподіл оцінок", "paid": "✓ Купівлю підтверджено", "anonymous": "Анонімна оцінка", "mine": "Ваша оцінка: {rating}/5", "write": "Залишити відгук", "edit": "Змінити свій відгук", "delete": "Видалити свій відгук", "need_paid": "Перший відгук можна залишити після підтвердженої оплати Premium без повернення.",
        "rate": "Оцініть свій досвід купівлі та використання Premium від 1 до 5. Будь-яка чесна оцінка вітається.", "prompt": "Опишіть досвід (до {max} символів) або пропустіть. Не зазначайте імена, контакти, номери, посилання чи чужі особисті дані.", "skip": "Без тексту", "cancel": "Скасувати", "back": "Назад", "menu": "У меню", "prev": "◀️", "next": "▶️", "too_long": "Надішліть звичайний текст до {max} символів або оберіть «Без тексту».", "pii": "Видаліть з тексту посилання, контакти, номери та інші особисті дані. Надішліть його знову.", "stale": "Цю форму вже закрито. Відкрийте відгуки знову.",
        "preview": "Попередній перегляд відгуку", "no_text": "Без тексту", "consent": "Після підтвердження анонімна оцінка буде видима та увійде до загальної статистики. Текст з’явиться лише після перевірки власником на образи й особисті дані, незалежно від оцінки. Ваш Telegram ID, оцінка і текст збережуться у закритій базі; публічно ID та ім’я не показуються. За наявності підтвердженої покупки з’явиться позначка. Відгук можна видалити, але вже надіслані повідомлення можуть залишитися.", "confirm": "Погоджуюсь, опублікувати", "saved": "Оцінку збережено. Текст, якщо є, чекає перевірки. Дякуємо за чесний відгук!", "delete_prompt": "Видалити вашу оцінку і текст із бази? Вони зникнуть із наступних переглядів і статистики. Уже надіслані повідомлення можуть залишитися.", "delete_confirm": "Так, видалити", "deleted": "Ваш відгук видалено.",
        "owner_title": "Модерація відгуків", "policy": "Публікуйте допустимі тексти, приховуйте лише образи, особисті дані або посилання. Оцінка враховується незалежно від модерації тексту. Не приховуйте негативні думки лише за критику.", "pending": "На перевірці", "visible": "Опубліковані тексти", "hidden": "Приховані тексти", "approve": "Показати текст", "hide": "Приховати текст", "owner_empty": "У цьому розділі ще немає текстів.", "moderated": "Текст оновлено. Оцінку не змінено.", "owner_back": "Адмін-панель", "denied": "Недостатньо прав.", "text_pending": "Текст чекає перевірки", "text_hidden": "Текст не показується", "text_visible": "Текст опубліковано",
    },
    "es": {
        "title": "Opiniones de Premium", "about": "Opiniones de compras reales de Premium. La insignia confirma un pago registrado sin reembolso, no la veracidad de la experiencia descrita.",
        "summary": "Media: {avg}/5 · Valoraciones: {count}", "empty": "Todavía no hay valoraciones ni opiniones.", "distribution": "Distribución de valoraciones", "paid": "✓ Compra verificada", "anonymous": "Valoración anónima", "mine": "Tu valoración: {rating}/5", "write": "Deja una opinión", "edit": "Edita tu opinión", "delete": "Elimina tu opinión", "need_paid": "Para dejar una primera opinión se requiere un pago registrado de Premium que no haya sido reembolsado.",
        "rate": "Valora tu experiencia comprando y usando Premium del 1 al 5. Todas las valoraciones sinceras son bienvenidas.", "prompt": "Describe tu experiencia (hasta {max} caracteres) o sáltala. No incluyas nombres, contactos, números, enlaces ni datos personales de otras personas.", "skip": "Sin texto", "cancel": "Cancelar", "back": "Atrás", "menu": "Menú", "prev": "◀️", "next": "▶️", "too_long": "Envía texto de hasta {max} caracteres o elige Sin texto.", "pii": "Quita los enlaces, contactos, números y otros datos personales, y vuelve a enviar el texto.", "stale": "Este formulario está cerrado. Abre Opiniones de nuevo.",
        "preview": "Vista previa de la opinión", "no_text": "Sin texto", "consent": "Al confirmar, tu valoración anónima se mostrará y contará en el total. El texto se mostrará cuando el propietario lo revise por abuso y datos personales, sin importar la valoración. Tu ID de Telegram, la valoración y el texto se guardan en la base de datos privada; tu ID y tu nombre no se muestran públicamente. Si hay un pago que cumple los requisitos, aparecerá una insignia de compra verificada. Puedes eliminar la opinión; los mensajes ya entregados podrían permanecer.", "confirm": "Acepto, publicar", "saved": "Valoración guardada. Si hay texto, está pendiente de revisión. ¡Gracias por tu opinión sincera!", "delete_prompt": "¿Eliminar tu valoración y texto de la base de datos? Desaparecerán de futuras consultas y totales. Los mensajes ya entregados podrían permanecer.", "delete_confirm": "Sí, eliminar", "deleted": "Tu opinión fue eliminada.",
        "owner_title": "Moderación de opiniones", "policy": "Muestra los textos admisibles; oculta solo abusos, datos personales o enlaces. La valoración siempre cuenta, independientemente de la moderación del texto. No ocultes críticas solo por ser negativas.", "pending": "Pendientes", "visible": "Textos publicados", "hidden": "Textos ocultos", "approve": "Mostrar texto", "hide": "Ocultar texto", "owner_empty": "No hay textos en esta sección.", "moderated": "Texto actualizado. Valoración sin cambios.", "owner_back": "Panel de administración", "denied": "No autorizado.", "text_pending": "Texto pendiente de revisión", "text_hidden": "Texto no visible", "text_visible": "Texto publicado",
    },
}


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


async def _save_confirmed(user_id, rating, body, submitted):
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
        exists = await _one(db, "SELECT 1 FROM premium_reviews WHERE user_id = ?", (user_id,))
        if not exists and not await _one(db, _PAID_QUERY, (user_id,)):
            return False
        # Any edited text goes back into moderation; ratings still count immediately.
        cur = await db.execute("""INSERT INTO premium_reviews(user_id,rating,body,text_state,revision,updated_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET rating=excluded.rating,
            body=excluded.body,text_state=excluded.text_state,revision=excluded.revision,updated_at=excluded.updated_at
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


async def public_page(page=0):
    """Never return identity, payment amount/id, moderation data, or timestamps."""
    if type(page) is not int or not 0 <= page <= MAX_PAGE:
        raise ValueError("invalid page")
    async with storage._db() as db:
        await db.execute("BEGIN")
        async with db.execute("SELECT rating, COUNT(*) FROM premium_reviews GROUP BY rating") as cur:
            counts = dict(await cur.fetchall())
        total = sum(counts.values())
        async with db.execute(f"""SELECT rating,CASE WHEN text_state='visible' THEN body ELSE '' END,
            EXISTS(SELECT 1 FROM payments p WHERE p.user_id = r.user_id AND {_PAID_WHERE})
            FROM premium_reviews r ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?""",
            (PAGE_SIZE, page*PAGE_SIZE)) as cur:
            rows = [PublicReview(rating, text if not contains_contact(text) else "", bool(paid))
                    for rating,text,paid in await cur.fetchall()]
    return counts,total,rows


async def _moderate(owner, review_id, revision, action):
    # Deliberately never delete, rewrite or hide ratings in moderation.
    if not admin_roles.is_owner(owner) or action not in ("show","hide"):
        return False
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db,"SELECT body,text_state FROM premium_reviews WHERE id=? AND revision=?",(review_id,revision))
        if not row or not admin_roles.is_owner(owner):
            return False
        body,state = row
        if action=="show" and (state != "pending" or not body or contains_contact(body)):
            return False
        if action=="hide" and state not in ("pending","visible"):
            return False
        cur = await db.execute("UPDATE premium_reviews SET text_state=?,revision=? WHERE id=? AND revision=?",
            ("visible" if action=="show" else "hidden",secrets.token_urlsafe(12),review_id,revision))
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


async def _show_public(message, uid, lang, page=0):
    t=_t(lang)
    counts,total,items=await public_page(page)
    if page and not items:
        page=0
        counts,total,items=await public_page(0)
    lines=[f"<b>{t['title']}</b>",t["about"],""]
    if total:
        avg=sum(score*n for score,n in counts.items())/total
        lines.extend([f"<b>{t['summary'].format(avg=f'{avg:.2f}',count=total)}</b>",t["distribution"],
                      " · ".join(f"{score}★: {counts.get(score,0)}" for score in range(5,0,-1)),""])
        for item in items:
            label=t["paid"] if item.paid else t["anonymous"]
            lines.append(f"<b>{_stars(item.rating)}</b> · {label}")
            if item.text:
                lines.append(escape(item.text))
            lines.append("")
    else:
        lines.append(t["empty"])
    rows=[]
    nav=[]
    if page>0:
        nav.append((t["prev"],f"reviews:page:{page-1}"))
    if (page+1)*PAGE_SIZE<total and page<MAX_PAGE:
        nav.append((t["next"],f"reviews:page:{page+1}"))
    if nav:
        rows.append(nav)
    own=await own_review(uid)
    if own:
        lines.append(t["mine"].format(rating=own[0]))
        if own[2]!="none":
            lines.append(t[f"text_{own[2]}"])
        rows.extend([[(t["edit"],"reviews:write")],[(t["delete"],"reviews:delete")]])
    elif await has_paid(uid):
        rows.append([(t["write"],"reviews:write")])
    else:
        lines.append(t["need_paid"])
    rows.append([(t["menu"],"menu_new")])
    await message.answer("\n".join(lines).strip(),reply_markup=_kb(*rows),parse_mode=ParseMode.HTML)


async def _ask_rating(message,uid,lang):
    t=_t(lang)
    if not await own_review(uid) and not await has_paid(uid):
        await message.answer(t["need_paid"],reply_markup=_kb(_back(t)))
        return
    draft=sessions.start(uid,"rate")
    row=[(str(n)+"★",f"reviews:rate:{draft.token}:{n}") for n in range(1,6)]
    await _send_draft(message,uid,draft,t["rate"],_kb(row,[(t["cancel"],"reviews:home")]))


async def _ask_text(message,uid,lang,rating):
    t=_t(lang)
    draft=sessions.start(uid,"text",rating=rating)
    await _send_draft(message,uid,draft,t["prompt"].format(max=MAX_TEXT),
        _kb([(t["skip"],f"reviews:skip:{draft.token}")],[(t["cancel"],"reviews:home")]))


async def _preview(message,uid,lang,rating,body):
    t=_t(lang)
    draft=sessions.start(uid,"confirm",rating=rating,body=body)
    text=f"<b>{t['preview']}</b>\n\n{_stars(rating)} ({rating}/5)\n{escape(body) if body else t['no_text']}\n\n{t['consent']}"
    await _send_draft(message,uid,draft,text,_kb([(t["confirm"],f"reviews:publish:{draft.token}")],
        [(t["edit"],"reviews:write"),(t["cancel"],"reviews:home")]))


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
            retry=sessions.start(uid,"text",rating=draft.rating)
            await _send_draft(message,uid,retry,t[key].format(max=MAX_TEXT),_kb(
                [(t["skip"],f"reviews:skip:{retry.token}")],[(t["cancel"],"reviews:home")]))
        return True
    if sessions.consume(uid,"text",draft.token,draft.message_id) is None:
        return True
    await _preview(message,uid,lang,draft.rating,body)
    return True


async def _owner_home(message,lang):
    t=_t(lang)
    async with storage._db() as db:
        async with db.execute("SELECT text_state,COUNT(*) FROM premium_reviews GROUP BY text_state") as cur:
            counts=dict(await cur.fetchall())
    rows=[[(f"{t[status]} ({counts.get(status,0)})",f"reviews:modlist:{status}:0")]
          for status in ("pending","visible","hidden")]
    rows.append([(t["owner_back"],"admin")])
    await message.answer(f"<b>{t['owner_title']}</b>\n\n{t['policy']}",reply_markup=_kb(*rows),parse_mode=ParseMode.HTML)


async def _owner_list(message,lang,status,page):
    t=_t(lang)
    async with storage._db() as db:
        total=(await _one(db,"SELECT COUNT(*) FROM premium_reviews WHERE text_state=?",(status,)))[0]
        if page*MOD_PAGE_SIZE>=total:
            page=0
        order="ASC" if status=="pending" else "DESC"
        async with db.execute(f"SELECT id,rating,body,revision FROM premium_reviews WHERE text_state=? ORDER BY updated_at {order},id {order} LIMIT ? OFFSET ?",
                              (status,MOD_PAGE_SIZE,page*MOD_PAGE_SIZE)) as cur:
            items=await cur.fetchall()
    lines=[f"<b>{t['owner_title']} · {t[status]}</b>",t["policy"],""]
    rows=[]
    for review_id,rating,body,revision in items:
        lines.append(f"#{review_id} · {_stars(rating)}\n{escape(body)}\n")
        actions=[]
        if status=="pending":
            actions.append((f"{t['approve']} #{review_id}",f"reviews:mod:show:{review_id}:{revision}"))
        if status in ("pending","visible"):
            actions.append((f"{t['hide']} #{review_id}",f"reviews:mod:hide:{review_id}:{revision}"))
        if actions:
            rows.append(actions)
    if not items:
        lines.append(t["owner_empty"])
    nav=[]
    if page:
        nav.append((t["prev"],f"reviews:modlist:{status}:{page-1}"))
    if (page+1)*MOD_PAGE_SIZE<total and page<MAX_PAGE:
        nav.append((t["next"],f"reviews:modlist:{status}:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([(t["back"],"reviews:owner")])
    await message.answer("\n".join(lines).strip(),reply_markup=_kb(*rows),parse_mode=ParseMode.HTML)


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
        result=re.fullmatch(r"reviews:modlist:(pending|visible|hidden):([0-9]{1,4})",data)
        if result:
            await call.answer()
            await _owner_list(call.message,lang,result[1],int(result[2]))
            return
        result=re.fullmatch(rf"reviews:mod:(show|hide):([1-9][0-9]{{0,18}}):({_TOKEN})",data)
        if result and int(result[2])<2**63:
            changed=await _moderate(uid,int(result[2]),result[3],result[1])
            await call.answer(t["moderated"] if changed else t["stale"],show_alert=not changed)
            if changed:
                await _owner_home(call.message,lang)
            return
    if data=="reviews:home" or re.fullmatch(r"reviews:page:[0-9]{1,4}",data):
        sessions.cancel(uid)
        await call.answer()
        await _show_public(call.message,uid,lang,0 if data=="reviews:home" else int(data.rsplit(":",1)[1]))
        return
    if data=="reviews:write":
        sessions.cancel(uid)
        await call.answer()
        await _ask_rating(call.message,uid,lang)
        return
    if data=="reviews:delete":
        sessions.cancel(uid)
        own=await own_review(uid)
        if own:
            await call.answer()
            draft=sessions.start(uid,"delete",revision=own[3])
            await _send_draft(call.message,uid,draft,t["delete_prompt"],_kb(
                [(t["delete_confirm"],f"reviews:erase:{draft.token}")],[(t["cancel"],"reviews:home")]))
            return
    m=re.fullmatch(rf"reviews:rate:({_TOKEN}):([1-5])",data)
    if m and sessions.consume(uid,"rate",m[1],mid):
        await call.answer()
        await _ask_text(call.message,uid,lang,int(m[2]))
        return
    m=re.fullmatch(rf"reviews:skip:({_TOKEN})",data)
    if m:
        draft=sessions.consume(uid,"text",m[1],mid)
        if draft:
            await call.answer()
            await _preview(call.message,uid,lang,draft.rating,"")
            return
    m=re.fullmatch(rf"reviews:publish:({_TOKEN})",data)
    if m:
        draft=sessions.consume(uid,"confirm",m[1],mid)
        if draft:
            submitted=time.time()
            saved=await _save_confirmed(uid,draft.rating,draft.body,submitted)
            await call.answer()
            await call.message.answer(t["saved"] if saved else t["need_paid"],reply_markup=_kb(_back(t)))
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
