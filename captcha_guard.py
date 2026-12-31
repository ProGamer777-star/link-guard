"""One-use, in-process challenges for a single Telegram polling worker.

The caller must validate that the update belongs to the sender's private chat,
send the rendered image, then bind the message ID Telegram returns. Verification
is durable in the application's user store, not in this temporary guard.
"""
import math
import re
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock


_ALPHABET = "ACDEFHJKMNPRTUVWXY34679"
_DIGITS = 5
_COUNT = 6
_CALLBACK = re.compile(r"captcha:([A-Za-z0-9_-]{16}):([0-5])", re.ASCII)
_TEXT_ANSWER = re.compile(r"[A-Za-z0-9]{5}", re.ASCII)


@dataclass(frozen=True, slots=True)
class Challenge:
    token: str
    code: str
    options: tuple[str, ...]

    def callback(self, index: int) -> str:
        if type(index) is not int or not 0 <= index < len(self.options):
            raise ValueError("invalid option")
        return f"captcha:{self.token}:{index}"


@dataclass(frozen=True, slots=True)
class Result:
    status: str
    retry_after: int = 0
    challenge: Challenge | None = None


@dataclass(slots=True)
class _Entry:
    touched: float
    token: str = ""
    answer: int = -1
    code: str = ""
    message_id: int = 0
    expires: float = 0
    next_issue: float = 0
    fails: int = 0
    forget_fails: float = 0
    blocked_until: float = 0

    def invalidate(self):
        self.token, self.answer, self.code, self.message_id = "", -1, "", 0


def _label(number: int) -> str:
    digits = []
    for _ in range(_DIGITS):
        number, digit = divmod(number, len(_ALPHABET))
        digits.append(_ALPHABET[digit])
    return "".join(digits)


class CaptchaGuard:
    def __init__(
        self, *, ttl: int = 120, cooldown: int = 90, tries: int = 3,
        min_interval: int = 4, failure_window: int = 300, max_keys: int = 2048,
        burst: int = 8, refill_per_second: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        for value in (ttl, cooldown, tries, min_interval, failure_window, max_keys, burst):
            if type(value) is not int or value < 1:
                raise ValueError("limits must be positive integers")
        if not 0 < refill_per_second < math.inf:
            raise ValueError("refill rate must be finite and positive")
        self._ttl, self._cooldown, self._tries = ttl, cooldown, tries
        self._min_interval, self._failure_window = min_interval, failure_window
        self._retention = max(ttl, cooldown, min_interval, failure_window)
        self._max_keys = max_keys
        self._clock = clock
        self._burst, self._rate = burst, refill_per_second
        self._budget, self._refilled = float(burst), clock()
        self._entries: OrderedDict[int, _Entry] = OrderedDict()
        self._lock = Lock()
        self._random = secrets.SystemRandom()

    def _trim(self, now):
        for _ in range(8):
            if not self._entries:
                break
            uid, oldest = next(iter(self._entries.items()))
            if now - oldest.touched < self._retention:
                break
            del self._entries[uid]

    def _touch(self, uid, row, now):
        row.touched = now
        self._entries.move_to_end(uid)

    def issue(self, uid: int) -> Result:
        """Reserve one render/send; 'active' includes already reserved in-flight sends."""
        if type(uid) is not int or uid <= 0:
            raise ValueError("expected a positive Telegram user ID")
        with self._lock:
            now = self._clock()
            self._trim(now)
            row = self._entries.get(uid)
            if row:
                if row.blocked_until > now:
                    return Result("cooldown", math.ceil(row.blocked_until - now))
                if row.token and row.expires > now:
                    return Result("active", math.ceil(row.expires - now))
                if row.token:
                    row.invalidate()
                if row.next_issue > now:
                    return Result("throttled", math.ceil(row.next_issue - now))
            elif len(self._entries) >= self._max_keys:
                remaining = next(iter(self._entries.values())).touched + self._retention - now
                return Result("busy", max(1, math.ceil(remaining)))

            self._budget = min(self._burst, self._budget + (now - self._refilled) * self._rate)
            self._refilled = now
            if self._budget < 1:
                return Result("busy", math.ceil((1 - self._budget) / self._rate))
            self._budget -= 1
            if row is None:
                row = self._entries[uid] = _Entry(now)
            self._touch(uid, row, now)
            if row.forget_fails <= now:
                row.fails = 0
            labels = tuple(_label(n) for n in self._random.sample(range(len(_ALPHABET) ** _DIGITS), _COUNT))
            index = secrets.randbelow(_COUNT)
            token = secrets.token_urlsafe(12)
            row.token, row.answer, row.message_id = token, index, 0
            row.code = labels[index]
            row.expires, row.next_issue = now + self._ttl, now + self._min_interval
            return Result("issued", challenge=Challenge(token, labels[index], labels))

    def bind_message(self, uid: int, token: str, message_id: int) -> bool:
        """Permit answers on this Telegram message only; a second binding is refused."""
        if type(message_id) is not int or message_id <= 0:
            return False
        with self._lock:
            row = self._entries.get(uid)
            if not row or not row.token or row.token != token or row.message_id or self._clock() >= row.expires:
                return False
            row.message_id = message_id
            return True

    def abort(self, uid: int, token: str) -> bool:
        """Release only this *unsent* reservation, retaining its render throttle."""
        with self._lock:
            row = self._entries.get(uid)
            if not row or not row.token or row.token != token or row.message_id:
                return False
            row.invalidate()
            return True

    def check(self, uid: int, message_id: int, data: str) -> Result:
        """Check and consume an answer atomically. Stale callbacks never penalize."""
        if type(message_id) is not int or message_id <= 0 or not isinstance(data, str) or len(data) > 64:
            return Result("stale")
        match = _CALLBACK.fullmatch(data)
        if not match:
            return Result("stale")
        token, option = match.groups()
        with self._lock:
            now = self._clock()
            row = self._entries.get(uid)
            if not row or not row.token or row.message_id != message_id or not secrets.compare_digest(row.token, token):
                return Result("stale")
            if now >= row.expires:
                row.invalidate()
                return Result("expired")
            return self._finish(uid, row, now, row.answer == int(option))

    def check_text(self, uid: int, text: str | None) -> Result:
        """Consume a typed five-character ASCII answer only after successful delivery.

        The user can retry typos in the answer format without losing the picture.
        No answer labels or random-choice buttons need to be sent to Telegram.
        """
        with self._lock:
            now = self._clock()
            row = self._entries.get(uid)
            if not row or not row.token or not row.message_id:
                return Result("stale")
            if now >= row.expires:
                row.invalidate()
                return Result("expired")
            if not isinstance(text, str) or len(text) != _DIGITS or not _TEXT_ANSWER.fullmatch(text):
                return Result("invalid")
            return self._finish(uid, row, now, secrets.compare_digest(row.code, text.upper()))

    def _finish(self, uid, row, now, correct):
        # Called under the lock after validating the submitted answer's challenge.
        row.invalidate()
        if correct:
            del self._entries[uid]
            return Result("passed")
        self._touch(uid, row, now)
        row.fails = row.fails + 1 if row.forget_fails > now else 1
        row.forget_fails = now + self._failure_window
        row.next_issue = now  # honest mistake: another fresh picture immediately
        if row.fails >= self._tries:
            row.fails = 0
            row.blocked_until = now + self._cooldown
            return Result("cooldown", self._cooldown)
        return Result("wrong")
