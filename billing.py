"""Тарифы: кто Premium и сколько проверок осталось.

Пока PREMIUM_PRICE_STARS не задана, бот полностью бесплатный.
"""
import os
import time
from dataclasses import dataclass

import storage


def _number(name: str, default: int = 0) -> int:
    try:
        return max(int(os.getenv(name, "").strip() or default), 0)
    except ValueError:
        return default


PERIOD = 30 * 24 * 3600          # Период только старых автопродлений Telegram
PRICE = _number("PREMIUM_PRICE_STARS")
TERMS = (1, 3, 12, 24)
# Консервативный лимит нашего счёта: не обрезаем цену и не продаём другой срок.
MAX_INVOICE_STARS = 10000
FREE_DAILY = max(30, _number("FREE_DAILY_CHECKS", 30))
ADMIN_ID = _number("ADMIN_ID")
SUPPORT = os.getenv("SUPPORT_CONTACT", "").strip()
REFERRAL_DAYS = 3
REFERRAL_LIMIT = 10  # legacy counter API; new milestone program has no cap
REFERRAL_GOAL = storage.REFERRAL_GOAL
REFERRAL_MONTHS = storage.REFERRAL_MONTHS


def enabled() -> bool:
    return PRICE > 0


def legacy_price() -> int:
    """The former recurring invoice code capped the monthly amount at 10,000 Stars."""
    return min(PRICE, 10000)


def plan_price(months: int):
    """Exact configured/proportional Stars; zero means unavailable (including bad overrides)."""
    if months not in TERMS:
        return None
    if months == 1:
        return PRICE
    configured = os.getenv(f"PREMIUM_PRICE_{months}M_STARS")
    if configured is None:
        return PRICE * months
    return _number(f"PREMIUM_PRICE_{months}M_STARS")


def plan_available(months: int) -> bool:
    price = plan_price(months)
    return enabled() and price is not None and 1 <= price <= MAX_INVOICE_STARS


def is_admin(user_id: int) -> bool:
    return bool(ADMIN_ID) and user_id == ADMIN_ID


async def is_premium(user_id: int) -> bool:
    return not enabled() or is_admin(user_id) or await storage.premium_until(user_id) > time.time()


@dataclass(frozen=True)
class AccountStatus:
    premium: bool
    premium_until: float
    used_today: int
    daily_limit: int
    remaining: int | None
    reset_at: int

    @property
    def unlimited(self) -> bool:
        return self.premium


async def account_status(user_id: int) -> AccountStatus:
    expiry, used, now = await storage.account_usage(user_id)
    premium = not enabled() or is_admin(user_id) or expiry > now
    return AccountStatus(premium, expiry, used, FREE_DAILY, None if premium else max(0, FREE_DAILY - used),
                         (int(now) // 86400 + 1) * 86400)


async def take_check(user_id: int) -> bool:
    """Списывает одну проверку атомарно. False — дневной лимит исчерпан."""
    return await storage.reserve_check(user_id, FREE_DAILY, unlimited=not enabled() or is_admin(user_id))
