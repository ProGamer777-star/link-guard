"""Тарифы: кто Premium и сколько проверок осталось.

Пока PREMIUM_PRICE_STARS не задана, бот полностью бесплатный.
"""
import os
import time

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
FREE_DAILY = _number("FREE_DAILY_CHECKS", 10)
ADMIN_ID = _number("ADMIN_ID")
SUPPORT = os.getenv("SUPPORT_CONTACT", "").strip()
REFERRAL_DAYS = 3
REFERRAL_LIMIT = 10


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


async def take_check(user_id: int) -> bool:
    """Списывает одну проверку. False — дневной лимит исчерпан."""
    if not await is_premium(user_id) and await storage.used_today(user_id) >= FREE_DAILY:
        return False
    await storage.count_usage(user_id)
    return True
