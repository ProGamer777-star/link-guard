"""Private chat navigation and preservation of user-facing check results."""
import io
import zipfile
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram.types import Chat, Document, Message, Update

import consent
import history_export
import main
import menu_ui
import safety_center
import storage
from test_night_routing import ALICE, BOB, BOT_ID, GROUP, OWNER, DispatcherFixture, actions


class ChatPolish(DispatcherFixture):
    @staticmethod
    def photos(calls):
        return [method for method in calls if method.__api_method__ == "sendPhoto"]

    async def test_shortcuts_render_without_charging_and_retire_only_the_previous_menu(self):
        with patch.object(main.billing, "take_check", AsyncMock()) as quota:
            for command, expected in (("/start", "screen:checks"), ("/check", "screen:qr"),
                                      ("/help", "support:home"), ("/history", "screen:checks")):
                previous = menu_ui.screens.get((BOT_ID, ALICE))
                calls = await self.feed_message(ALICE, command)
                photo, = self.photos(calls)
                self.assertIn(expected, actions(photo))
                self.assertFalse(any(m.__api_method__ == "sendSticker" for m in calls))
                deletes = [(m.chat_id, m.message_id) for m in calls if m.__api_method__ == "deleteMessage"]
                self.assertEqual(deletes, [(ALICE, previous)] if previous else [])
                self.assertNotEqual(menu_ui.screens[(BOT_ID, ALICE)], previous)
            quota.assert_not_awaited()

    async def test_command_exit_cancels_only_own_pending_drafts(self):
        await self.feed_callback(ALICE, "screen:scam")
        await self.feed_callback(OWNER, "admin:grant")
        self.assertTrue(safety_center.sessions.text_pending(ALICE))
        await self.feed_message(ALICE, "/CHECK")
        self.assertFalse(safety_center.sessions.text_pending(ALICE))
        self.assertIn(OWNER, main.admin.state)
        await self.feed_message(OWNER, "/help")
        self.assertNotIn(OWNER, main.admin.state)

    async def test_history_deep_link_is_real_and_account_scoped(self):
        await storage.add_check(BOB, "other.test", "warning")
        await storage.add_check(ALICE, "own.test", "safe")
        await storage.add_check(ALICE, "old.test", "legacy-unknown")
        for entry in ("/history", "/start web_history"):
            photo, = self.photos(await self.feed_message(ALICE, entry))
            self.assertIn("own.test", photo.caption)
            self.assertNotIn("other.test", photo.caption)
            self.assertIn("⚪ 1", photo.caption)
            self.assertTrue({"history:export", history_export.REPORT_CALLBACK, "history_clear",
                             "screen:privacy", "screen:menu"} <= actions(photo))

    async def test_empty_history_has_a_useful_next_step_no_empty_controls(self):
        photo, = self.photos(await self.feed_message(ALICE, "/start web_history"))
        self.assertEqual(actions(photo), {"screen:checks", history_export.ACTIVITY_CALLBACK,
                                          "screen:privacy", "screen:menu"})
        self.assertIn(main.TEXTS["en"]["history_empty"], photo.caption)

    async def test_history_does_not_leak_in_groups_mismatched_private_actor_or_before_verification(self):
        await storage.add_check(ALICE, "private.test", "safe")
        for chat in (GROUP, BOB):
            self.assertEqual(self.photos(await self.feed_message(ALICE, "/history", chat_id=chat)), [])
        await storage.save_user(ALICE, "verified", 0)
        calls = await self.feed_message(ALICE, "/history")
        self.assertTrue(self.photos(calls))
        self.assertFalse(any("private.test" in str(getattr(m, "caption", "")) for m in calls))
        self.assertFalse(any("history_clear" in actions(m) for m in calls))
        await storage.save_user(ALICE, "verified", 1)
        await consent.record_decision(ALICE, False)
        calls = await self.feed_message(ALICE, "/start web_history")
        self.assertFalse(any("private.test" in str(getattr(m, "caption", "")) for m in calls))
        self.assertFalse(any("history_clear" in actions(m) for m in calls))

    async def test_scam_report_is_not_replaced_by_its_followup_controls(self):
        await self.feed_callback(ALICE, "screen:scam")
        prior_menu = menu_ui.screens[BOT_ID, ALICE]
        calls = await self.feed_message(ALICE, "An ordinary message for a local test.")
        reply, = [m for m in calls if m.__api_method__ == "sendMessage"]
        self.assertIn("menu_new", actions(reply))
        source = self.session.allocate()
        for markup in (reply.reply_markup,
                       main.keyboard([("Retry", "screen:scam")], [("Safety", "screen:safety"), ("Menu","screen:menu")])):
            calls = await self.feed_callback(ALICE, "screen:safety", message_id=source, markup=markup)
            self.assertFalse(any(m.__api_method__.startswith("editMessage") for m in calls))
            self.assertTrue(self.photos(calls))
            self.assertNotIn(source, [m.message_id for m in calls if m.__api_method__ == "deleteMessage"])
        self.assertNotEqual(menu_ui.screens[BOT_ID, ALICE], prior_menu)

    async def test_one_result_for_a_local_benign_archive(self):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("notes.txt", "Notes for a local test.")
        data = payload.getvalue()
        msg = Message(message_id=self.session.allocate(), chat=Chat(id=ALICE, type="private"),
                      from_user=self.user(ALICE), date=datetime.now(timezone.utc),
                      document=Document(file_id="offline", file_unique_id="offline-one",
                                        file_name="notes.zip", mime_type="application/zip", file_size=len(data)))
        async def offline_download(_file_id, *, destination):
            destination.write(data)
        with patch.object(main, "VT_KEY", ""), patch.object(self.bot, "download", side_effect=offline_download):
            await main.dp.feed_update(self.bot, Update(update_id=881, message=msg))
        emitted = [m.__api_method__ for m in self.session.calls]
        self.assertNotIn("sendSticker", emitted)
        self.assertIn("sendChatAction", emitted)
        report, = self.photos(self.session.calls)
        self.assertIn("notes.zip", report.caption)
        self.assertIn(main.TEXTS["en"]["safe"], report.caption)
        self.assertIn("menu_new", actions(report))
        (counts, _) = await storage.history(ALICE)
        self.assertEqual(counts, {"safe": 1})
        self.assertNotIn((BOT_ID, ALICE), menu_ui.screens)

    def test_long_emoji_reasons_fit_and_never_cut_html_tags(self):
        first = "<b>" + "📄" * 250 + "</b>"
        second = "<b>" + "📦" * 260 + "</b>"
        caption = main.build_caption(["File"], [first, second, "Short reason"], ["Footer"])
        self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
        self.assertIn(first, caption)
        self.assertNotIn("📦", caption)
        self.assertIn("Short reason", caption)
        self.assertTrue(caption.endswith("Footer"))

    async def test_single_primary_action_and_authenticated_file_tool_in_all_locales(self):
        for lang,t in main.TEXTS.items():
            commands = dict(t["commands"])
            self.assertEqual(set(commands), {"start", *main.PRIVATE_SHORTCUTS, "terms", "paysupport", "legal"})
            self.assertTrue(all(0 < len(label) <= 256 for label in commands.values()))
            with patch.object(main, "miniapp_url", "https://local.test/"):
                _, caption, menu = main.screen("menu", lang)
                primary, app = menu.inline_keyboard[0]
                self.assertEqual((primary.callback_data,primary.style), ("screen:checks","primary"))
                self.assertEqual(app.web_app.url, "https://local.test/")
                self.assertLessEqual(len(menu.inline_keyboard), 4)
                self.assertIn("https://t.me/wodazu", caption)
                _, caption, file_menu = main.screen("file", lang)
                file_button, = file_menu.inline_keyboard[0]
                self.assertEqual(file_button.web_app.url, "https://local.test/?tool=file")
                self.assertIsNone(file_button.url)
                self.assertIn("SHA-256", caption)
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
            with patch.object(main, "miniapp_url", None):
                _, _, file_menu = main.screen("file", lang)
                self.assertFalse(any(b.web_app for row in file_menu.inline_keyboard for b in row))
