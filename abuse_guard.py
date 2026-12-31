"""Process-local admission for AntiScam's single asyncio polling loop.

Use `with guard.admit(uid, cid, kind="heavy") as p` and return if not p.allowed.
There is no await, wait list, I/O or periodic task. Keep the permit until the
actual work finishes. Separate lanes reserve room for navigation and support.
Authenticated Telegram payment events belong outside this guard. This bounds
application work; it is not an edge/network DDoS mitigation.
"""
import math
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Limit:
    burst: int
    per_second: float
    parallel: int

    def __post_init__(self):
        if self.burst < 1 or self.parallel < 1 or not 0 < self.per_second < math.inf:
            raise ValueError("admission limits must be positive and finite")


@dataclass(frozen=True, slots=True)
class LaneLimits:
    user: Limit
    chat: Limit
    total: Limit


DEFAULTS = {
    #                             burst, refill/sec, parallel
    "light": LaneLimits(Limit(12, 2, 4), Limit(32, 8, 12), Limit(80, 40, 32)),
    "heavy": LaneLimits(Limit(3, 0.25, 2), Limit(8, 1, 3), Limit(12, 5, 4)),
    "control": LaneLimits(Limit(6, 1, 2), Limit(12, 3, 4), Limit(18, 8, 6)),
}


class _Bucket:
    __slots__ = ("tokens", "updated", "busy")

    def __init__(self, limit, now):
        self.tokens = float(limit.burst)
        self.updated = now
        self.busy = 0

    def available(self, limit, now):
        return min(limit.burst, self.tokens + (now - self.updated) * limit.per_second)

    def wait(self, limit, now):
        rate_wait = (1 - self.available(limit, now)) / limit.per_second
        return max(0, math.ceil(rate_wait), int(self.busy >= limit.parallel))

    def take(self, limit, now):
        self.tokens = self.available(limit, now) - 1
        self.updated = now
        self.busy += 1


class _Registry:
    def __init__(self, limit, max_keys, ttl):
        self.limit, self.max_keys, self.ttl = limit, max_keys, ttl
        self.rows = {}
        # Only idle entries are eligible for expiry; a live permit pins its row.
        self.idle = OrderedDict()

    def wait(self, key, now):
        # Bound cleanup per update even after the whole service has been idle.
        for _ in range(8):
            if not self.idle:
                break
            oldest, since = next(iter(self.idle.items()))
            if now - since < self.ttl:
                break
            self.idle.popitem(last=False)
            del self.rows[oldest]
        if key in self.rows:
            return self.rows[key].wait(self.limit, now)
        if len(self.rows) < self.max_keys:
            return 0
        # Don't evict active or recently used budgets just to admit a fresh ID.
        if self.idle:
            return max(1, math.ceil(next(iter(self.idle.values())) + self.ttl - now))
        return 1

    def take(self, key, now):
        if key not in self.rows:
            self.rows[key] = _Bucket(self.limit, now)
        self.idle.pop(key, None)
        self.rows[key].take(self.limit, now)

    def release(self, key, now):
        row = self.rows[key]
        row.busy -= 1
        if not row.busy:
            self.idle[key] = now


class _Lane:
    def __init__(self, limits, max_keys, ttl, now):
        self.limit = limits.total
        self.total = _Bucket(limits.total, now)
        self.users = _Registry(limits.user, max_keys, ttl)
        self.chats = _Registry(limits.chat, max_keys, ttl)


class Permit:
    __slots__ = ("allowed", "notify", "retry_after", "_release")

    def __init__(self, allowed, notify=False, retry_after=0, release=None):
        self.allowed = allowed
        self.notify = notify
        self.retry_after = retry_after
        self._release = release

    def release(self):
        if self._release is not None:
            callback, self._release = self._release, None
            callback()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()


class AbuseGuard:
    def __init__(self, *, limits: Mapping[str, LaneLimits] | None = None,
                 max_keys=4096, ttl=180.0, notice_interval=15.0,
                 clock: Callable[[], float] = time.monotonic):
        if max_keys < 1 or not 0 < ttl < math.inf or not 0 < notice_interval < math.inf:
            raise ValueError("invalid admission bounds")
        self._clock = clock
        self._now = clock()
        self._lanes = {kind: _Lane(policy, max_keys, ttl, self._now)
                       for kind, policy in (DEFAULTS | dict(limits or {})).items()}
        self._notice_interval = notice_interval
        self._notice_limit = Limit(4, 0.5, 1)  # shared across all users, chats and lanes
        self._notice_funds = _Bucket(self._notice_limit, self._now)
        self._noticed = OrderedDict()
        self._notice_keys = max(2, 2 * max_keys)

    def _time(self):
        self._now = max(self._now, self._clock())
        return self._now

    def _may_notify(self, user_id, chat_id, now):
        limit, bucket = self._notice_limit, self._notice_funds
        funds = bucket.available(limit, now)
        if funds < 1:
            return False
        for _ in range(8):
            if not self._noticed or next(iter(self._noticed.values())) > now:
                break
            self._noticed.popitem(last=False)
        keys = [("u", user_id)] if user_id is not None else []
        if chat_id is not None:
            keys.append(("c", chat_id))
        if (any(self._noticed.get(k, -math.inf) > now for k in keys)
                or len(self._noticed) + sum(k not in self._noticed for k in keys) > self._notice_keys):
            return False
        bucket.tokens, bucket.updated = funds - 1, now
        for k in keys:
            self._noticed[k] = now + self._notice_interval
            self._noticed.move_to_end(k)
        return True

    def admit(self, user_id: int | None, chat_id: int | None, *, kind="light") -> Permit:
        """Atomically debit all applicable budgets or none; never enqueue.

        IDs must come from the Telegram update, not text or callback payloads.
        notify is a permission to send at most one brief slowdown response, not
        an obligation (keep groups silent). retry_after is an integer estimate.
        """
        lane, now = self._lanes[kind], self._time()
        if user_id is None and chat_id is None:
            user_id = 0  # one bounded anonymous bucket, not one per update
        scopes = tuple((reg, key) for reg, key in
                       ((lane.users, user_id), (lane.chats, chat_id)) if key is not None)
        wait = lane.total.wait(lane.limit, now)
        if not wait:
            wait = max(reg.wait(key, now) for reg, key in scopes)
        if wait:
            return Permit(False, self._may_notify(user_id, chat_id, now), wait)
        lane.total.take(lane.limit, now)
        for reg, key in scopes:
            reg.take(key, now)

        def release():
            end = self._time()
            lane.total.busy -= 1
            for reg, key in scopes:
                reg.release(key, end)

        return Permit(True, release=release)
