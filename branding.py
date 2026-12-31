"""One-time profile artwork migration, keyed by the exact shipped avatar digest."""
import hashlib
import logging
from pathlib import Path

from aiogram.exceptions import TelegramAPIError
from aiogram.types import FSInputFile, InputProfilePhotoStatic

import storage

logger = logging.getLogger(__name__)


async def init() -> None:
    async with storage._db() as db:
        await db.execute("CREATE TABLE IF NOT EXISTS antiscam_profile (bot_id INTEGER PRIMARY KEY, avatar_digest TEXT NOT NULL)")


async def ensure_avatar(bot, path: Path) -> bool:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    rows = await storage._rows("SELECT avatar_digest FROM antiscam_profile WHERE bot_id=?", bot.id)
    if rows and rows[0][0] == digest:
        return True
    try:
        ok = await bot.set_my_profile_photo(InputProfilePhotoStatic(photo=FSInputFile(path)))
    except TelegramAPIError:
        logger.warning("Telegram did not accept the AntiScam avatar update")
        return False
    if not ok:
        return False
    async with storage._db() as db:
        await db.execute("INSERT INTO antiscam_profile(bot_id,avatar_digest) VALUES(?,?) ON CONFLICT(bot_id) DO UPDATE SET avatar_digest=excluded.avatar_digest", (bot.id,digest))
    logger.info("AntiScam profile avatar updated")
    return True
