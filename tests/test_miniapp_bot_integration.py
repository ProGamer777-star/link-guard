"""Private inline launch button and bot fallback routes, no live Telegram."""
import os
import unittest
from unittest.mock import patch

import main
from test_night_routing import ALICE, DispatcherFixture, actions

class MiniAppIntegration(DispatcherFixture):
    async def test_private_main_menu_includes_real_web_app_and_preserves_links(self):
        with patch.object(main, "miniapp_url", "https://example.test/"):
            calls = await self.feed_message(ALICE, "/start")
        photo = next(m for m in calls if m.__api_method__ == "sendPhoto")
        buttons = [b for row in photo.reply_markup.inline_keyboard for b in row]
        launch = [b for b in buttons if b.web_app]
        self.assertEqual(len(launch), 1)
        self.assertEqual(launch[0].web_app.url, "https://example.test/")
        self.assertEqual({b.callback_data for b in buttons if b.callback_data},
                         {"screen:checks","screen:protection","screen:account_hub","screen:helpdesk","screen:settings"})

    async def test_web_file_and_qr_deep_links_open_existing_feature(self):
        for route in ("web_file","web_qr"):
            calls = await self.feed_message(ALICE, "/start "+route)
            pictures = [m for m in calls if m.__api_method__ == "sendPhoto"]
            self.assertEqual(len(pictures),1)
            self.assertIn("screen:checks",actions(pictures[0]))

    async def test_web_support_deep_link_uses_existing_support_menu(self):
        calls = await self.feed_message(ALICE, "/start web_support")
        self.assertIn("support:new", set().union(*(actions(m) for m in calls)))

class DomainTests(unittest.TestCase):
    def test_domain_validation(self):
        with patch.dict(os.environ, {"RAILWAY_PUBLIC_DOMAIN":"example.up.railway.app","MINI_APP_URL":""}):
            self.assertEqual(main.configured_miniapp_url(),"https://example.up.railway.app/")
        for invalid in ("http://example.test", "https://user:pass@example.test", "https://example.test/path", "https://example.test:444", "https://example.test/?x=1"):
            with patch.dict(os.environ, {"MINI_APP_URL":invalid}):
                self.assertIsNone(main.configured_miniapp_url())

class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_optional_http_server_does_not_stop_existing_bot(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        bot = SimpleNamespace(delete_webhook=AsyncMock(),get_me=AsyncMock(return_value=SimpleNamespace(
            username="offline_bot",can_connect_to_business=True,can_read_all_group_messages=True)),
            set_chat_menu_button=AsyncMock())
        with (patch.dict(os.environ, {"RAILWAY_PUBLIC_DOMAIN":"example.up.railway.app","PORT":"8080","RAILWAY_ENVIRONMENT_ID":"synthetic"}),
              patch.object(main,"BOT_TOKEN","synthetic"),patch.object(main,"bot_username",""),
              patch.object(main,"init_database",AsyncMock()),patch.object(main,"setup_profile",AsyncMock()),
              patch.object(main,"Bot",return_value=bot),patch.object(main.dp,"start_polling",AsyncMock()) as poll,
              patch("miniapp.start_miniapp",AsyncMock(side_effect=OSError("synthetic bind failure")))):
            await main.main()
        poll.assert_awaited_once()
        bot.set_chat_menu_button.assert_not_awaited()
        self.assertIsNone(main.miniapp_url)

    async def test_http_success_enables_telegram_launch_and_cleans_up(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        bot = SimpleNamespace(delete_webhook=AsyncMock(),get_me=AsyncMock(return_value=SimpleNamespace(
            username="offline_bot",can_connect_to_business=True,can_read_all_group_messages=True)),
            set_chat_menu_button=AsyncMock())
        runner = SimpleNamespace(cleanup=AsyncMock())
        async def polling(*args,**kwargs):
            self.assertEqual(main.miniapp_url,"https://example.up.railway.app/")
        with (patch.dict(os.environ, {"RAILWAY_PUBLIC_DOMAIN":"example.up.railway.app","PORT":"8080","RAILWAY_ENVIRONMENT_ID":"synthetic","MINI_APP_URL":""}),
              patch.object(main,"BOT_TOKEN","synthetic"),patch.object(main,"bot_username",""),
              patch.object(main,"init_database",AsyncMock()),patch.object(main,"setup_profile",AsyncMock()),
              patch.object(main,"Bot",return_value=bot),patch.object(main.dp,"start_polling",AsyncMock(side_effect=polling)),
              patch("miniapp.start_miniapp",AsyncMock(return_value=runner)) as start):
            await main.main()
        self.assertEqual(start.await_args.kwargs["port"],8080)
        self.assertEqual(bot.set_chat_menu_button.await_args.kwargs["menu_button"].web_app.url,
                         "https://example.up.railway.app/")
        runner.cleanup.assert_awaited_once()
        self.assertIsNone(main.miniapp_url)
