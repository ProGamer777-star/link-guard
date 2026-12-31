"""Rehearse release migration from the actual previous schema, with synthetic records."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SetMyCommands

import admin_roles
import billing
import campaigns
import consent
import main
import payment_store
import reviews
import storage
import support_tickets

FIXTURE = Path(__file__).parent / "fixtures" / "production_b842700.sql"


def snapshot(db, previous=None):
    """Compare every original table/column, not only selected public fields."""
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        tables = {name: [r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')]
                  for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        result = {}
        for table, columns in (previous or tables).items():
            fields = ", ".join(f'"{c}"' for c in columns)
            result[table] = (columns, conn.execute(f'SELECT {fields} FROM "{table}" ORDER BY {fields}').fetchall())
        return result


class ReleaseMigration(unittest.IsolatedAsyncioTestCase):
    async def test_old_schema_and_all_original_rows_survive_startup_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"synthetic.sqlite"
            with sqlite3.connect(db) as conn:
                conn.executescript(FIXTURE.read_text())
            before = snapshot(db)
            self.assertEqual(len(before), 16)
            self.assertTrue(all(rows for _, rows in before.values()))
            columns = {table: cols for table,(cols,_) in before.items()}
            with patch.object(storage,"DB_PATH",db), patch.object(billing,"ADMIN_ID",99):
                for _ in range(2):
                    await main.init_database()
                    self.assertEqual(snapshot(db, columns), before)
                    self.assertEqual(await storage.get_user(101),(True,"ru"))
                    self.assertEqual(await storage.premium_until(101),4102444800)
                    self.assertEqual(await admin_roles.access(102),("admin","synthetic-generation"))
                    self.assertEqual(await consent.has_accepted(101),False)
                    self.assertTrue(await campaigns.has_news(101))
                    self.assertEqual(await campaigns.recipients(),[])
                    self.assertEqual((await support_tickets.ticket_for(99,1,owner=True)).notify_state,"unknown")
                    self.assertEqual((await support_tickets.reply_for(99,1,owner=True)).delivery_state,"unknown")
                    self.assertEqual((await reviews.own_review(101))[:3],(5,"Synthetic review","visible"))
                    self.assertIn("synthetic-legacy",await payment_store.legacy_cancel_candidates(101))
                await consent.record_decision(101,True)
                self.assertEqual(await campaigns.recipients(),[(101,"ru")])
                self.assertEqual(await storage.get_user(101),(True,"ru"))
                self.assertEqual(snapshot(db, columns),before)

    async def test_optional_profile_failure_does_not_skip_other_languages_or_avatar(self):
        bot = SimpleNamespace(set_my_commands=AsyncMock(),set_my_name=AsyncMock(),
                              set_my_description=AsyncMock(),set_my_short_description=AsyncMock())
        bot.set_my_commands.side_effect = [TelegramBadRequest(method=SetMyCommands(commands=[]),
                                                              message="synthetic API rejection"),None,None,None]
        with patch.object(main.branding,"ensure_avatar",AsyncMock(return_value=True)) as avatar:
            await main.setup_profile(bot)
        self.assertEqual(bot.set_my_commands.await_count,4)
        self.assertEqual(bot.set_my_name.await_count,3)
        avatar.assert_awaited_once()
