"""Read-only administrative views. Aggregate views return no account identifiers.

Explicit owner-only team and payment details expose the existing account references
needed for management, never raw receipts, generation tokens or message contents.
"""
import math
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path, PurePosixPath

import aiosqlite

import admin_roles
import consent
import reviews
import storage
import support_tickets


@dataclass(frozen=True)
class BasicOverview:
    day_utc: str
    verified_users: int
    active_premium: int
    checks_today: int
    active_today: int


@dataclass(frozen=True)
class OwnerOverview:
    basic: BasicOverview
    captured_at: float
    confirmed_referrals: int
    awarded_rewards: int
    awarded_months: int
    pending_rewards: int
    active_delegates: int
    open_support_tickets: int
    campaign_recipients: int
    reviews_total: int
    reviews_verified: int
    reviews_verified_average: float | None
    review_texts_pending: int
    stars_month: int
    stars_total: int


# Shared by both views. The delegate query intentionally does not touch payments, support,
# reviews, referral or campaign tables; it only receives these four aggregate counts.
_BASIC_CTE = """
WITH user_counts AS (
    SELECT COUNT(CASE WHEN verified = 1 THEN 1 END) AS verified_users,
           COUNT(CASE WHEN premium_until > :now THEN 1 END) AS active_premium
    FROM users
),
usage_counts AS (
    SELECT COALESCE(SUM(n), 0) AS checks_today,
           COUNT(CASE WHEN n > 0 THEN 1 END) AS active_today
    FROM usage WHERE day = :day
)
"""
_BASIC_SELECT = """
    SELECT u.verified_users, u.active_premium, d.checks_today, d.active_today
    FROM user_counts u CROSS JOIN usage_counts d
"""


def _query_time() -> tuple[float, str]:
    now = time.time()
    return now, storage._today(now)


async def basic(actor: int) -> BasicOverview:
    """Only active admins can read the basic, non-sensitive count snapshot."""
    if not await admin_roles.is_admin(actor):
        raise PermissionError("Admin access required")
    now, day = _query_time()
    async with storage._db() as db:
        async with db.execute(_BASIC_CTE + _BASIC_SELECT, {"now": now, "day": day}) as cur:
            row = await cur.fetchone()
    if not await admin_roles.is_admin(actor):
        raise PermissionError("Admin access revoked")
    return BasicOverview(day, *row)


# The live badge predicate comes from the same reviews module as the public review list.
# Correlation by user_id avoids counting one reviewer more than once for multiple receipts.
_OWNER_SQL = _BASIC_CTE + f""",
review_flags AS (
    SELECT r.rating, r.text_state,
           EXISTS(SELECT 1 FROM payments p WHERE p.user_id = r.user_id AND {reviews._PAID_WHERE}) AS paid
    FROM premium_reviews r
),
review_counts AS (
    SELECT COUNT(*) AS total,
           COALESCE(SUM(paid), 0) AS verified,
           AVG(CASE WHEN paid THEN rating END) AS verified_average,
           COUNT(CASE WHEN text_state = 'pending' THEN 1 END) AS pending
    FROM review_flags
),
referral_rewards AS (
    SELECT COUNT(CASE WHEN awarded_at IS NOT NULL AND awarded_until IS NOT NULL THEN 1 END) AS awarded,
           COUNT(CASE WHEN awarded_at IS NULL THEN 1 END) AS pending
    FROM referral_milestones
),
financial_counts AS (
    SELECT COALESCE(SUM(CASE WHEN created > :rolling_month THEN stars ELSE 0 END), 0) AS month,
           COALESCE(SUM(stars), 0) AS total
    FROM payments WHERE refunded = 0
)
SELECT u.verified_users, u.active_premium, d.checks_today, d.active_today,
       (SELECT COUNT(*) FROM referral_edges WHERE confirmed_at IS NOT NULL),
       r.awarded, r.pending,
       (SELECT COUNT(*) FROM delegated_admins WHERE granted_by = :owner AND user_id != :owner
        AND user_id>0 AND user_id<{2**52}),
       (SELECT COUNT(*) FROM support_tickets WHERE status = 'open'),
       (SELECT COUNT(*) FROM campaign_subscribers c JOIN users v ON v.id = c.user_id
        JOIN legal_decisions ld ON ld.user_id=v.id AND ld.version=:legal_version AND ld.accepted=1
        WHERE c.opted_in = 1 AND v.verified = 1),
       rv.total, rv.verified, rv.verified_average, rv.pending,
       f.month, f.total
FROM user_counts u CROSS JOIN usage_counts d CROSS JOIN referral_rewards r
     CROSS JOIN review_counts rv CROSS JOIN financial_counts f
"""


