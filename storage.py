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
    assert column in ("verified", "lang", "alert_mode")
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
