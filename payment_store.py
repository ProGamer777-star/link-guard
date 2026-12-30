"""Persist invoice quotes, legacy subscription metadata and atomic paid entitlements."""
import secrets
import time

import storage


async def init() -> None:
    """Migration preserves all original users, charges and their refund flags."""
    async with storage._db() as db:
        async with db.execute("PRAGMA table_info(payments)") as cur:
            columns = {row[1] for row in await cur.fetchall()}
        additions = {
            # The old implementation issued only recurring invoices with payload 'premium'.
            "kind": "TEXT NOT NULL DEFAULT 'legacy'", "invoice_payload": "TEXT",
            "first_recurring": "INTEGER", "legacy_expires": "REAL",
            "canceled": "INTEGER NOT NULL DEFAULT 0", "credit_start": "REAL", "credit_end": "REAL",
        }
        for column, declaration in additions.items():
            if column not in columns:
                await db.execute(f"ALTER TABLE payments ADD COLUMN {column} {declaration}")
        await db.execute("CREATE TABLE IF NOT EXISTS premium_invoices "
                         "(payload TEXT PRIMARY KEY, user_id INTEGER NOT NULL, months INTEGER NOT NULL, "
                         "stars INTEGER NOT NULL, created REAL NOT NULL)")
        await db.execute("CREATE TABLE IF NOT EXISTS premium_legacy_approvals "
                         "(user_id INTEGER NOT NULL, stars INTEGER NOT NULL, PRIMARY KEY (user_id, stars))")
        await db.execute("CREATE TABLE IF NOT EXISTS premium_unverified_payments "
                         "(charge_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, currency TEXT NOT NULL, "
                         "stars INTEGER NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL)")
        await db.execute("CREATE INDEX IF NOT EXISTS payments_user_kind ON payments (user_id, kind)")
        await db.execute("CREATE INDEX IF NOT EXISTS payments_invoice ON payments (invoice_payload)")


async def _one(db, sql: str, *args):
    async with db.execute(sql, args) as cur:
        return await cur.fetchone()


async def create_invoice(user_id: int, months: int, stars: int) -> str:
    if months not in (1, 3, 12, 24) or not 1 <= stars <= 10000:
        raise ValueError("Invalid Premium quote")
    payload = "p1:" + secrets.token_urlsafe(24)
    async with storage._db() as db:
        await db.execute("INSERT INTO premium_invoices VALUES (?, ?, ?, ?, ?)",
                         (payload, user_id, months, stars, time.time()))
    return payload


async def invoice(payload: str, *, unpaid_only: bool = False):
    """Return the immutable (owner, calendar months, Stars) quote."""
    if not payload.startswith("p1:"):
        return None
    async with storage._db() as db:
        sql = "SELECT user_id, months, stars FROM premium_invoices WHERE payload = ?"
        if unpaid_only:
            sql += " AND NOT EXISTS (SELECT 1 FROM payments WHERE invoice_payload = premium_invoices.payload)"
        return await _one(db, sql, payload)


async def _expiry(db, user_id: int) -> float:
    row = await _one(db, "SELECT premium_until FROM users WHERE id = ?", user_id)
    return (row and row[0]) or 0


async def _save_expiry(db, user_id: int, expiry: float) -> None:
    await db.execute("INSERT INTO users (id, premium_until) VALUES (?, ?) "
                     "ON CONFLICT(id) DO UPDATE SET premium_until = excluded.premium_until",
                     (user_id, expiry))


async def already_applied(charge_id: str, user_id: int, stars: int) -> bool:
    async with storage._db() as db:
        return bool(await _one(db, "SELECT 1 FROM payments WHERE charge_id = ? AND user_id = ? AND stars = ?",
                               charge_id, user_id, stars))


async def record_unverified(charge_id: str, user_id: int, currency: str, stars: int, payload: str) -> None:
    """Keep an unmatched confirmed receipt available for operator reconciliation, not as revenue."""
    async with storage._db() as db:
        await db.execute("INSERT OR IGNORE INTO premium_unverified_payments "
                         "SELECT ?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM payments WHERE charge_id = ?)",
                         (charge_id, user_id, currency, stars, payload, time.time(), charge_id))


async def accept_prepaid(payload: str, user_id: int, stars: int, charge_id: str):
    """Return the new expiry, or None for a duplicate or invalid payment. No partial grant."""
    if not payload.startswith("p1:") or not charge_id or not 1 <= stars <= 10000:
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        if await _one(db, "SELECT 1 FROM payments WHERE charge_id = ?", charge_id):
            return None
        quote = await _one(db, "SELECT user_id, months, stars FROM premium_invoices WHERE payload = ?", payload)
        if not quote or quote[0] != user_id or quote[2] != stars or quote[1] not in (1, 3, 12, 24):
            return None
        now = time.time()
        start = max(now, await _expiry(db, user_id))
        until = storage.premium_expiry(start, quote[1], "months")
        cur = await db.execute("INSERT OR IGNORE INTO payments "
                               "(charge_id,user_id,stars,created,kind,invoice_payload,credit_start,credit_end) "
                               "VALUES (?,?,?,?,?,?,?,?)",
                               (charge_id, user_id, stars, now, "prepaid", payload, start, until))
        if cur.rowcount != 1:
            return None
        await _save_expiry(db, user_id, until)
        await db.execute("DELETE FROM premium_unverified_payments WHERE charge_id = ?", (charge_id,))
        return until


