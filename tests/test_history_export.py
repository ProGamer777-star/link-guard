"""Offline personal history exports; no real user, file upload or Telegram session."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.types import BufferedInputFile

import history_export
import safety_center
import storage
from texts import TEXTS

ALICE = 18000001
BOB = 18000002
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc).timestamp()


def mock_call(actor=ALICE, chat_id=ALICE, chat_type=ChatType.PRIVATE, is_bot=False):
    return SimpleNamespace(
        data=history_export.EXPORT_CALLBACK,
        from_user=SimpleNamespace(id=actor, is_bot=is_bot),
        message=SimpleNamespace(
            chat=SimpleNamespace(id=chat_id, type=chat_type),
            answer_document=AsyncMock(),
        ),
        answer=AsyncMock(),
    )


class ExportFormatTests(unittest.TestCase):
    def test_strip_legacy_urls_and_hide_ambiguous_names(self):
        rows = [
            ("example.org", "warning", NOW),
            ("https://alice:legacy-secret@sample.org/private?q=secret#frag", "danger", NOW),
            ("Invoice final.pdf", "warning", NOW),
            ("https://sample.org:443/path", "safe", NOW),
            ("folder.example/private-file.pdf", "warning", NOW),
            ("C:\\Users\\alice\\private-file.pdf", "warning", NOW),
            ("file:///home/alice/private-file.pdf", "warning", NOW),
            ("sample.org?private=secret", "warning", NOW),
            ("=SUM(1,2).csv", "warning", NOW),
            ("raw message with no recognisable filename", "warning", NOW),
            ("file\u202esecret.pdf", "warning", NOW),
            ("QR tg://login", "danger", NOW),
            (TEXTS["ru"]["scam_title"], "warning", NOW),
            (TEXTS["uk"]["d_unknown"], "warning", NOW),
        ]
        for lang in TEXTS:
            with self.subTest(lang=lang):
                encoded, count, redacted = history_export.make_export(rows, lang, NOW)
                decoded = json.loads(encoded)
                checks = decoded["checks"]
                self.assertEqual(count, len(rows))
                self.assertEqual(redacted, 7)
                self.assertEqual(decoded["record_count"], count)
                self.assertEqual(sum(decoded["summary"].values()), count)
                self.assertEqual(set(decoded["verdict_labels"]), set(history_export.VERDICTS))
                self.assertEqual(set(decoded["target_kind_labels"]), set(safety_center.COPY[lang]["history_target_labels"]))
                self.assertEqual(checks[0]["target"], "example.org")
                self.assertEqual(checks[1]["target"], "sample.org")
                self.assertEqual(checks[2]["target"], "Invoice final.pdf")
                self.assertEqual(checks[3]["target"], "sample.org")
                self.assertTrue(all(entry["target"] is None for entry in checks[4:]))
                self.assertEqual(checks[-3]["target_kind"], "qr_login")
                self.assertEqual(checks[-2]["target_kind"], "message_indicator")
                self.assertEqual(checks[-1]["target_kind"], "unavailable")
                self.assertEqual(checks[0]["checked_at_utc"], "2026-01-01T12:00:00Z")
                self.assertEqual(decoded["exported_at_utc"], "2026-01-01T12:00:00Z")
                self.assertTrue(all(set(entry) == {"checked_at_utc", "verdict", "target", "target_kind"} for entry in checks))
                for forbidden in ("legacy-secret", "private-file", "raw message", "=SUM", "tg://", "?private", "#frag", "alice:"):
                    self.assertNotIn(forbidden, encoded.decode("utf-8"))

    def test_cap_100_and_invalid_values(self):
        rows = [(f"sample{i}.org", "warning", NOW) for i in range(110)]
        payload, count, hidden = history_export.make_export(rows, "en", NOW)
        parsed = json.loads(payload)
        self.assertEqual((count, hidden), (100, 0))
        self.assertEqual(len(parsed["checks"]), 100)
        self.assertNotIn("sample100.org", payload.decode())
        payload, _, _ = history_export.make_export([("sample.org", "private-verdict", float("nan"))], "en", NOW)
        row = json.loads(payload)["checks"][0]
        self.assertEqual(row["verdict"], "unknown")
        self.assertIsNone(row["checked_at_utc"])
        self.assertNotIn("private-verdict", payload.decode())

    def test_privacy_navigation_and_caption_limits(self):
        name = "𐐀" * 50 + ".pdf"
        self.assertLessEqual(len(history_export.display_target(name, "en").encode("utf-16-le")) // 2, 60)
        self.assertEqual(history_export.display_date(float("nan")), "—")
        for lang in TEXTS:
            with self.subTest(lang=lang):
                picture, caption, rows = safety_center.screen("privacy", lang)
                self.assertEqual(picture, "privacy")
                self.assertIn(history_export.EXPORT_CALLBACK, {cb for row in rows for _, cb in row})
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                caption = safety_center.COPY[lang]["export_caption"].format(count=100, redacted=20)
                self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)


class ExportHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(prefix="antiscam-history-")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        change = patch.object(storage, "DB_PATH", self.directory / "fixture.db")
        change.start()
        self.addCleanup(change.stop)
        await storage.init()
        await storage.save_user(ALICE, "verified", 1)

    async def test_export_only_own_history_memory_document_and_no_mutation(self):
        await storage.save_user(BOB, "verified", 1)
        await storage.record_user_identity(ALICE, "test_private_name")
        await storage.add_check(ALICE, "example.org", "warning")
        await storage.add_check(ALICE, "https://safe.org/path?token=sample-secret", "danger")
        await storage.add_check(BOB, "other-account.org", "safe")
        await storage.add_payment("test-private-payment-id", ALICE, 12)
        before = await storage.history(ALICE, limit=100)
        call = mock_call()
        real_history = storage.history
        with patch.object(storage, "history", new=AsyncMock(wraps=real_history)) as query:
            await history_export.on_export(call, "en")
            query.assert_awaited_once_with(ALICE, limit=storage.HISTORY_LIMIT)
        call.answer.assert_awaited_once()
        call.message.answer_document.assert_awaited_once()
        doc = call.message.answer_document.await_args.kwargs["document"]
        self.assertIsInstance(doc, BufferedInputFile)
        self.assertEqual(doc.filename, "antiscam-history.json")
        parsed = json.loads(doc.data)
        self.assertEqual(parsed["record_count"], 2)
        self.assertEqual({row["target"] for row in parsed["checks"]}, {"example.org", "safe.org"})
        for forbidden in ("other-account", "test-private-payment-id", "test_private_name", "sample-secret", str(ALICE), str(BOB)):
            self.assertNotIn(forbidden, doc.data.decode("utf-8"))
        self.assertEqual(await storage.history(ALICE, limit=100), before)
        self.assertEqual((await storage.history(BOB))[0], {"safe": 1})
        self.assertFalse(list(self.directory.glob("*.json")))

    async def test_wrong_actor_group_bot_and_unverified_get_no_document(self):
        for call in (mock_call(actor=BOB), mock_call(chat_id=-500, chat_type=ChatType.GROUP),
                     mock_call(is_bot=True), mock_call(actor=BOB, chat_id=BOB)):
            with self.subTest(actor=call.from_user.id, chat_type=call.message.chat.type):
                with patch.object(storage, "history", new_callable=AsyncMock) as query:
                    await history_export.on_export(call, "ru")
                    query.assert_not_awaited()
                call.message.answer_document.assert_not_awaited()
                self.assertTrue(call.answer.await_args.kwargs.get("show_alert"))

    async def test_chat_history_reuses_private_export_sanitisation(self):
        import main
        await storage.save_user(BOB, "verified", 1)
        await storage.add_check(BOB, "other-account.org", "safe")
        await storage.add_check(ALICE, "https://abc:private-credential@sample.org/private?token=secret", "danger")
        await storage.add_check(ALICE, "QR tg://login", "warning")
        await storage.add_check(ALICE, "folder.example/private-file.pdf", "warning")
        await storage.add_check(ALICE, "Invoice final.pdf", "legacy-unknown")
        for lang in TEXTS:
            with self.subTest(lang=lang):
                call = mock_call()
                call.data = "history"
                with patch.object(main, "show", new_callable=AsyncMock) as show:
                    await main.on_history(call, lang)
                    caption = show.await_args.args[3]
                    keyboard = show.await_args.args[4]
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertIn("sample.org", caption)
                    self.assertIn("Invoice final.pdf", caption)
                    labels = safety_center.COPY[lang]["history_target_labels"]
                    self.assertIn(labels["qr_login"], caption)
                    self.assertIn(labels["redacted"], caption)
                    for forbidden in ("other-account", "private-credential", "token=secret", "private-file", "tg://"):
                        self.assertNotIn(forbidden, caption)
                    callbacks = {b.callback_data for row in keyboard.inline_keyboard for b in row}
                    self.assertIn("history:export", callbacks)
                    self.assertIn("history_clear", callbacks)

    async def test_empty_history_returns_valid_localized_json(self):
        to_check = mock_call()
        await history_export.on_export(to_check, "uk")
        doc = to_check.message.answer_document.await_args.kwargs["document"]
        parsed = json.loads(doc.data)
        self.assertEqual(parsed["record_count"], 0)
        self.assertEqual(parsed["checks"], [])
        self.assertEqual(parsed["verdict_labels"]["danger"], "Небезпечно")


if __name__ == "__main__":
    unittest.main()
