"""Persistent, immutable Telegram-ID based delegated roles for the owner's admin panel."""
import secrets
import time

import billing
import storage


def _valid_id(user_id: int) -> bool:
    return type(user_id) is int and 0 < user_id < 2**52


def is_owner(user_id: int) -> bool:
    return _valid_id(user_id) and user_id == billing.ADMIN_ID


async def init() -> None:
    async with storage._db() as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS delegated_admins ("
            "user_id INTEGER PRIMARY KEY, granted_by INTEGER NOT NULL, "
            "granted_at REAL NOT NULL, username_at_grant TEXT, generation TEXT NOT NULL)"
        )


async def _access(db, user_id: int) -> tuple[str, str] | None:
    if is_owner(user_id):
        return "owner", f"owner:{user_id}"
    if not _valid_id(user_id) or not _valid_id(billing.ADMIN_ID):
        return None
    async with db.execute(
        "SELECT generation FROM delegated_admins WHERE user_id = ? AND granted_by = ?",
        (user_id, billing.ADMIN_ID),
    ) as cur:
        row = await cur.fetchone()
    return ("admin", row[0]) if row else None


async def access(user_id: int) -> tuple[str, str] | None:
    """Role and generation. An old pending workflow cannot survive revocation/re-grant."""
    if is_owner(user_id):
        return "owner", f"owner:{user_id}"
    if not _valid_id(user_id) or not _valid_id(billing.ADMIN_ID):
        return None
    async with storage._db() as db:
        return await _access(db, user_id)


async def role(user_id: int) -> str | None:
    current = await access(user_id)
    return current[0] if current else None


async def is_admin(user_id: int) -> bool:
    return await access(user_id) is not None


def _owner_target(actor: int, target: int) -> None:
    if not is_owner(actor):
        raise PermissionError("Only the configured owner may manage roles")
    if not _valid_id(target) or is_owner(target):
        raise ValueError("Invalid target or immutable owner")


async def grant_role(actor: int, target: int, username: str | None = None) -> bool:
    """Grant a confirmed numeric ID; a username is a display snapshot only."""
    _owner_target(actor, target)
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "INSERT INTO delegated_admins "
            "(user_id, granted_by, granted_at, username_at_grant, generation) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET granted_by = excluded.granted_by, "
            "granted_at = excluded.granted_at, username_at_grant = excluded.username_at_grant, "
            "generation = excluded.generation WHERE delegated_admins.granted_by != excluded.granted_by",
            (target, actor, time.time(), storage.normalize_username(username), secrets.token_urlsafe(18)),
        )
        return cur.rowcount == 1


async def revoke_role(actor: int, target: int) -> bool:
    """The owner is configured by ADMIN_ID; no database row can revoke that access."""
    _owner_target(actor, target)
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "DELETE FROM delegated_admins WHERE user_id = ? AND granted_by = ?", (target, actor),
        )
        return cur.rowcount == 1


async def list_roles(actor: int) -> list[tuple[int, str | None, float]]:
    if not is_owner(actor):
        raise PermissionError("Only the configured owner may list roles")
    return await storage._rows(
        "SELECT user_id, username_at_grant, granted_at FROM delegated_admins "
        "WHERE granted_by = ? AND user_id != ? ORDER BY granted_at DESC, user_id",
        actor, actor,
    )


async def grant_premium(actor: int, target: int, amount: int, unit: str, *, generation: str | None = None) -> float:
    """Check role and persist the award in one serialized transaction, not two raceable operations."""
    if not _valid_id(target):
        raise ValueError("Invalid Telegram user ID")
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        current = await _access(db, actor)
        if current is None or (generation is not None and current[1] != generation):
            raise PermissionError("Admin access has been revoked")
        async with db.execute("SELECT premium_until FROM users WHERE id = ?", (target,)) as cur:
            row = await cur.fetchone()
        base = max((row and row[0]) or 0, time.time())
        until = storage.premium_expiry(base, amount, unit)
        await db.execute(
            "INSERT INTO users (id, premium_until) VALUES (?, ?) "
            "ON CONFLICT(id) DO UPDATE SET premium_until = excluded.premium_until",
            (target, until),
        )
        return until