async def owner(actor: int) -> OwnerOverview:
    """One statement, one consistent snapshot; the configured owner alone can call it."""
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    now, day = _query_time()
    params = {"now": now, "day": day, "owner": actor, "rolling_month": now - 30 * 86400, "legal_version": consent.legal.VERSION}
    async with storage._db() as db:
        async with db.execute(_OWNER_SQL, params) as cur:
            row = await cur.fetchone()
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    confirmed, awarded, pending, delegates, tickets, campaign, total, verified, average, review_pending, month, stars = row[4:]
    return OwnerOverview(
        basic=BasicOverview(day, *row[:4]), captured_at=now,
        confirmed_referrals=confirmed, awarded_rewards=awarded,
        awarded_months=awarded * storage.REFERRAL_MONTHS, pending_rewards=pending,
        active_delegates=delegates, open_support_tickets=tickets, campaign_recipients=campaign,
        reviews_total=total, reviews_verified=verified, reviews_verified_average=average,
        review_texts_pending=review_pending, stars_month=month, stars_total=stars,
    )


@dataclass(frozen=True)
class OwnerInbox:
    captured_at: float
    open_tickets: int
    unanswered: int
    unanswered_over_day: int
    failed_last_reply: int
    pending_reviews: int


async def inbox(actor: int) -> OwnerInbox:
    """Summarize work waiting for the owner without fetching any message or identity."""
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    now = time.time()
    # Use the same waiting clock as the support list, including pending follow-ups.
    # A recorded reply may fail delivery, tracked separately from the reply queue.
    sql = f"""
        WITH queue AS (
            SELECT ({support_tickets.WAITING_SINCE_SQL}) AS waiting_since,
                   (SELECT r.delivery_state FROM support_replies r
                    WHERE r.ticket_id=t.id ORDER BY r.id DESC LIMIT 1) AS last_state
            FROM support_tickets t WHERE t.status='open'
        )
        SELECT COUNT(*),
               COUNT(waiting_since),
               COUNT(CASE WHEN waiting_since<=? THEN 1 END),
               COUNT(CASE WHEN last_state='failed' THEN 1 END),
               (SELECT COUNT(*) FROM premium_reviews WHERE text_state='pending')
        FROM queue
    """
    async with storage._db() as db:
        async with db.execute(sql, (now - 86400,)) as cur:
            row = await cur.fetchone()
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    return OwnerInbox(now, *row)


def format_inbox(snapshot: OwnerInbox) -> str:
    n = _number
    captured = datetime.fromtimestamp(snapshot.captured_at, timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    lines = ["<b>Очередь владельца</b>", captured, ""]
    if not (snapshot.unanswered or snapshot.failed_last_reply or snapshot.pending_reviews):
        lines.extend(["Новых задач нет.", ""])
    lines.extend(["<b>Поддержка</b>", f"Ждут ответа: <b>{n(snapshot.unanswered)}</b>",
                  f"Из них ждут сутки или дольше: <b>{n(snapshot.unanswered_over_day)}</b>",
                  f"Всего открыто: {n(snapshot.open_tickets)}"])
    if snapshot.failed_last_reply:
        lines.append(f"Не доставлен последний ответ: <b>{n(snapshot.failed_last_reply)}</b>")
    lines.extend(["", "<b>Отзывы о Premium</b>", f"Текстов на модерации: <b>{n(snapshot.pending_reviews)}</b>"])
    return "\n".join(lines)


@dataclass(frozen=True)
class DayOverview:
    day_utc: str
    checks: int | None
    active_users: int | None
    purchases: int | None
    stars: int | None


@dataclass(frozen=True)
class OwnerWeek:
    captured_at: float
    days: tuple[DayOverview, ...]


_WEEK_PAYMENT_STEP = 1000
_WEEK_PAYMENT_BUDGET = 5_000_000


async def last_week(actor: int) -> OwnerWeek:
    """Seven UTC calendar days, including today; never reconstruct erased counters."""
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    now = time.time()
    today = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=6)
    days = [(first + timedelta(days=i)).date().isoformat() for i in range(7)]
    async with storage._db() as db:
        await db.execute("BEGIN")
        async with db.execute("""
            SELECT day, COALESCE(SUM(n), 0), COUNT(CASE WHEN n>0 THEN 1 END)
            FROM usage WHERE day>=? AND day<=? GROUP BY day
        """, (days[0], days[-1])) as cur:
            usage = {row[0]: (row[1], row[2]) for row in await cur.fetchall()}
        # Usage is a quota reservation counter. Previous dates are removed when
        # the next day records a check; retained user histories can also be erased,
        # so they cannot restore the missing historical totals.
        # Payments have no timestamp index. Bound SQLite work and do not display
        # a partial or guessed total if the complete query does not fit the budget.
        remaining = _WEEK_PAYMENT_BUDGET

        def progress():
            nonlocal remaining
            remaining -= _WEEK_PAYMENT_STEP
            return remaining <= 0

        payments = {}
        complete = True
        await db.set_progress_handler(progress, _WEEK_PAYMENT_STEP)
        try:
            async with db.execute(f"""
                SELECT CAST((p.created-:first)/86400 AS INTEGER) AS day_no,
                       COUNT(*), SUM(p.stars)
                FROM payments p
                WHERE p.created>=:first AND p.created<=:now AND {reviews._PAID_WHERE}
                GROUP BY day_no
            """, {"first": first.timestamp(), "now": now}) as cur:
                payments = {row[0]: (row[1], row[2]) for row in await cur.fetchall()}
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT or remaining > 0:
                raise
            complete = False
        finally:
            await db.set_progress_handler(None, 0)
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    return OwnerWeek(now, tuple(
        DayOverview(day, *usage.get(day, (0, 0) if day == days[-1] else (None, None)),
                    *(payments.get(i, (0, 0)) if complete else (None, None)))
        for i, day in enumerate(days)
    ))


