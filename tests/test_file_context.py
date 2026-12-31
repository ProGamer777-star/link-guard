"""Private chat handoff, expiration and boundary smoke tests with no real Telegram."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch, AsyncMock
from urllib.parse import urlsplit, parse_qs

from aiogram.types import Chat, Document, Message, Update
import checker
import file_context
import main
from test_night_routing import ALICE, BOB, DispatcherFixture

class ContextCache(unittest.TestCase):
    def test_expiry_and_ownership(self):
        t=[0]
        c=file_context.Contexts(clock=lambda:t[0])
        token=c.put(ALICE,checker.FileResult(name="synthetic.zip",size=12))
        self.assertIsNone(c.get(BOB,token))
        self.assertIsNotNone(c.get(ALICE,token))
        t[0]=file_context.TTL+1
        self.assertIsNone(c.get(ALICE,token))

class FileHandoff(DispatcherFixture):
    async def test_file_message_contains_opaque_web_app_link(self):
        result=checker.FileResult(name="archive.zip",size=2*1024**3,mime="application/zip",ext=".zip",
                                  flags=[("warning","archive",{}),("warning","too_big",{})])
        event=Message(message_id=self.session.allocate(),chat=Chat(id=ALICE,type="private"),
                      from_user=self.user(ALICE),date=datetime.now(timezone.utc),
                      document=Document(file_id="synthetic-id",file_unique_id="fake",file_name=result.name,mime_type=result.mime,file_size=result.size))
        with (patch.object(main,"miniapp_url","https://example.test/"),
              patch.object(main,"check_file",AsyncMock(return_value=result)),
              patch.object(main,"send_sticker",AsyncMock(return_value=None)),
              patch.object(file_context,"contexts",file_context.Contexts())):
            await main.dp.feed_update(self.bot,Update(update_id=999,message=event))
            photos=[x for x in self.session.calls if x.__api_method__=="sendMessage" and x.reply_markup is not None and any(b.web_app for row in x.reply_markup.inline_keyboard for b in row)]
            self.assertEqual(len(photos),1)
            buttons=[b for row in photos[0].reply_markup.inline_keyboard for b in row]
            web=[b for b in buttons if b.web_app]
            self.assertEqual(len(web),1)
            self.assertIn("2048.00",photos[0].text)
            parts=urlsplit(web[0].web_app.url)
            self.assertEqual(parts.netloc,"example.test")
            token=parse_qs(parts.query)["file"][0]
            self.assertNotIn("archive.zip",web[0].web_app.url)
            self.assertIsNotNone(file_context.contexts.get(ALICE,token))
            self.assertIsNone(file_context.contexts.get(BOB,token))
