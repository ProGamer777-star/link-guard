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


PERIOD = 30 * 24 * 3600          # Telegram принимает только такой период подписки
PRICE = min(_number("PREMIUM_PRICE_STARS"), 10000)
FREE_DAILY = _number("FREE_DAILY_CHECKS", 10)
ADMIN_ID = _number("ADMIN_ID")
SUPPORT = os.getenv("SUPPORT_CONTACT", "").strip()
REFERRAL_DAYS = 3
REFERRAL_LIMIT = 10


def enabled() -> bool:
    return PRICE > 0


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
