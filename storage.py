"""Настройки пользователей и история проверок (SQLite)."""
import asyncio
import calendar
import logging
import math
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite

# С Railway Volume данные переживают редеплой
DB_PATH = Path(os.getenv("RAILWAY_VOLUME_MOUNT_PATH") or ".") / "linkguard.db"
HISTORY_LIMIT = 100  # записей на пользователя
CHECK_KINDS = ("link", "file", "qr")
REFERRAL_GOAL = 5
REFERRAL_MONTHS = 1
logger = logging.getLogger(__name__)


@asynccontextmanager
async def _db():
    async with aiosqlite.connect(DB_PATH, timeout=5.0) as db:
        # FULL durability also applies to the WAL configured during init().
        await db.execute("PRAGMA synchronous=FULL")
        try:
            yield db
            await db.commit()
        except BaseException:
            with suppress(aiosqlite.Error):
                await db.rollback()
            raise


async def _ensure_wal(db) -> None:
    # Transitioning a new file to WAL can report SQLITE_BUSY immediately despite
    # the connection timeout when another process starts its migrations concurrently.
    for attempt in range(6):
        try:
            async with db.execute("PRAGMA journal_mode=WAL") as cur:
                mode = (await cur.fetchone())[0]
            if mode.lower() != "wal":
                logger.warning("SQLite WAL unavailable; using %s journal mode", mode)
            return
        except aiosqlite.OperationalError as error:
            code = getattr(error, "sqlite_errorcode", 0) & 0xff
            if attempt == 5 or code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            await asyncio.sleep(0.05 * 2**attempt)


async def init() -> None:
    async with _db() as db:
        # WAL allows independent status reads while short write transactions serialize.
        await _ensure_wal(db)
        await db.execute("BEGIN IMMEDIATE")
        await db.execute("CREATE TABLE IF NOT EXISTS users "
                         "(id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0, lang TEXT)")
        async with db.execute("PRAGMA table_info(users)") as cur:
            columns = {row[1] for row in await cur.fetchall()}
        for column, declaration in (("alert_mode", "TEXT"), ("premium_until", "REAL"), ("ref_count", "INTEGER")):
            if column not in columns:
                await db.execute(f"ALTER TABLE users ADD COLUMN {column} {declaration}")
        # Only identities reported by real private Telegram updates are stored here.
        await db.execute("CREATE TABLE IF NOT EXISTS user_identities "
                         "(user_id INTEGER PRIMARY KEY, username TEXT UNIQUE)")
        await db.execute("CREATE TABLE IF NOT EXISTS usage "
                         "(user_id INTEGER, day TEXT, n INTEGER, PRIMARY KEY (user_id, day))")
        await db.execute("CREATE TABLE IF NOT EXISTS payments "
                         "(charge_id TEXT PRIMARY KEY, user_id INTEGER, stars INTEGER, "
                         "created REAL, refunded INTEGER NOT NULL DEFAULT 0)")
        await db.execute("CREATE TABLE IF NOT EXISTS checks "
                         "(id INTEGER PRIMARY KEY, user_id INTEGER, target TEXT, verdict TEXT, created REAL, kind TEXT)")
        async with db.execute("PRAGMA table_info(checks)") as cur:
            check_columns = {row[1].lower() for row in await cur.fetchall()}
        if "kind" not in check_columns:
            # Existing rows deliberately retain NULL: names do not prove source type.
            await db.execute("ALTER TABLE checks ADD COLUMN kind TEXT")
        await db.execute("CREATE INDEX IF NOT EXISTS checks_user ON checks (user_id, id)")
        await db.execute("CREATE INDEX IF NOT EXISTS usage_day ON usage (day)")
        await db.execute("CREATE TABLE IF NOT EXISTS referral_edges "
                         "(invitee_id INTEGER PRIMARY KEY, inviter_id INTEGER NOT NULL, "
                         "captured_at REAL NOT NULL, confirmed_at REAL)")
        await db.execute("CREATE INDEX IF NOT EXISTS referral_inviter ON referral_edges (inviter_id, confirmed_at)")
        await db.execute("CREATE TABLE IF NOT EXISTS referral_milestones "
                         "(inviter_id INTEGER NOT NULL, milestone INTEGER NOT NULL, "
                         "awarded_at REAL, awarded_until REAL, PRIMARY KEY (inviter_id, milestone))")


