"""Read-only aggregate dashboard snapshots; no identity or message content leaves SQLite."""
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import admin_roles
import consent
import reviews
import storage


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
       (SELECT COUNT(*) FROM delegated_admins WHERE granted_by = :owner AND user_id != :owner),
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
        f"<b>Аудитория и активность</b>\n"
        f"👥 Пользователей подтверждено: <b>{n(b.verified_users)}</b>\n"
        f"⭐ Активный Premium (по сроку): <b>{n(b.active_premium)}</b>\n"
        f"🔎 Проверок сегодня (UTC): <b>{n(b.checks_today)}</b> от {n(b.active_today)} чел.\n\n"
        f"<b>Приглашения и новости</b>\n"
        f"🔗 Подтверждённые рефералы: <b>{n(snapshot.confirmed_referrals)}</b>\n"
        f"🎁 Начисленные награды: <b>{n(snapshot.awarded_rewards)}</b> "
        f"({n(snapshot.awarded_months)} мес. Premium)\n"
        f"⏳ Наград ожидает начисления: {n(snapshot.pending_rewards)}\n"
        f"📣 Подписчики новостей: <b>{n(snapshot.campaign_recipients)}</b>\n\n"
        f"<b>Работа команды</b>\n"
        f"🛠 Делегированных администраторов: <b>{n(snapshot.active_delegates)}</b>\n"
        f"📨 Открытые обращения: <b>{n(snapshot.open_support_tickets)}</b>\n"
        f"📝 Тексты отзывов на модерации: <b>{n(snapshot.review_texts_pending)}</b>\n\n"
        f"<b>Отзывы о Premium</b>\n"
        f"Оценок: {n(snapshot.reviews_total)} · с подтверждённой оплатой: "
        f"<b>{n(snapshot.reviews_verified)}</b>\n"
        f"Средняя подтверждённая оценка: <b>{rating}</b>\n\n"
        f"<b>Платежи без возврата</b>\n"
        f"💰 Звёзд за 30 дней: <b>{n(snapshot.stars_month)}</b>\n"
        f"💰 Всего: <b>{n(snapshot.stars_total)}</b>"
    )