def format_week(snapshot: OwnerWeek) -> str:
    n = _number
    captured = datetime.fromtimestamp(snapshot.captured_at, timezone.utc).strftime("%d.%m.%Y %H:%M UTC")

    def cell(value):
        return "—" if value is None else n(value)

    lines = ["<b>Последние 7 дней</b>", captured, "",
             "<b>Дата · проверки / люди · платежи / ⭐</b>"]
    for row in snapshot.days:
        label = f"{row.day_utc[8:10]}.{row.day_utc[5:7]}"
        lines.append(f"{label} · {cell(row.checks)} / {cell(row.active_users)} · "
                     f"{cell(row.purchases)} / {cell(row.stars)}")
    if all(row.purchases is not None and row.stars is not None for row in snapshot.days):
        lines.append(f"\nПлатежей за период: <b>{n(sum(row.purchases for row in snapshot.days))}</b> · "
                     f"<b>{n(sum(row.stars for row in snapshot.days))}</b> ⭐")
    lines.extend(["", "Проверки — учтённые запросы (лимит); люди — разные пользователи с таким запросом.",
                  "Счётчики старых дней очищаются автоматически. «—» в статистике проверок: данных нет, а не 0.",
                  "Платежи — записанные оплаты Premium без возврата на сейчас (включая старые подписки); "
                  "дата записи в боте. Сегодня — неполный день."])
    if any(row.purchases is None for row in snapshot.days):
        lines.append("Платежи: нет полного среза в пределах безопасного лимита; «—» не заменяет ноль.")
    return "\n".join(lines)


@dataclass(frozen=True)
class UploadStatus:
    enabled: bool
    busy: bool
    configured_max_bytes: int
    disk_budget_bytes: int
    available_limit_bytes: int
    disk_free_bytes: int | None


@dataclass(frozen=True)
class ServiceStatus:
    captured_at: float
    db_readable: bool
    process_rss: int | None
    process_peak_rss: int | None
    cgroup_memory: int | None
    cgroup_limit: int | None
    legal_version: str
    chat_file_limit: int
    web_file_limit: int | None
    web_hash_limit: int | None
    archive_limit: int
    large_archive_limit: int
    upload: UploadStatus | None


_upload_provider: tuple[Callable[[], dict], ...] | None = None


def register_upload_status(provider: Callable[[], dict]) -> Callable[[], None]:
    """Report a running Mini App's aggregate numbers only; no upload objects or paths."""
    global _upload_provider
    registration = (provider,)
    _upload_provider = registration

    def unregister():
        global _upload_provider
        if _upload_provider is registration:
            _upload_provider = None

    return unregister


def _bytes_value(value):
    return type(value) is int and 0 <= value < 1 << 63


def _upload_status():
    registration = _upload_provider
    if registration is None:
        return None
    try:
        raw = registration[0]()
        if type(raw) is not dict:
            return None
        enabled, busy = raw["enabled"], raw["busy"]
        caps = (raw["configured_max_bytes"], raw["disk_budget_bytes"], raw["available_limit_bytes"])
        free = raw["disk_free_bytes"]
        if (type(enabled) is not bool or type(busy) is not bool
                or not all(_bytes_value(value) for value in caps)
                or caps[2] > min(caps[0], caps[1])
                or (not enabled and (busy or caps[2] != 0))
                or (free is not None and not _bytes_value(free))):
            return None
        return UploadStatus(enabled, busy, *caps, free)
    except Exception:
        # Diagnostics must not reveal provider failures or internal filesystem paths.
        return None


def _read_kernel(path: Path) -> str | None:
    try:
        with path.open(encoding="utf-8") as file:
            value = file.read(65537)
        return value if len(value) <= 65536 else None
    except (OSError, UnicodeError):
        return None