async def _user_field(user_id: int, column: str):
    async with _db() as db:
        async with db.execute(f"SELECT {column} FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    return row and row[0]


async def get_user(user_id: int) -> tuple:
    rows = await _rows("SELECT verified, lang FROM users WHERE id = ?", user_id)
    return (bool(rows[0][0]), rows[0][1]) if rows else (False, None)


async def get_alert_mode(user_id: int) -> str:
    """'chat' — предупреждать в самом чате, 'me' — только владельца."""
    return await _user_field(user_id, "alert_mode") or "chat"


async def save_user(user_id: int, column: str, value) -> None:
    assert column in ("verified", "lang", "alert_mode", "premium_until", "ref_count")
    async with _db() as db:
        await db.execute(f"INSERT INTO users (id, {column}) VALUES (?, ?) "
                         f"ON CONFLICT(id) DO UPDATE SET {column} = excluded.{column}", (user_id, value))


def normalize_username(username: str | None) -> str | None:
    name = (username or "").removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,32}", name):
        return None
    return name.lower()


async def record_user_identity(user_id: int, username: str | None) -> None:
    """Store the latest observed username; uniqueness removes old ownership on reuse."""
    async with _db() as db:
        await db.execute("INSERT OR REPLACE INTO user_identities (user_id, username) VALUES (?, ?)",
                         (user_id, normalize_username(username)))


async def remember_web_identity_candidate(user_id: int, username: str) -> None:
    """Remember a signed, opted-in Mini App's first observed username only.

    An older still-valid launch may be replayed. Never replace a chat
    observation or claim a username already associated with another account.
    Admin lookup must still confirm the live Telegram chat and username.
    """
    if type(user_id) is not int or not 0 < user_id < 2**52 or not isinstance(username, str):
        return
    candidate = normalize_username(username)
    if candidate is None:
        return
    async with _db() as db:
        # The common refresh of an already-known account stays read-only.
        async with db.execute("SELECT 1 FROM user_identities WHERE user_id = ? OR username = ? LIMIT 1",
                              (user_id, candidate)) as cur:
            if await cur.fetchone():
                return
        # The uniqueness constraints still handle a concurrent chat update.
        await db.execute("INSERT OR IGNORE INTO user_identities (user_id, username) VALUES (?, ?)",
                         (user_id, candidate))


async def user_id_by_username(username: str) -> int | None:
    name = normalize_username(username)
    if name is None:
        return None
    rows = await _rows("SELECT user_id FROM user_identities WHERE username = ?", name)
    return rows[0][0] if rows else None


async def add_check(user_id: int, target: str, verdict: str, *, kind: str | None = None) -> None:
    if kind is not None and (not isinstance(kind, str) or kind not in CHECK_KINDS):
        raise ValueError("Check kind must be link, file, qr or None")
    async with _db() as db:
        await db.execute("INSERT INTO checks (user_id, target, verdict, created, kind) VALUES (?, ?, ?, ?, ?)",
                         (user_id, target[:100], verdict, time.time(), kind))
        await db.execute("DELETE FROM checks WHERE user_id = ? AND id NOT IN "
                         "(SELECT id FROM checks WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
                         (user_id, user_id, HISTORY_LIMIT))


async def history(user_id: int, limit: int = 8) -> tuple:
    """(сколько проверок по вердиктам, последние проверки)."""
    async with _db() as db:
        async with db.execute("SELECT verdict, COUNT(*) FROM checks WHERE user_id = ? GROUP BY verdict",
                              (user_id,)) as cur:
            counts = dict(await cur.fetchall())
        async with db.execute("SELECT target, verdict, created FROM checks WHERE user_id = ? "
                              "ORDER BY id DESC LIMIT ?", (user_id, limit)) as cur:
            last = await cur.fetchall()
    return counts, last


