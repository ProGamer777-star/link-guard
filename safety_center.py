"""Self-service incident guidance and owner-bound, short-lived UI state.

No message content, personal incident details or checklist marks are persisted.
The only mutating action is an explicitly confirmed deletion of the user's check history.
"""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import secrets
import time

from texts.safety import COPY
from texts import TEXTS

SCREEN_NAMES = frozenset({"safety", "settings", "scam", "privacy"})
TOPICS = ("account", "payment", "device")
TEXT_TTL = 300
ERASE_TTL = 300
MAX_SESSIONS = 4096


def owns_private(message, user) -> bool:
    """A UI action may access/change data only in the actor's personal chat."""
    chat = getattr(message, "chat", None)
    uid = getattr(user, "id", None)
    return (type(uid) is int and uid > 0 and not getattr(user, "is_bot", False)
            and getattr(chat, "type", None) == "private"
            and getattr(chat, "id", None) == uid)


@dataclass
class EraseRequest:
    token: str
    expires: float
    message_id: int = 0


class Sessions:
    """At most one live text prompt and one erase confirmation per account."""
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._text = OrderedDict()
        self._erase = OrderedDict()

    def _trim(self, items, expires):
        now = self._clock()
        for uid, item in tuple(items.items()):
            if expires(item) <= now:
                items.pop(uid, None)
        while len(items) > MAX_SESSIONS:
            items.popitem(last=False)

    def arm_text(self, user_id: int) -> None:
        self._text.pop(user_id, None)
        self._text[user_id] = self._clock() + TEXT_TTL
        self._trim(self._text, lambda expiry: expiry)

    def text_pending(self, user_id: int) -> bool:
        expiry = self._text.get(user_id, 0)
        if expiry <= self._clock():
            self.cancel_text(user_id)
            return False
        return True

    def cancel_text(self, user_id: int) -> None:
        self._text.pop(user_id, None)

    def consume_text(self, user_id: int) -> bool:
        if not self.text_pending(user_id):
            return False
        self.cancel_text(user_id)
        return True

    def request_erase(self, user_id: int) -> str:
        self._erase.pop(user_id, None)
        token = secrets.token_urlsafe(12)
        self._erase[user_id] = EraseRequest(token, self._clock() + ERASE_TTL)
        self._trim(self._erase, lambda request: request.expires)
        return token

    def bind_erase(self, user_id: int, token: str, message_id: int) -> bool:
        request = self._erase.get(user_id)
        if (not request or request.token != token or request.message_id
                or request.expires <= self._clock() or type(message_id) is not int or message_id <= 0):
            return False
        request.message_id = message_id
        return True

    def consume_erase(self, user_id: int, message_id: int, token: str) -> bool:
        request = self._erase.get(user_id)
        if not request:
            return False
        if request.expires <= self._clock():
            self._erase.pop(user_id, None)
            return False
        if not request.message_id or request.message_id != message_id or request.token != token:
            return False
        del self._erase[user_id]
        return True


sessions = Sessions()


def screen(name: str, lang: str):
    """Render a safety/settings screen using plain rows; the caller builds Telegram markup."""
    c, t = COPY[lang], TEXTS[lang]
    if name == "safety":
        rows = [[(c["topics"][topic]["title"], f"safety:incident:{topic}:0")] for topic in TOPICS]
        rows.extend([[(c["btn_scam"], "screen:scam")], [(c["btn_privacy"], "screen:privacy")],
                     [(t["btn_back"], "screen:menu")]])
    elif name == "settings":
        rows = [[(t["btn_lang"], "screen:lang"), (c["btn_privacy"], "screen:privacy")],
                [(c["btn_news"], "campaigns:news"), (c["btn_support"], "support:home")],
                [(c["btn_reviews"], "reviews:home")], [(t["btn_terms"], "terms"), (t["btn_credits"], "screen:credits")],
                [(t["btn_back"], "screen:menu")]]
    elif name == "scam":
        rows = [[(t["btn_back"], "screen:safety"), (t["btn_menu"], "screen:menu")]]
    elif name == "privacy":
        rows = [[(t["btn_history"], "history"), (c["btn_history_export"], "history:export")],
                [(c["btn_erase"], "history_clear")],
                [(t["btn_back"], "screen:settings"), (t["btn_menu"], "screen:menu")]]
    else:
        raise ValueError("Unknown safety screen")
    return name, c[name], rows


def parse_incident(data: str):
    """Stateless checklist navigation: all callbacks are limited to known topics and masks."""
    parts = data.split(":")
    if len(parts) != 4 or parts[:2] != ["safety", "incident"]:
        return None
    topic, raw_mask = parts[2:]
    if topic not in TOPICS or not raw_mask or len(raw_mask) > 2 or not raw_mask.isascii() or not raw_mask.isdecimal():
        return None
    mask = int(raw_mask)
    n = len(COPY["ru"]["topics"][topic]["steps"])
    return (topic, mask) if 0 <= mask < 1 << n else None


def incident(lang: str, topic: str, mask: int):
    c, t = COPY[lang], TEXTS[lang]
    item = c["topics"][topic]
    steps = item["steps"]
    if type(mask) is not int or not 0 <= mask < 1 << len(steps):
        raise ValueError("Invalid checklist mask")
    lines = [f"<b>{escape(item['title'])}</b>", item["intro"], ""]
    rows = []
    for i, (title, detail) in enumerate(steps):
        bit = 1 << i
        checked = bool(mask & bit)
        marker = "✅" if checked else "▫️"
        lines.extend([f"{marker} <b>{i + 1}. {escape(title)}</b>", detail, ""])
        rows.append([(f"{marker} {title}", f"safety:incident:{topic}:{mask ^ bit}")])
    lines.append(c["progress"].format(count=mask.bit_count(), total=len(steps)))
    if mask:
        rows.append([(c["btn_reset"], f"safety:incident:{topic}:0")])
    rows.append([(t["btn_back"], "screen:safety"), (t["btn_menu"], "screen:menu")])
    return "safety", "\n".join(lines), rows


def text_result(lang: str, signals) -> str:
    """Show labels/reasons only, never the input text, URLs, codes or other private content."""
    c, t = COPY[lang], TEXTS[lang]
    signals = tuple(dict.fromkeys(signals))
    lines = [c["scam_found"] if signals else c["scam_none"]]
    if signals:
        lines.append("")
        for code in signals:
            label = t["scam"].get(code, c["scam_unknown"])
            reason = t["why"].get(code)
            lines.append(f"• <b>{escape(label)}</b>")
            if reason:
                lines.append(escape(reason))
    lines.extend(["", c["scam_caution"]])
    return "\n".join(lines)


def dashboard_status(lang: str, status) -> str:
    """The account snapshot is authoritative; never invent remaining checks or expiry."""
    c = COPY[lang]
    if status.remaining is not None:
        return c["status_free"].format(limit=status.daily_limit, remaining=status.remaining)
    if status.premium_until:
        try:
            expiry = datetime.fromtimestamp(status.premium_until, timezone.utc)
        except (OverflowError, OSError, TypeError, ValueError):
            pass
        else:
            if expiry.timestamp() > time.time():
                return c["status_paid"].format(date=f"{expiry:%d.%m.%Y %H:%M}")
    return c["status_unlimited"]
