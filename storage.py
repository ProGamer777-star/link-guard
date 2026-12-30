"""Настройки пользователей и история проверок (SQLite)."""
import os
import time
from contextlib import asynccontextmanager, suppress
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


async def extend_premium(user_id: int, days: float) -> float:
    until = max(await premium_until(user_id), time.time()) + days * 86400
    await save_user(user_id, "premium_until", until)
    return until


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