async def history_with_kind(user_id: int, limit: int = HISTORY_LIMIT) -> list:
    """Newest retained own rows and an exact source kind, or None when unknown."""
    if type(limit) is not int or limit < 0:
        raise ValueError("History row limit must be a nonnegative integer")
    return await _rows(
        "SELECT target, verdict, created, CASE WHEN kind IN ('link','file','qr') THEN kind ELSE NULL END "
        "FROM checks WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        user_id, min(limit, HISTORY_LIMIT),
    )


async def history_verdict_counts(user_id: int) -> dict:
    """Counts-only export: query no targets, timestamps or other users' rows."""
    rows = await _rows(
        "SELECT CASE WHEN verdict IN ('safe','warning','danger') THEN verdict ELSE 'unknown' END, COUNT(*) "
        "FROM (SELECT verdict FROM checks WHERE user_id = ? ORDER BY id DESC LIMIT ?) GROUP BY 1",
        user_id, HISTORY_LIMIT,
    )
    return dict(rows)


async def history_activity(user_id: int, days: int, *, now: float | None = None) -> dict:
    """Calendar-day counts in UTC from retained history only; never fetch targets."""
    if type(days) is not int or days not in (7, 30):
        raise ValueError("Activity period must be 7 or 30 calendar days")
    current = time.time() if now is None else now
    if type(current) not in (int, float) or not math.isfinite(current):
        raise ValueError("Activity requires a finite UTC timestamp")
    today = math.floor(current / 86400)
    first = today - days + 1
    dates = {day: datetime.fromtimestamp(day * 86400, timezone.utc).date().isoformat()
             for day in range(first, today + 1)}
    daily = dict.fromkeys(dates.values(), 0)
    totals = dict.fromkeys(("safe", "warning", "danger", "unknown"), 0)
    kind_totals = dict.fromkeys((*CHECK_KINDS, "unknown"), 0)
    # Limit the retained rows before filtering by time. Only dated, numeric
    # records in the chosen UTC period count; future/legacy undated rows do not.
    # SQLite's integer cast truncates toward zero, so subtract the fractional
    # negative case to obtain a true calendar-day floor even before 1970.
    rows = await _rows(
        "SELECT CAST(created / 86400 AS INTEGER) - (created / 86400 < CAST(created / 86400 AS INTEGER)), "
        "CASE WHEN verdict IN ('safe','warning','danger') THEN verdict ELSE 'unknown' END, "
        "CASE WHEN kind IN ('link','file','qr') THEN kind ELSE 'unknown' END, COUNT(*) "
        "FROM (SELECT created, verdict, kind FROM checks WHERE user_id = ? ORDER BY id DESC LIMIT ?) "
        "WHERE typeof(created) IN ('integer','real') AND created >= ? AND created <= ? GROUP BY 1, 2, 3",
        user_id, HISTORY_LIMIT, first * 86400, current,
    )
    for day, verdict, kind, count in rows:
        daily[dates[day]] += count
        totals[verdict] += count
        kind_totals[kind] += count
    return {"days": days, "start": dates[first], "end": dates[today],
            "totals": totals, "daily": daily, "kind_totals": kind_totals}


async def clear_history(user_id: int) -> None:
    async with _db() as db:
        await db.execute("DELETE FROM checks WHERE user_id = ?", (user_id,))


async def _rows(sql: str, *args) -> list:
    async with _db() as db:
        async with db.execute(sql, args) as cur:
            return await cur.fetchall()


async def premium_until(user_id: int) -> float:
    return await _user_field(user_id, "premium_until") or 0