async def _valid_legacy_price(db, user_id: int, stars: int, current_price: int, *, approved: bool) -> bool:
    if not 1 <= stars <= 10000:
        return False
    if stars == current_price:
        return True
    if await _one(db, "SELECT 1 FROM payments WHERE user_id = ? AND stars = ? AND kind = 'legacy' "
                  "AND refunded = 0 LIMIT 1", user_id, stars):
        return True
    return approved and bool(await _one(db, "SELECT 1 FROM premium_legacy_approvals WHERE user_id = ? AND stars = ?",
                                        user_id, stars))


async def approve_legacy(user_id: int, stars: int, current_price: int) -> bool:
    """Support old invoices/renewals at their known historical amount, and persist approval."""
    async with storage._db() as db:
        if not await _valid_legacy_price(db, user_id, stars, current_price, approved=False):
            return False
        await db.execute("INSERT OR IGNORE INTO premium_legacy_approvals VALUES (?, ?)", (user_id, stars))
        return True


async def accept_legacy(user_id: int, stars: int, charge_id: str, expires_at: float,
                        first_recurring: bool, current_price: int):
    if not charge_id:
        return None
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        if not await _valid_legacy_price(db, user_id, stars, current_price, approved=True):
            return None
        now = time.time()
        current = await _expiry(db, user_id)
        until = max(current, expires_at)
        start = max(now, current)
        end = max(start, until)
        cur = await db.execute("INSERT OR IGNORE INTO payments "
                               "(charge_id,user_id,stars,created,kind,invoice_payload,first_recurring,"
                               "legacy_expires,credit_start,credit_end) VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (charge_id, user_id, stars, now, "legacy", "premium", int(first_recurring),
                                expires_at, start, end))
        if cur.rowcount != 1:
            return None
        await _save_expiry(db, user_id, until)
        await db.execute("DELETE FROM premium_unverified_payments WHERE charge_id = ?", (charge_id,))
        return until


async def legacy_cancel_candidates(user_id: int) -> list[str]:
    async with storage._db() as db:
        # For newly recorded subscriptions Telegram identifies the first payment. Historical rows
        # lacked that flag; the oldest available legacy charges are fallback candidates only.
        async with db.execute("SELECT charge_id FROM payments WHERE user_id = ? AND kind = 'legacy' "
                              "AND refunded = 0 AND canceled = 0 AND (first_recurring = 1 OR first_recurring IS NULL) "
                              "ORDER BY first_recurring DESC, created ASC", (user_id,)) as cur:
            return [row[0] for row in await cur.fetchall()]


async def mark_legacy_canceled(charge_id: str) -> None:
    async with storage._db() as db:
        await db.execute("UPDATE payments SET canceled = 1 WHERE charge_id = ? AND kind = 'legacy'", (charge_id,))


async def is_legacy_charge(charge_id: str) -> bool:
    async with storage._db() as db:
        return bool(await _one(db, "SELECT 1 FROM payments WHERE charge_id = ? AND kind = 'legacy'", charge_id))


async def refund_entitlement(rowid: int) -> tuple[bool, float]:
    """Only after Telegram confirms a refund. Keep unrelated grants and other paid coverage.

    Return (known credited interval, remaining expiry); old rows lack credit provenance and
    must be reviewed manually rather than guessing how much Premium to revoke.
    """
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await _one(db, "SELECT user_id, refunded, credit_start, credit_end FROM payments WHERE rowid = ?", rowid)
        if not row:
            return False, 0
        user_id, refunded, start, end = row
        expiry = await _expiry(db, user_id)
        known = start is not None and end is not None
        if refunded:
            return known, expiry
        if known:
            now = time.time()
            # Absolute coverage from other legacy subscriptions remains valid even when it
            # overlapped a prepaid/granted interval and therefore added no duration.
            floor_row = await _one(db, "SELECT MAX(legacy_expires) FROM payments WHERE user_id = ? "
                                   "AND kind = 'legacy' AND refunded = 0 AND rowid != ?", user_id, rowid)
            floor = (floor_row and floor_row[0]) or 0
            remove = min(max(0, end - max(start, now, floor)), max(0, expiry - now))
            if remove:
                expiry -= remove
                await _save_expiry(db, user_id, expiry)
                # Shift later credits so subsequent refunds still remove only their unconsumed portion.
                await db.execute("UPDATE payments SET credit_start = credit_start - ?, credit_end = credit_end - ? "
                                 "WHERE user_id = ? AND rowid != ? AND refunded = 0 AND credit_start >= ?",
                                 (remove, remove, user_id, rowid, end))
        await db.execute("UPDATE payments SET refunded = 1 WHERE rowid = ?", (rowid,))
        return known, expiry