def _process_memory(proc: Path = Path("/proc")) -> tuple[int | None, int | None]:
    fields = {}
    content = _read_kernel(proc / "self/status")
    for line in (content or "").splitlines():
        match = re.fullmatch(r"(VmRSS|VmHWM):\s*([0-9]{1,16})\s+kB\s*", line)
        if match:
            fields[match[1]] = int(match[2]) * 1024
    return fields.get("VmRSS"), fields.get("VmHWM")


def _unescape_mount(value: str) -> str:
    # mountinfo encodes space, tab, LF and backslash as octal sequences.
    return re.sub(r"\\(040|011|012|134)", lambda m: chr(int(m[1], 8)), value)


def _kernel_path(raw: str) -> PurePosixPath | None:
    path = PurePosixPath(raw)
    return path if path.is_absolute() and ".." not in path.parts else None


def _read_size(path: Path, *, v1_limit: bool = False) -> int | None:
    value = (_read_kernel(path) or "").strip()
    if not re.fullmatch(r"[0-9]{1,19}", value):
        return None
    size = int(value)
    # v1 uses a huge page-aligned LONG_MAX sentinel when no limit is set.
    # Do not advertise one of these sentinel values as available container RAM.
    if not _bytes_value(size) or (v1_limit and size >= 1 << 60):
        return None
    return size


def _cgroup_memory(proc: Path = Path("/proc")) -> tuple[int | None, int | None]:
    """Resolve this process's memory cgroup against visible kernel mountinfo.

    The minimum finite visible ancestor limit is useful, but a namespace may hide
    an even tighter parent; it is not a guaranteed hosting-plan quota.
    """
    membership = _read_kernel(proc / "self/cgroup")
    mountinfo = _read_kernel(proc / "self/mountinfo")
    if membership is None or mountinfo is None:
        return None, None
    memberships = {}
    for line in membership.splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3:
            continue
        hierarchy, controllers, group = fields
        kind = "cgroup2" if hierarchy == "0" and not controllers else (
            "cgroup" if "memory" in controllers.split(",") else None)
        if kind and (path := _kernel_path(group)) is not None:
            memberships[kind] = path

    # A hybrid mount can expose a v2 hierarchy without the memory controller;
    # fall back to v1 only when no v2 memory reading is available.
    for kind in ("cgroup2", "cgroup"):
        group = memberships.get(kind)
        if group is None:
            continue
        visible_limits = []
        usage = None
        for line in mountinfo.splitlines():
            left, separator, right = line.partition(" - ")
            if not separator:
                continue
            fields, filesystem = left.split(), right.split()
            if len(fields) < 6 or len(filesystem) < 3 or filesystem[0] != kind:
                continue
            if kind == "cgroup" and "memory" not in filesystem[2].split(","):
                continue
            root = _kernel_path(_unescape_mount(fields[3]))
            mount = _kernel_path(_unescape_mount(fields[4]))
            if root is None or mount is None or not group.is_relative_to(root):
                continue
            mountpoint = Path(mount)
            group_dir = mountpoint / group.relative_to(root)
            if kind == "cgroup2":
                usage_name, limit_name = "memory.current", "memory.max"
            else:
                usage_name, limit_name = "memory.usage_in_bytes", "memory.limit_in_bytes"
            if usage is None:
                usage = _read_size(group_dir / usage_name)
            current = group_dir
            while current.is_relative_to(mountpoint):
                candidate = _read_size(current / limit_name, v1_limit=kind == "cgroup")
                if candidate is not None:
                    visible_limits.append(candidate)
                if current == mountpoint:
                    break
                current = current.parent
        if usage is not None or visible_limits:
            return usage, min(visible_limits) if visible_limits else None
    return None, None


async def _is_db_readable() -> bool:
    # Open only the existing SQLite file, with query_only and a short lock wait.
    # Missing files stay missing. Do not exercise writes or a full integrity scan.
    try:
        uri = Path(storage.DB_PATH).resolve().as_uri() + "?mode=ro"
        async with aiosqlite.connect(uri, uri=True, timeout=0.5) as db:
            await db.execute("PRAGMA query_only=ON")
            async with db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='users' LIMIT 1") as cur:
                return await cur.fetchone() is not None
    except (sqlite3.Error, OSError, ValueError):
        return False


async def service(actor: int) -> ServiceStatus:
    """Owner-only local snapshot; no remote requests, secrets or user data."""
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    # These are the actual configured code limits, not inferred Telegram or hosting quotas.
    import archive_scan
    import checker
    import large_archive

    try:
        import miniapp
        web_limit, hash_limit = miniapp.FILE_UPLOAD_LIMIT, miniapp.HASH_FILE_LIMIT
    except ImportError:
        web_limit = hash_limit = None
    captured = time.time()
    rss, peak = _process_memory()
    group_usage, group_limit = _cgroup_memory()
    readable = await _is_db_readable()
    status = _upload_status()
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    return ServiceStatus(captured, readable, rss, peak, group_usage, group_limit, consent.legal.VERSION,
                         checker.MAX_DOWNLOAD, web_limit, hash_limit, archive_scan.MAX_EXPANDED,
                         large_archive.MAX_EXPANDED, status)