def premium_expiry(base: float, amount: int, unit: str) -> float:
    """Extend in UTC, clamping calendar month/year durations to the last valid day."""
    if type(amount) is not int or amount <= 0 or unit not in ("hours", "days", "months", "years"):
        raise ValueError("Invalid Premium duration")
    try:
        date = datetime.fromtimestamp(base, timezone.utc)
        if unit in ("hours", "days"):
            date += timedelta(**{unit: amount})
        else:
            month_index = date.year * 12 + date.month - 1 + amount * (12 if unit == "years" else 1)
            year, month = divmod(month_index, 12)
            if not 1 <= year <= 9999:
                raise ValueError("Premium duration exceeds the supported date")
            month += 1
            date = date.replace(year=year, month=month,
                                day=min(date.day, calendar.monthrange(year, month)[1]))
        until = date.timestamp()
        # Check the stored float itself as well (rounding near year 10000).
        datetime.fromtimestamp(until, timezone.utc)
        return until
    except (OverflowError, OSError, ValueError) as error:
        raise ValueError("Premium duration exceeds the supported date") from error


async def _extend_premium(user_id: int, calculate) -> float:
    # Serializes concurrent manual/referral/payment credits on the same expiry.
    async with _db() as db:
        await db.execute("BEGIN IMMEDIATE")
        async with db.execute("SELECT premium_until FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
        base = max((row and row[0]) or 0, time.time())
        until = calculate(base)
        await db.execute("INSERT INTO users (id, premium_until) VALUES (?, ?) "
                         "ON CONFLICT(id) DO UPDATE SET premium_until = excluded.premium_until",
                         (user_id, until))
        return until


async def grant_premium(user_id: int, amount: int, unit: str) -> float:
    """Grant an arbitrary positive, representable duration without shortening Premium."""
    if type(user_id) is not int or not 0 < user_id < 2**52:
        raise ValueError("Invalid Telegram user ID")
    return await _extend_premium(user_id, lambda base: premium_expiry(base, amount, unit))


async def extend_premium(user_id: int, days: float) -> float:
    """Compatibility path for existing day-based referral awards."""
    if not 0 < days or not math.isfinite(days):
        raise ValueError("Invalid Premium duration")

    def calculate(base):
        until = base + days * 86400
        try:
            datetime.fromtimestamp(until, timezone.utc)
        except (OverflowError, OSError, ValueError) as error:
            raise ValueError("Premium duration exceeds the supported date") from error
        return until

    return await _extend_premium(user_id, calculate)


async def add_referral(user_id: int, limit: int) -> bool:
    """Legacy API: retain old counters; serialized increment for pre-milestone callers."""
    if limit <= 0:
        return False
    async with _db() as db:
        cur = await db.execute("INSERT INTO users (id, ref_count) VALUES (?, 1) "
                               "ON CONFLICT(id) DO UPDATE SET ref_count = COALESCE(ref_count, 0) + 1 "
                               "WHERE COALESCE(ref_count, 0) < ?", (user_id, limit))
        return cur.rowcount == 1


def _valid_user_id(user_id: int) -> bool:
    return type(user_id) is int and 0 < user_id < 2**52


@dataclass(frozen=True)
class ReferralProgress:
    confirmed: int
    historical: int
    total: int
    earned_months: int

    @property
    def progress(self) -> int:
        return self.confirmed % REFERRAL_GOAL

    @property
    def until_next(self) -> int:
        return REFERRAL_GOAL - self.progress

    @property
    def pending_months(self) -> int:
        return self.confirmed // REFERRAL_GOAL * REFERRAL_MONTHS - self.earned_months


@dataclass(frozen=True)
class ReferralConfirmation:
    inviter_id: int
    confirmed: int
    awarded_until: float | None
    awarded_months: int = 0
    pending_months: int = 0

    @property
    def progress(self) -> int:
        return self.confirmed % REFERRAL_GOAL

    @property
    def until_next(self) -> int:
        return REFERRAL_GOAL - self.progress


async def capture_referral(invitee_id: int, inviter_id: int) -> bool:
    """Record only the first valid invitation before verification; persistent across restarts."""
    if not (_valid_user_id(invitee_id) and _valid_user_id(inviter_id)) or invitee_id == inviter_id:
        return False
    async with _db() as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "INSERT OR IGNORE INTO referral_edges (invitee_id, inviter_id, captured_at) "
            "SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM users WHERE id = ? AND verified = 1) "
            "AND NOT EXISTS (SELECT 1 FROM users WHERE id = ? AND verified = 1)",
            (invitee_id, inviter_id, time.time(), inviter_id, invitee_id))
        return cur.rowcount == 1


