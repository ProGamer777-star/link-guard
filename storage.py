"""Настройки пользователей и история проверок (SQLite)."""
import calendar
import math
import os
import re
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite

# С Railway Volume данные переживают редеплой
DB_PATH = Path(os.getenv("RAILWAY_VOLUME_MOUNT_PATH") or ".") / "linkguard.db"
HISTORY_LIMIT = 100  # записей на пользователя


@asynccontextmanager
async def _db():
    async with aiosqlite.connect(DB_PATH) as db:
        yield db
        await db.commit()


async def init() -> None:
    async with _db() as db:
        await db.execute("CREATE TABLE IF NOT EXISTS users "
                         "(id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0, lang TEXT)")
        with suppress(aiosqlite.OperationalError):  # колонка уже есть
            await db.execute("ALTER TABLE users ADD COLUMN alert_mode TEXT")
        for column in ("premium_until REAL", "ref_count INTEGER"):
            with suppress(aiosqlite.OperationalError):
                await db.execute(f"ALTER TABLE users ADD COLUMN {column}")
        # Only identities reported by real private Telegram updates are stored here.
        await db.execute("CREATE TABLE IF NOT EXISTS user_identities "
                         "(user_id INTEGER PRIMARY KEY, username TEXT UNIQUE)")
        await db.execute("CREATE TABLE IF NOT EXISTS usage "
                         "(user_id INTEGER, day TEXT, n INTEGER, PRIMARY KEY (user_id, day))")
        await db.execute("CREATE TABLE IF NOT EXISTS payments "
                         "(charge_id TEXT PRIMARY KEY, user_id INTEGER, stars INTEGER, "
                         "created REAL, refunded INTEGER NOT NULL DEFAULT 0)")
        await db.execute("CREATE TABLE IF NOT EXISTS checks "
                         "(id INTEGER PRIMARY KEY, user_id INTEGER, target TEXT, verdict TEXT, created REAL)")
        await db.execute("CREATE INDEX IF NOT EXISTS checks_user ON checks (user_id, id)")


async def _user_field(user_id: int, column: str):
    async with _db() as db:
        async with db.execute(f"SELECT {column} FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    return row and row[0]


async def get_user(user_id: int) -> tuple:
    return bool(await _user_field(user_id, "verified")), await _user_field(user_id, "lang")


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


async def user_id_by_username(username: str) -> int | None:
    name = normalize_username(username)
    if name is None:
        return None
    rows = await _rows("SELECT user_id FROM user_identities WHERE username = ?", name)
    return rows[0][0] if rows else None


async def add_check(user_id: int, target: str, verdict: str) -> None:
    async with _db() as db:
        await db.execute("INSERT INTO checks (user_id, target, verdict, created) VALUES (?, ?, ?, ?)",
                         (user_id, target[:100], verdict, time.time()))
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
    count = await _user_field(user_id, "ref_count") or 0
    if count >= limit:
        return False
    await save_user(user_id, "ref_count", count + 1)
    return True


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


async def used_today(user_id: int) -> int:
    rows = await _rows("SELECT n FROM usage WHERE user_id = ? AND day = ?", user_id, _today())
    return rows[0][0] if rows else 0


async def count_usage(user_id: int) -> None:
    async with _db() as db:
        await db.execute("INSERT INTO usage (user_id, day, n) VALUES (?, ?, 1) "
                         "ON CONFLICT(user_id, day) DO UPDATE SET n = n + 1", (user_id, _today()))
        await db.execute("DELETE FROM usage WHERE day < ?", (_today(),))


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
