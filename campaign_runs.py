"""Aggregate delivery journal. A restarted run never resumes or resends."""
import time

import billing
import storage


async def init():
    async with storage._db() as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS campaign_runs (
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, kind TEXT NOT NULL,
            started_at REAL NOT NULL, finished_at REAL, planned INTEGER NOT NULL,
            started INTEGER NOT NULL DEFAULT 0, sent INTEGER NOT NULL DEFAULT 0,
            skipped INTEGER NOT NULL DEFAULT 0, uncertain INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL CHECK(status IN ('running','completed','interrupted')))""")
        # No recipient identifiers or message contents are retained. Even if the process
        # died between API success and commit, that one in-flight outcome is uncertain.
        await db.execute("""UPDATE campaign_runs SET status='interrupted', finished_at=?,
            uncertain=started-sent-skipped WHERE status='running'""", (time.time(),))


async def begin(owner, kind, planned):
    if not billing.is_admin(owner):
        raise PermissionError("Only owner may start a campaign")
    if planned <= 0:
        raise ValueError("Empty audience")
    async with storage._db() as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await (await db.execute("SELECT id FROM campaign_runs WHERE status='running' LIMIT 1")).fetchone()
        if row:
            return None
        cur = await db.execute("""INSERT INTO campaign_runs(owner_id,kind,started_at,planned,status)
            VALUES(?,?,?,?,'running')""", (owner, kind, time.time(), planned))
        return cur.lastrowid


async def started(run_id):
    async with storage._db() as db:
        cur = await db.execute("""UPDATE campaign_runs SET started=started+1
            WHERE id=? AND status='running' AND started<planned AND started=sent+skipped+uncertain""", (run_id,))
        if cur.rowcount != 1:
            raise RuntimeError("Campaign journal is not ready")


async def result(run_id, outcome):
    if outcome not in ("sent", "skipped", "uncertain"):
        raise ValueError("Unknown delivery outcome")
    async with storage._db() as db:
        cur = await db.execute(f"""UPDATE campaign_runs SET {outcome}={outcome}+1
            WHERE id=? AND status='running' AND started=sent+skipped+uncertain+1""", (run_id,))
        if cur.rowcount != 1:
            raise RuntimeError("Campaign journal is not ready")


async def finish(run_id, *, completed):
    async with storage._db() as db:
        await db.execute("""UPDATE campaign_runs SET
            status=CASE WHEN ? AND started=planned AND started=sent+skipped+uncertain
                THEN 'completed' ELSE 'interrupted' END, finished_at=?,
            uncertain=started-sent-skipped WHERE id=? AND status='running'""",
            (int(completed), time.time(), run_id))
        # History is bounded and retains aggregate counters only, never messages or audience.
        await db.execute("""DELETE FROM campaign_runs WHERE status!='running' AND id NOT IN
            (SELECT id FROM campaign_runs WHERE status!='running' ORDER BY id DESC LIMIT 100)""")
        return await (await db.execute("""SELECT status,planned,started,sent,skipped,uncertain
            FROM campaign_runs WHERE id=?""", (run_id,))).fetchone()


async def recent(owner):
    if not billing.is_admin(owner):
        raise PermissionError("Only owner may view campaign history")
    return await storage._rows("""SELECT id,kind,started_at,status,planned,started,sent,skipped,uncertain
        FROM campaign_runs WHERE owner_id=? ORDER BY id DESC LIMIT 10""", owner)