async def confirm_user_with_referral(user_id: int) -> ReferralConfirmation | None:
    """Verify a newly confirmed user and reward their recorded inviter in one transaction."""
    if not _valid_user_id(user_id):
        raise ValueError("Invalid Telegram user ID")
    async with _db() as db:
        await db.execute("BEGIN IMMEDIATE")
        # Return without paying again even if updates or CAPTCHA callbacks are redelivered.
        cur = await db.execute("INSERT INTO users (id, verified) VALUES (?, 1) "
                               "ON CONFLICT(id) DO UPDATE SET verified = 1 WHERE verified = 0", (user_id,))
        if cur.rowcount != 1:
            return None
        now = time.time()
        async with db.execute("SELECT inviter_id FROM referral_edges WHERE invitee_id = ? AND confirmed_at IS NULL",
                              (user_id,)) as cur:
            edge = await cur.fetchone()
        if not edge:
            return None
        inviter = edge[0]
        await db.execute("UPDATE referral_edges SET confirmed_at = ? WHERE invitee_id = ?", (now, user_id))
        await db.execute("UPDATE users SET ref_count = COALESCE(ref_count, 0) + 1 WHERE id = ?", (inviter,))
        async with db.execute("SELECT COUNT(*) FROM referral_edges WHERE inviter_id = ? AND confirmed_at IS NOT NULL",
                              (inviter,)) as cur:
            confirmed = (await cur.fetchone())[0]
        if confirmed % REFERRAL_GOAL == 0:
            await db.execute("INSERT OR IGNORE INTO referral_milestones (inviter_id, milestone) VALUES (?, ?)",
                             (inviter, confirmed // REFERRAL_GOAL))
        async with db.execute("SELECT milestone FROM referral_milestones WHERE inviter_id = ? AND awarded_at IS NULL "
                              "ORDER BY milestone", (inviter,)) as cur:
            pending = await cur.fetchall()
        awarded_until = None
        awarded = 0
        if pending:
            async with db.execute("SELECT premium_until FROM users WHERE id = ?", (inviter,)) as cur:
                current = await cur.fetchone()
            start = max((current and current[0]) or 0, now)
            for (milestone,) in pending:
                try:
                    start = premium_expiry(start, REFERRAL_MONTHS, "months")
                except ValueError:
                    # An extreme manual grant near year 9999 must not lose a milestone or block CAPTCHA.
                    # Its outstanding reward stays recorded for reconciliation on a later confirmation.
                    break
                await db.execute("UPDATE referral_milestones SET awarded_at = ?, awarded_until = ? "
                                 "WHERE inviter_id = ? AND milestone = ?", (now, start, inviter, milestone))
                awarded += REFERRAL_MONTHS
                awarded_until = start
            if awarded_until is not None:
                await db.execute("UPDATE users SET premium_until = ? WHERE id = ?", (awarded_until, inviter))
        return ReferralConfirmation(inviter, confirmed, awarded_until, awarded,
                                    len(pending) * REFERRAL_MONTHS - awarded)


async def referral_progress(user_id: int) -> ReferralProgress:
    rows = await _rows(
        "SELECT COALESCE((SELECT ref_count FROM users WHERE id = ?), 0), "
        "(SELECT COUNT(*) FROM referral_edges WHERE inviter_id = ? AND confirmed_at IS NOT NULL), "
        "(SELECT COUNT(*) FROM referral_milestones WHERE inviter_id = ? AND awarded_at IS NOT NULL)",
        user_id, user_id, user_id)
    total, confirmed, awards = rows[0]
    return ReferralProgress(confirmed, max(0, total - confirmed), max(total, confirmed), awards * REFERRAL_MONTHS)


def _today(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() if now is None else now))


async def used_today(user_id: int) -> int:
    rows = await _rows("SELECT n FROM usage WHERE user_id = ? AND day = ?", user_id, _today())
    return rows[0][0] if rows else 0


async def account_usage(user_id: int) -> tuple[float, int, float]:
    """Consistent expiry and UTC-day usage in one query, plus the snapshot timestamp."""
    now = time.time()
    rows = await _rows("SELECT COALESCE((SELECT premium_until FROM users WHERE id = ?), 0), "
                       "COALESCE((SELECT n FROM usage WHERE user_id = ? AND day = ?), 0)",
                       user_id, user_id, _today(now))
    return rows[0][0], rows[0][1], now


async def reserve_check(user_id: int, daily_limit: int, *, unlimited: bool = False) -> bool:
    """Reserve one scan atomically; assess Premium and its UTC-day quota under the same lock."""
    if type(daily_limit) is not int or daily_limit < 0:
        raise ValueError("Invalid daily quota")
    async with _db() as db:
        await db.execute("BEGIN IMMEDIATE")
        now = time.time()
        day = _today(now)
        if not unlimited:
            async with db.execute("SELECT premium_until FROM users WHERE id = ?", (user_id,)) as cur:
                row = await cur.fetchone()
            unlimited = ((row and row[0]) or 0) > now
        if unlimited:
            await db.execute("INSERT INTO usage (user_id, day, n) VALUES (?, ?, 1) "
                             "ON CONFLICT(user_id, day) DO UPDATE SET n = n + 1", (user_id, day))
        else:
            if daily_limit == 0:
                return False
            cur = await db.execute("INSERT INTO usage (user_id, day, n) VALUES (?, ?, 1) "
                                   "ON CONFLICT(user_id, day) DO UPDATE SET n = n + 1 WHERE n < ?",
                                   (user_id, day, daily_limit))
            if cur.rowcount != 1:
                return False
        await db.execute("DELETE FROM usage WHERE day < ?", (day,))
        return True


async def count_usage(user_id: int) -> None:
    await reserve_check(user_id, 0, unlimited=True)


async def add_payment(charge_id: str, user_id: int, stars: int) -> bool:
    """False, если этот платёж уже записан."""
    async with _db() as db:
        cur = await db.execute("INSERT OR IGNORE INTO payments (charge_id, user_id, stars, created) "
                               "VALUES (?, ?, ?, ?)", (charge_id, user_id, stars, time.time()))
        return cur.rowcount == 1


async def last_charge(user_id: int):
    rows = await _rows("SELECT charge_id FROM payments WHERE user_id = ? AND refunded = 0 "
                       "ORDER BY created DESC LIMIT 1", user_id)
    return rows[0][0] if rows else None


async def recent_payments(limit: int = 8) -> list:
    """(rowid, user_id, stars, created, refunded)"""
    return await _rows("SELECT rowid, user_id, stars, created, refunded FROM payments "
                       "ORDER BY created DESC LIMIT ?", limit)


async def payment(rowid: int):
    rows = await _rows("SELECT charge_id, user_id, stars, refunded FROM payments WHERE rowid = ?", rowid)
    return rows[0] if rows else None


async def mark_refunded(rowid: int) -> None:
    async with _db() as db:
        await db.execute("UPDATE payments SET refunded = 1 WHERE rowid = ?", (rowid,))


async def all_user_ids() -> list:
    return [row[0] for row in await _rows("SELECT id FROM users WHERE verified = 1")]


async def stats() -> dict:
    now = time.time()
    one = lambda rows: rows[0][0] or 0
    return {
        "users": one(await _rows("SELECT COUNT(*) FROM users WHERE verified = 1")),
        "premium": one(await _rows("SELECT COUNT(*) FROM users WHERE premium_until > ?", now)),
        "today": one(await _rows("SELECT SUM(n) FROM usage WHERE day = ?", _today())),
        "active": one(await _rows("SELECT COUNT(*) FROM usage WHERE day = ?", _today())),
        "stars": one(await _rows("SELECT SUM(stars) FROM payments WHERE refunded = 0")),
        "stars_month": one(await _rows("SELECT SUM(stars) FROM payments WHERE refunded = 0 AND created > ?",
                                       now - 30 * 86400)),
    }