def _size_text(value: int | None) -> str:
    if value is None:
        return "н/д"
    if value < 1024:
        return f"{value} B"
    divisor, unit = ((1024**3, "GiB") if value >= 1024**3 else
                     (1024**2, "MiB") if value >= 1024**2 else (1024, "KiB"))
    return f"{value/divisor:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " " + unit


def format_service(snapshot: ServiceStatus) -> str:
    size = _size_text

    def cap(value):
        return "н/д" if value is None else "до " + size(value)

    captured = datetime.fromtimestamp(snapshot.captured_at, timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    lines = ["<b>Состояние сервиса</b>", captured, "",
             "<b>Система</b>",
             "SQLite (чтение схемы): " + ("доступно" if snapshot.db_readable else "недоступно"),
             f"Память процесса сейчас (RSS): <b>{size(snapshot.process_rss)}</b>",
             f"Пик RSS с запуска процесса: {size(snapshot.process_peak_rss)}",
             f"Память группы cgroup: {size(snapshot.cgroup_memory)}",
             f"Наименьший видимый лимит cgroup: <b>{size(snapshot.cgroup_limit)}</b>",
             "", "<b>Лимиты анализа файлов</b>",
             f"Содержимое в чате: {cap(snapshot.chat_file_limit)}",
             f"Mini App, обычный анализ: {cap(snapshot.web_file_limit)}",
             f"Mini App, только SHA-256: {cap(snapshot.web_hash_limit)}",
             f"Распакованные данные (обычный / потоковый анализ): {size(snapshot.archive_limit)} / {size(snapshot.large_archive_limit)}",
             "", "<b>Большие файлы в Mini App</b>"]
    upload = snapshot.upload
    if upload is None:
        lines.append("Состояние загрузчика недоступно.")
    else:
        state = "выключен" if not upload.enabled else "занят" if upload.busy else "свободен"
        lines.extend([f"Слот анализа: <b>{state}</b>",
                      f"Настроенный предел файла: {size(upload.configured_max_bytes)}",
                      f"Бюджет временных файлов: {size(upload.disk_budget_bytes)}",
                      f"Свободно на файловой системе загрузчика: {size(upload.disk_free_bytes)}"])
        label = "Номинальный предел при занятости" if upload.busy and upload.enabled else "Текущий доступный предел"
        lines.append(f"{label}: <b>{size(upload.available_limit_bytes)}</b>")
    lines.extend(["", f"Версия документов: {escape(snapshot.legal_version)}",
                  "«н/д» — измерение недоступно (не ноль). Память и диск — локальные показания, "
                  "не тариф Railway. Лимит cgroup может быть общим, внешние сервисы и запись SQLite не проверяются."])
    return "\n".join(lines)


PAYMENT_PAGE_SIZE = 6
PAYMENT_FILTERS = {
    "a": "Все записи",
    "c": "Учтённые",
    "r": "Возвраты",
    "u": "Не сопоставлены",
}
_PAYMENT_QUERY_STEP = 1000
_PAYMENT_QUERY_BUDGET = 5_000_000
_CONFIRMED_PAYMENT = f"({reviews._PAID_WHERE} AND typeof(p.stars)='integer')"
_PAYMENT_STATE = f"CASE WHEN p.refunded=1 THEN 'refunded' WHEN {_CONFIRMED_PAYMENT} THEN 'confirmed' ELSE 'unknown' END"
_PAYMENT_STATE_NAMES = {
    "confirmed": "Оплата учтена",
    "refunded": "Возврат записан",
    "unknown": "Неясная запись",
    "unmatched": "Не сопоставлено",
}


@dataclass(frozen=True)
class PaymentEntry:
    record_id: int
    created: float | None
    stars: int | None
    state: str
    xtr: bool


@dataclass(frozen=True)
class PaymentPage:
    mode: str
    direction: str
    anchor: int
    entries: tuple[PaymentEntry, ...]
    newer: int | None
    older: int | None
    complete: bool = True


@dataclass(frozen=True)
class PaymentDetail:
    entry: PaymentEntry
    account_id: int | None
    kind: str | None
    known_interval: bool


def _positive_id(value):
    return type(value) is int and 0 < value < 2**63


def _known_timestamp(value):
    return float(value) if type(value) in (float, int) and math.isfinite(value) else None


def _entry(raw) -> PaymentEntry:
    record_id, created, stars, state, xtr = raw
    amount = stars if xtr and type(stars) is int and stars >= 0 else None
    return PaymentEntry(record_id, _known_timestamp(created), amount, state, bool(xtr))


async def payment_history(actor: int, mode: str = "a", direction: str = "f", anchor: int = 0) -> PaymentPage:
    """Owner-only, cursor pagination by record insertion order, not user or charge ID."""
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    if mode not in PAYMENT_FILTERS or not (
            (direction == "f" and type(anchor) is int and anchor == 0)
            or (direction in ("n", "o") and _positive_id(anchor))):
        raise ValueError("Invalid payment page")

    if mode == "u":
        # Separate journal: these receipts have not been matched to a Premium plan.
        # Other currencies' minor-unit values must never be shown as Stars.
        fields = "p.rowid,p.created,p.stars,'unmatched',p.currency='XTR'"
        table = "premium_unverified_payments p"
        base = "p.rowid>0"
    else:
        fields = f"p.rowid,p.created,p.stars,{_PAYMENT_STATE},1"
        table = "payments p"
        base = "p.rowid>0"
        if mode == "c":
            base += f" AND {_CONFIRMED_PAYMENT}"
        elif mode == "r":
            base += " AND p.refunded=1"
    before = direction == "n"  # fetch nearest newer records, then reverse for display
    seek = " AND p.rowid>?" if before else " AND p.rowid<?" if direction == "o" else ""
    params = (anchor,) if seek else ()
    order = "ASC" if before else "DESC"
    entries = ()
    newer = older = None
    complete = True
    async with storage._db() as db:
        await db.execute("BEGIN")
        # No COUNT(*) or deep OFFSET, and sparse-filter scans have a work budget.
        # The rowid order is backed by SQLite's table B-tree.
        remaining = _PAYMENT_QUERY_BUDGET

        def progress():
            nonlocal remaining
            remaining -= _PAYMENT_QUERY_STEP
            return remaining <= 0

        await db.set_progress_handler(progress, _PAYMENT_QUERY_STEP)
        try:
            async with db.execute(f"SELECT {fields} FROM {table} WHERE {base}{seek} "
                                  f"ORDER BY p.rowid {order} LIMIT ?",
                                  (*params, PAYMENT_PAGE_SIZE + 1)) as cur:
                rows = await cur.fetchall()
            more = len(rows) > PAYMENT_PAGE_SIZE
            page_rows = rows[:PAYMENT_PAGE_SIZE]
            if before:
                page_rows.reverse()
            entries = tuple(_entry(row) for row in page_rows)
            if entries:
                first, last = entries[0].record_id, entries[-1].record_id
                if before:
                    newer = first if more else None
                    async with db.execute(f"SELECT 1 FROM {table} WHERE {base} AND p.rowid<? LIMIT 1",
                                          (last,)) as cur:
                        older = last if await cur.fetchone() is not None else None
                else:
                    older = last if more else None
                    if direction == "o":
                        async with db.execute(f"SELECT 1 FROM {table} WHERE {base} AND p.rowid>? LIMIT 1",
                                              (first,)) as cur:
                            newer = first if await cur.fetchone() is not None else None
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT or remaining > 0:
                raise
            entries, newer, older, complete = (), None, None, False
        finally:
            await db.set_progress_handler(None, 0)
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    return PaymentPage(mode, direction, anchor, entries, newer, older, complete)


async def payment_detail(actor: int, record_id: int) -> PaymentDetail | None:
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    if not _positive_id(record_id):
        raise ValueError("Invalid payment record")
    async with storage._db() as db:
        # Owner previously saw Telegram user IDs in the full list. Retain the
        # exact account reference only in this explicit, individual detail.
        async with db.execute(f"SELECT p.rowid,p.created,p.stars,{_PAYMENT_STATE},1,"
                              "p.user_id,p.kind,p.credit_start,p.credit_end FROM payments p WHERE p.rowid=?",
                              (record_id,)) as cur:
            row = await cur.fetchone()
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    if row is None:
        return None
    account = row[5] if type(row[5]) is int and 0 < row[5] < 2**52 else None
    kind = row[6] if row[6] in ("prepaid", "legacy") else None
    start, end = _known_timestamp(row[7]), _known_timestamp(row[8])
    return PaymentDetail(_entry(row[:5]), account, kind, start is not None and end is not None and end >= start)


def _utc_stamp(created: float | None) -> str:
    if created is not None:
        try:
            return datetime.fromtimestamp(created, timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")
        except (ValueError, OverflowError, OSError):
            pass
    return "Дата неизвестна"


def _payment_amount(entry: PaymentEntry) -> str:
    if not entry.xtr:
        return "Не XTR · сумма не показана"
    return "Сумма неизвестна" if entry.stars is None else _number(entry.stars) + " ⭐"


def format_payment_history(page: PaymentPage) -> str:
    n = _number
    lines = [f"<b>История оплат · {PAYMENT_FILTERS[page.mode]}</b>",
             "Порядок внесения в журнал: новые записи сверху. Даты в UTC.", ""]
    if not page.complete:
        lines.append("Не удалось получить полный срез в безопасном лимите. Попробуй начало журнала или другой фильтр.")
    elif not page.entries:
        lines.append("На этой странице записей нет.")
    else:
        for entry in page.entries:
            prefix = "Н" if page.mode == "u" else ""
            lines.extend([f"<b>#{prefix}{entry.record_id} · {_payment_amount(entry)}</b> · {_PAYMENT_STATE_NAMES[entry.state]}",
                          _utc_stamp(entry.created), ""])
        lines.append(f"Показано записей: {n(len(page.entries))}.")
    if page.mode == "u":
        lines.extend(["", "Входящие квитанции, не сопоставленные с оплатой Premium. "
                      "Не входят в учтённую выручку. Здесь нет действий возврата."])
    else:
        lines.extend(["", "Основной журнал. Несопоставленные квитанции вынесены в отдельный фильтр."])
    return "\n".join(lines)


def format_payment_detail(detail: PaymentDetail) -> str:
    entry = detail.entry
    account = f"<code>{detail.account_id}</code>" if detail.account_id is not None else "не указан"
    kind = {"prepaid": "Разовая оплата", "legacy": "Старая подписка"}.get(detail.kind, "Неизвестен")
    lines = [f"<b>Платёж #{entry.record_id}</b>", _utc_stamp(entry.created), "",
             f"Сумма: <b>{_payment_amount(entry)}</b>",
             f"Состояние: {_PAYMENT_STATE_NAMES[entry.state]}",
             f"Тип: {kind}", f"Telegram ID: {account}",
             "Учтённый интервал Premium: " + ("сохранён" if detail.known_interval else "нет точных сведений")]
    if entry.state == "confirmed" and detail.account_id is not None:
        lines.extend(["", "Возврат потребует отдельного подтверждения."])
    return "\n".join(lines)


TEAM_PAGE_SIZE = 6
_TEAM_QUERY_STEP = 1000
_TEAM_QUERY_BUDGET = 5_000_000


@dataclass(frozen=True)
class TeamEntry:
    user_id: int
    username_at_grant: str | None
    granted_at: float | None


@dataclass(frozen=True)
class TeamPage:
    entries: tuple[TeamEntry, ...]
    previous: int | None
    following: int | None
    complete: bool = True


def _team_cursor(value):
    return type(value) is int and 0 < value < 2**52


async def team_page(actor: int, direction: str = "f", anchor: int = 0) -> TeamPage:
    """Owner-only active delegation list, using immutable Telegram IDs as cursors.

    No generation tokens, current identity lookups or personal/payment data.
    """
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    if not ((direction == "f" and type(anchor) is int and anchor == 0)
            or (direction in ("n", "p") and _team_cursor(anchor))):
        raise ValueError("Invalid team cursor")
    # Same owner/ID eligibility as admin_roles.access; user_id is the integer PK.
    base = "granted_by=? AND user_id!=? AND user_id>0 AND user_id<?"
    params = (actor, actor, 2**52)
    backwards = direction == "p"
    seek = " AND user_id<?" if backwards else " AND user_id>?" if direction == "n" else ""
    seek_params = (anchor,) if seek else ()
    order = "DESC" if backwards else "ASC"
    entries = ()
    previous = following = None
    complete = True
    async with storage._db() as db:
        await db.execute("BEGIN")
        remaining = _TEAM_QUERY_BUDGET

        def progress():
            nonlocal remaining
            remaining -= _TEAM_QUERY_STEP
            return remaining <= 0

        await db.set_progress_handler(progress, _TEAM_QUERY_STEP)
        try:
            async with db.execute("SELECT user_id,username_at_grant,granted_at FROM delegated_admins "
                                  f"WHERE {base}{seek} ORDER BY user_id {order} LIMIT ?",
                                  (*params, *seek_params, TEAM_PAGE_SIZE + 1)) as cur:
                rows = await cur.fetchall()
            more = len(rows) > TEAM_PAGE_SIZE
            page_rows = rows[:TEAM_PAGE_SIZE]
            if backwards:
                page_rows.reverse()
            entries = tuple(TeamEntry(user_id, storage.normalize_username(username) if isinstance(username, str) else None,
                                      _known_timestamp(granted_at))
                            for user_id, username, granted_at in page_rows)
            if entries:
                first, last = entries[0].user_id, entries[-1].user_id
                if backwards:
                    previous = first if more else None
                    async with db.execute(f"SELECT 1 FROM delegated_admins WHERE {base} AND user_id>? LIMIT 1",
                                          (*params, last)) as cur:
                        following = last if await cur.fetchone() is not None else None
                else:
                    following = last if more else None
                    if direction == "n":
                        async with db.execute(f"SELECT 1 FROM delegated_admins WHERE {base} AND user_id<? LIMIT 1",
                                              (*params, first)) as cur:
                            previous = first if await cur.fetchone() is not None else None
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT or remaining > 0:
                raise
            entries, previous, following, complete = (), None, None, False
        finally:
            await db.set_progress_handler(None, 0)
    if not admin_roles.is_owner(actor):
        raise PermissionError("Owner access required")
    return TeamPage(entries, previous, following, complete)


def format_team_page(page: TeamPage, *, legacy_navigation: bool = False) -> str:
    lines = ["<b>Доступ команды AntiScam</b>", "",
             "<b>Владелец</b>: назначен в конфигурации сервиса. Эту роль нельзя изменить или отозвать здесь.",
             "", "<b>Действующие делегаты</b>"]
    if legacy_navigation:
        lines.append("Список обновился: старые номера страниц заменены навигацией по ID.")
    if not page.complete:
        lines.append("Не удалось получить полный срез в безопасном лимите. Попробуй обновить список.")
    elif not page.entries:
        lines.append("На этой странице назначений нет.")
    else:
        for entry in page.entries:
            label = f"@{escape(entry.username_at_grant)} (при выдаче)" if entry.username_at_grant else "Имя при выдаче не записано"
            lines.extend([f"<code>{entry.user_id}</code> · {label}",
                          f"Доступ выдан: {_utc_stamp(entry.granted_at)}", ""])
        lines.append(f"Показано: {len(page.entries)} · порядок по ID.")
    lines.extend(["", "<b>Что доступно</b>",
                  "Делегат — общая статистика (без финансов и личных обращений) и выдача Premium.",
                  "Только владелец — платежи, возвраты, рассылки, роли, поддержка, модерация отзывов и отчёты управления.",
                  "Доступ связан с неизменяемым Telegram ID. Имя при выдаче — историческая подпись, не проверка текущего имени."])
    return "\n".join(lines)


def _number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def format_basic(snapshot: BasicOverview) -> str:
    n = _number
    return (f"📊 <b>Статистика</b> · {snapshot.day_utc} UTC\n\n"
            f"👥 Пользователей подтверждено: <b>{n(snapshot.verified_users)}</b>\n"
            f"⭐ Активный Premium (по сроку): <b>{n(snapshot.active_premium)}</b>\n"
            f"🔎 Проверок сегодня: <b>{n(snapshot.checks_today)}</b> "
            f"от {n(snapshot.active_today)} чел.")


def format_owner(snapshot: OwnerOverview) -> str:
    n = _number
    rating = ("—" if snapshot.reviews_verified_average is None
              else f"{snapshot.reviews_verified_average:.2f}".replace(".", ",") + "/5")
    captured = datetime.fromtimestamp(snapshot.captured_at, timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    b = snapshot.basic
    return (
        f"📊 <b>Операционный обзор AntiScam</b>\n"
        f"Срез: {captured}\n\n"
        f"<b>Активность и очередь</b>\n"
        f"Проверок сегодня (UTC): <b>{n(b.checks_today)}</b> · пользователей: <b>{n(b.active_today)}</b>\n"
        f"Обращений открыто: <b>{n(snapshot.open_support_tickets)}</b>\n"
        f"Отзывов на модерации: <b>{n(snapshot.review_texts_pending)}</b>\n\n"
        f"<b>Аудитория</b>\n"
        f"Подтверждённых пользователей: <b>{n(b.verified_users)}</b>\n"
        f"Активных Premium: <b>{n(b.active_premium)}</b>\n"
        f"Подписчиков новостей: <b>{n(snapshot.campaign_recipients)}</b>\n"
        f"Администраторов помимо владельца: {n(snapshot.active_delegates)}\n\n"
        f"<b>Приглашения</b>\n"
        f"Подтверждено: <b>{n(snapshot.confirmed_referrals)}</b>\n"
        f"Наград начислено: {n(snapshot.awarded_rewards)} ({n(snapshot.awarded_months)} мес. Premium)\n"
        f"Ожидают начисления: {n(snapshot.pending_rewards)}\n\n"
        f"<b>Отзывы о Premium</b>\n"
        f"Оценок: {n(snapshot.reviews_total)} · с подтверждённой оплатой: <b>{n(snapshot.reviews_verified)}</b>\n"
        f"Средняя подтверждённая оценка: <b>{rating}</b>\n\n"
        f"<b>Платежи без возврата</b>\n"
        f"Звёзд за 30 дней: <b>{n(snapshot.stars_month)}</b> · всего: <b>{n(snapshot.stars_total)}</b>"
    )
