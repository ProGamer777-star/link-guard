"""Private result follow-ups, preserving evidence and old detail entitlements."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from aiogram.types import BusinessConnection, Chat, Document, Message, PhotoSize, Update
import archive_scan
import billing
import checker
import file_context
import main
import menu_ui
import storage
from test_night_routing import ALICE, BOB, BOT_ID, GROUP, DispatcherFixture, actions

HOST = "synthetic.test"
INCOMPLETE = checker.Flag("warning", "check_incomplete", "Synthetic incomplete check")
RISK = checker.Flag("critical", "urlhaus", "Synthetic reputation match")


def link_result(*, flagged=False, official=False):
    return checker.CheckResult(HOST, HOST, HOST, HOST, official=official,
                               flags=[RISK, INCOMPLETE] if flagged else [INCOMPLETE],
                               risk_score=50 if flagged else 0)


def result_message(calls, method=None):
    rows = [m for m in calls if m.__api_method__ == method] if method else [
        m for m in calls if m.__api_method__ in {"sendPhoto", "sendMessage"}]
    if len(rows) != 1:
        raise AssertionError(f"Expected one report; found {len(rows)}")
    return rows[0]


class ScanResultNavigation(DispatcherFixture):
    def assert_compact(self, markup):
        self.assertTrue(1 <= len(markup.inline_keyboard) <= 3)
        for row in markup.inline_keyboard:
            self.assertTrue(1 <= len(row) <= 2)
            for btn in row:
                if btn.callback_data:
                    self.assertLessEqual(len(btn.callback_data.encode()), 64)

    async def scan_link(self, result, uid=ALICE, chat_id=None):
        with patch.object(main, "analyze_url", AsyncMock(return_value=result)):
            calls = await self.feed_message(uid, "https://synthetic.test/example", chat_id=chat_id)
        return calls

    async def test_flagged_link_actions_leave_report_intact_and_do_not_spend_quota(self):
        await self.feed_message(ALICE, "/start")
        old_menu = menu_ui.screens[(BOT_ID, ALICE)]
        calls = await self.scan_link(link_result(flagged=True))
        report = result_message(calls,"sendPhoto")
        mid = self.session.mid
        self.assertIn(main.TEXTS["en"]["danger"], report.caption)
        self.assertIn(main.TEXTS["en"]["scan_next"]["incomplete_link"], report.caption)
        self.assertTrue({"screen:safety", "screen:result_key", "screen:checks", "menu_new"} <= actions(report))
        self.assertTrue(any(x.startswith("details:") for x in actions(report)))
        self.assertEqual(menu_ui.screens[(BOT_ID, ALICE)], old_menu)
        self.assert_compact(report.reply_markup)
        self.assertFalse(any(m.__api_method__ == "sendSticker" for m in calls))
        previous = old_menu
        with patch.object(billing, "take_check", AsyncMock()) as quota:
            for route in ("screen:safety", "screen:result_key", "screen:checks", "menu_new"):
                calls = await self.feed_callback(ALICE, route, message_id=mid, markup=report.reply_markup)
                self.assert_one_ack(calls)
                self.assertFalse(any(m.__api_method__.startswith("editMessage") for m in calls))
                deleted = [m.message_id for m in calls if m.__api_method__ == "deleteMessage"]
                self.assertEqual(deleted, [previous])
                self.assertNotIn(mid, deleted)
                previous = menu_ui.screens[(BOT_ID, ALICE)]
            quota.assert_not_awaited()
        self.assertEqual((await storage.history(ALICE))[0], {"danger": 1})
        self.assertEqual(await storage.used_today(ALICE), 1)

    async def test_incomplete_link_has_scope_not_danger_and_keeps_detail_capability(self):
        for official in (False, True):
            calls = await self.scan_link(link_result(official=official))
            report = result_message(calls, "sendPhoto")
            self.assertIn(main.TEXTS["en"]["scan_next"]["incomplete_link"], report.caption)
            self.assertNotIn(main.TEXTS["en"]["danger"], report.caption)
            self.assertNotIn("screen:safety", actions(report))
            self.assertTrue({"screen:result_key", "screen:checks", "menu_new"} <= actions(report))
            self.assertEqual(any(x.startswith("details:") for x in actions(report)), not official)

    async def test_details_stale_or_foreign_dont_show_private_data_or_upsell(self):
        calls = await self.scan_link(link_result(flagged=True))
        report = result_message(calls, "sendPhoto")
        report_mid = self.session.mid
        details = self.find_action(calls, "details:")
        quota_before = await storage.used_today(ALICE)
        calls = await self.feed_callback(ALICE, details, message_id=report_mid, markup=report.reply_markup)
        premium = result_message(calls, "sendPhoto")
        self.assertTrue(any(a.startswith("premium_buy:") for a in actions(premium)))
        self.assertNotIn(report_mid, [m.message_id for m in calls if m.__api_method__ == "deleteMessage"])
        for uid in (BOB,):
            await storage.grant_premium(uid, 1, "days")
            calls = await self.feed_callback(uid, details)
            text = result_message(calls, "sendMessage")
            self.assertIn(main.TEXTS["en"]["details_gone"], text.text)
            self.assertNotIn(HOST, text.text)
            self.assertFalse(any(a.startswith("premium_buy:") for a in actions(text)))
        await storage.grant_premium(ALICE, 1, "days")
        calls = await self.feed_callback(ALICE, details, message_id=report_mid, markup=report.reply_markup)
        detail = result_message(calls, "sendMessage")
        self.assertIn(HOST, detail.text)
        self.assertTrue({"screen:safety", "screen:result_key", "screen:checks", "menu_new"} <= actions(detail))
        # Expired detail IDs follow the same harmless stale path.
        uid, _, stored = main.report_cache[int(details.split(":")[1])]
        main.report_cache[int(details.split(":")[1])] = (uid, 0, stored)
        calls = await self.feed_callback(ALICE, details, message_id=report_mid, markup=report.reply_markup)
        self.assertEqual(result_message(calls, "sendMessage").text, main.TEXTS["en"]["details_gone"])
        self.assertEqual(await storage.used_today(ALICE), quota_before)

    async def test_incomplete_file_handoff_and_explanation_preserve_original(self):
        result = checker.FileResult(name="local-test.zip", size=32*1024**2, ext=".zip",
                                    mime="application/zip", flags=[("warning", "too_big", {})])
        await self.feed_message(ALICE, "/start")
        event = Message(message_id=self.session.allocate(), chat=Chat(id=ALICE, type="private"),
                        from_user=self.user(ALICE), date=datetime.now(timezone.utc),
                        document=Document(file_id="offline-doc", file_unique_id="offline-doc",
                                          file_name=result.name, mime_type=result.mime, file_size=result.size))
        initial = len(self.session.calls)
        with patch.object(main, "check_file", AsyncMock(return_value=result)), \
             patch.object(main, "miniapp_url", "https://example.test/"), \
             patch.object(file_context, "contexts", file_context.Contexts()):
            await main.dp.feed_update(self.bot, Update(update_id=881, message=event))
            calls = self.session.calls[initial:]
            report = result_message(calls, "sendMessage")
            mid = self.session.mid
            self.assertIn(main.TEXTS["en"]["file_flags"]["incomplete_title"], report.text)
            self.assertIn(main.TEXTS["en"]["scan_next"]["incomplete_file"], report.text)
            self.assertIn("screen:file_report_key", actions(report))
            self.assertNotIn("screen:safety", actions(report))
            launch, = [b.web_app for row in report.reply_markup.inline_keyboard for b in row if b.web_app]
            token = parse_qs(urlsplit(launch.url).query)["file"][0]
            self.assertIsNotNone(file_context.contexts.get(ALICE, token))
            self.assertIsNone(file_context.contexts.get(BOB, token))
            self.assertNotIn("local-test.zip", launch.url)
            self.assert_compact(report.reply_markup)
            calls = await self.feed_callback(ALICE, "screen:file_report_key", message_id=mid, markup=report.reply_markup)
            self.assertFalse(any(m.__api_method__.startswith("editMessage") for m in calls))
            self.assertNotIn(mid, [m.message_id for m in calls if m.__api_method__ == "deleteMessage"])
            self.assertEqual(await storage.used_today(ALICE), 1)

    async def test_incomplete_qr_does_not_expose_raw_data_and_offers_explanation(self):
        photo = PhotoSize(file_id="offline-photo", file_unique_id="offline-photo", width=100, height=100, file_size=20)
        event = Message(message_id=self.session.allocate(), chat=Chat(id=ALICE,type="private"),
                        from_user=self.user(ALICE), date=datetime.now(timezone.utc), photo=[photo])
        async def offline_download(_id, *, destination):
            destination.write(b"offline-test-image")
        with patch.object(self.bot, "download", side_effect=offline_download), \
             patch.object(main, "scan_qr", return_value=(["SYNTHETIC-PRIVATE-QR-DATA"], True)):
            await main.dp.feed_update(self.bot, Update(update_id=882, message=event))
        report = result_message(self.session.calls, "sendPhoto")
        self.assertNotIn("SYNTHETIC-PRIVATE-QR-DATA", report.caption)
        self.assertTrue({"screen:result_key", "screen:checks", "menu_new"} <= actions(report))
        self.assertNotIn("screen:safety", actions(report))

    async def test_group_passive_alerts_are_exactly_unchanged(self):
        flagged = link_result(flagged=True)
        calls = await self.scan_link(flagged, chat_id=GROUP)
        report = result_message(calls, "sendPhoto")
        self.assertEqual(report.caption, main.format_url_result(flagged, "en"))
        self.assertIsNone(report.reply_markup)
        self.assertEqual(await self.scan_link(link_result(), chat_id=GROUP), [])
        self.assertEqual(await storage.history(ALICE), ({}, []))
        self.assertEqual(await storage.used_today(ALICE), 0)

    async def test_business_passive_alerts_keep_old_caption_and_no_result_buttons(self):
        flagged = link_result(flagged=True)
        await storage.grant_premium(ALICE, 1, "days")
        await storage.save_user(ALICE, "alert_mode", "me")
        connection = BusinessConnection(id="offline-scan-context", user=self.user(ALICE), user_chat_id=ALICE,
                                        date=datetime.now(timezone.utc), is_enabled=True)
        main.cache_connection(connection)
        event = Message(message_id=self.session.allocate(), chat=Chat(id=BOB, type="private", first_name="Contact"),
                        from_user=self.user(BOB), date=datetime.now(timezone.utc), text="https://synthetic.test/example",
                        business_connection_id=connection.id)
        with patch.object(main, "analyze_url", AsyncMock(return_value=flagged)):
            await main.dp.feed_update(self.bot, Update(update_id=883, business_message=event))
        alert = result_message(self.session.calls, "sendPhoto")
        expected = main.TEXTS["en"]["from_chat"].format(name="Contact") + "\n" + main.format_url_result(flagged, "en")
        self.assertEqual(alert.caption, expected)
        self.assertEqual(alert.chat_id, ALICE)
        self.assertIsNone(alert.reply_markup)
        self.assertEqual(await storage.used_today(ALICE), 0)

    async def test_explicit_text_with_risk_gets_help_without_retaining_text(self):
        await self.feed_message(ALICE, "/start")
        await self.feed_callback(ALICE, "screen:scam", message_id=menu_ui.screens[(BOT_ID,ALICE)])
        calls = await self.feed_message(ALICE, "Пришли код подтверждения. Синтетическая проверка.")
        report = result_message(calls, "sendMessage")
        self.assertTrue({"screen:scam","screen:safety","screen:result_key","screen:checks","menu_new"} <= actions(report))
        self.assertNotIn("Синтетическая проверка", report.text)
        self.assertEqual(await storage.history(ALICE), ({}, []))
        self.assertEqual(await storage.used_today(ALICE), 1)

    async def test_all_locales_complete_and_incomplete_matrix_no_fake_claims(self):
        clean_file = checker.FileResult(name="local.txt", inspection=archive_scan.Inspection(files=1))
        incomplete_file = checker.FileResult(name="local.zip")
        bad = checker.FileResult(name="local.zip", flags=[("critical","archive_finding_bad_ext",{})])
        for lang,t in main.TEXTS.items():
            copy = t["scan_next"]
            with patch.object(main, "miniapp_url", None):
                for verdict,risky,item,required,absent,note in (
                        ("safe", False, clean_file, {"screen:checks"}, {"screen:safety","screen:file_report_key"}, "safe_scope"),
                        ("unknown", False, incomplete_file, {"screen:file_report_key"}, {"screen:safety"}, "incomplete_file"),
                        ("danger", True, bad, {"screen:safety","screen:file_report_key"}, set(), "incomplete_file"),
                        ("warning", False, link_result(), {"screen:result_key"}, {"screen:safety"}, "incomplete_link"),
                        ("danger", True, link_result(flagged=True), {"screen:result_key","screen:safety"}, set(), "incomplete_link"),
                        (None, False, None, {"screen:result_key"}, {"screen:safety"}, None)):
                    keyboard = main.result_navigation(ALICE,lang,verdict,risky,item)
                    self.assert_compact(keyboard)
                    cb = {b.callback_data for row in keyboard.inline_keyboard for b in row}
                    styled = [(b.callback_data,b.style) for row in keyboard.inline_keyboard for b in row if b.style]
                    expected_primary = ("screen:safety" if risky else "screen:file_report_key" if verdict == "unknown"
                                        else "screen:result_key" if verdict == "warning" else "screen:checks")
                    self.assertEqual(styled,[(expected_primary,"primary")])
                    self.assertTrue(required | {"screen:checks","menu_new"} <= cb)
                    self.assertFalse(absent & cb)
                    self.assertFalse(any(b.web_app for row in keyboard.inline_keyboard for b in row))
                    self.assertTrue(menu_ui.preserve_source(SimpleNamespace(reply_markup=keyboard)))
                    rendered = main.private_result_caption(lang,verdict,item,"<b>Fixture</b>")
                    self.assertIn(copy[note] if note else "Fixture", rendered)
                    self.assertLessEqual(len(rendered.encode("utf-16-le")) // 2, 1024)
            # Never truncate or split the original report markup just to fit a note.
            long = "<b>" + "Q"*1016 + "</b>"
            self.assertEqual(main.private_result_caption(lang,"safe",clean_file,long),long)
