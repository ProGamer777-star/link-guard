"""Private-chat screen replacement. Only explicitly rendered UI is disposable."""
import logging
from collections import OrderedDict

from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message

logger = logging.getLogger(__name__)
# No chat contents, only the previous screen's numeric message ID.
screens = OrderedDict()
MAX_SCREENS = 4096


def preserve_source(message):
    """Report/announcement controls can lead into menus without replacing the evidence."""
    markup = getattr(message, "reply_markup", None)
    if not markup or not hasattr(markup, "inline_keyboard"):
        return False
    actions = {getattr(button, "callback_data", "") or ""
               for row in markup.inline_keyboard for button in row}
    return ("campaigns:off" in actions or "menu_new" in actions
            and any(action.startswith("details:") or action == "premium" for action in actions))


async def displayed(source, sent, *, disposable=True):
    """Retire the preceding screen only after Telegram accepts the replacement."""
    if not isinstance(source, Message) or not isinstance(sent, Message):
        return sent
    chat_id = source.chat.id
    if (source.chat.type != ChatType.PRIVATE or sent.chat.type != ChatType.PRIVATE
            or sent.chat.id != chat_id or not sent.from_user or not sent.from_user.is_bot):
        return sent
    bot = source.bot
    if sent.from_user.id != bot.id:
        return sent
    key = (bot.id, chat_id)
    previous = screens.pop(key, None)
    if disposable:
        screens[key] = sent.message_id
        while len(screens) > MAX_SCREENS:
            screens.popitem(last=False)
    if previous is not None and previous != sent.message_id:
        try:
            await bot.delete_message(chat_id, previous)
        except TelegramAPIError as error:
            # E.g. the user already removed it or Telegram's deletion window ended.
            logger.debug("Could not remove previous menu (%s)", type(error).__name__)
    return sent


async def answer(source, *args, disposable=True, **kwargs):
    sent = await source.answer(*args, **kwargs)
    return await displayed(source, sent, disposable=disposable)


async def photo(source, *args, **kwargs):
    sent = await source.answer_photo(*args, **kwargs)
    return await displayed(source, sent)
