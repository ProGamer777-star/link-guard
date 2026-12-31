"""Offline checks for a compact, fully reachable private AntiScam menu."""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import billing
import main
import safety_center
from texts import TEXTS


HUBS = ("checks", "protection", "account_hub", "helpdesk", "settings")


def buttons(markup):
    return [button for row in markup.inline_keyboard for button in row]


def walk(lang, admin=False):
    """Minimum tap count for every action displayed by the screen navigation graph."""
    queue = deque([("menu", 0)])
    seen = set()
    dist = {}
    while queue:
        name, depth = queue.popleft()
        if name in seen:
            continue
        seen.add(name)
        _, _, markup = main.screen(name, lang, admin_button=admin)
        for button in buttons(markup):
            action = button.callback_data or button.url
            dist.setdefault(action, depth + 1)
            if action.startswith("screen:"):
                queue.append((action.removeprefix("screen:"), depth + 1))
    return dist


class GroupedMenuTests(unittest.TestCase):
    def test_mobile_navigation_is_compact_and_labels_are_translated(self):
        for lang in TEXTS:
            with self.subTest(lang=lang), patch.object(billing, "PRICE", 20):
                for is_admin in (False, True):
                    _, caption, markup = main.screen("menu", lang, admin_button=is_admin,
                                                     status_text="7 / 30", referral_text="4 / 5")
                    self.assertIn("7 / 30", caption)
                    self.assertIn("4 / 5", caption)
                    self.assertIn("https://t.me/wodazu", caption)
                    self.assertIn("https://t.me/vkshu", caption)
                    self.assertLessEqual(len(markup.inline_keyboard), 4)
                    self.assertTrue(all(len(row) <= 2 for row in markup.inline_keyboard))
                    self.assertEqual({b.callback_data for b in buttons(markup)},
                                     {f"screen:{hub}" for hub in HUBS} | ({"admin"} if is_admin else set()))
                for hub in HUBS:
                    asset, caption, markup = main.screen(hub, lang)
                    self.assertTrue((main.ASSETS / lang / f"{asset}.jpg").is_file(), hub)
                    self.assertLessEqual(len(caption.encode("utf-16-le")) // 2, 1024)
                    self.assertLessEqual(len(buttons(markup)), 5, hub)
                    self.assertEqual([b.callback_data for b in markup.inline_keyboard[-1]], ["screen:menu"])
                    self.assertEqual(len({b.text for b in buttons(markup)}), len(buttons(markup)))
                    for b in buttons(markup):
                        self.assertTrue(b.text.strip(), hub)
                        self.assertLessEqual(len(b.callback_data.encode()), 64, hub)
                    if lang != "en":
                        self.assertNotEqual(caption, main.screen(hub, "en")[1])

    def test_existing_actions_and_legal_docs_reachable_in_three_taps(self):
        expected = {
            "screen:link", "screen:file", "screen:qr", "screen:scam", "screen:connect",
            "screen:safety", "screen:guide", "screen:credits", "screen:lang", "screen:help",
            "history", "history:export", "history_clear", "mode", "quiz:0:0", "reviews:home",
            "invite", "support:home", "campaigns:news", "terms", "legal:terms", "legal:privacy",
            *{f"safety:incident:{topic}:0" for topic in safety_center.TOPICS},
            *{f"lang:{locale}" for locale in TEXTS}, "https://t.me/wodazu", "https://t.me/vkshu",
        }
        for lang in TEXTS:
            with self.subTest(lang=lang), patch.object(main, "bot_username", "test_bot"):
                for price in (0, 100):
                    with patch.object(billing, "PRICE", price):
                        found = walk(lang)
                        for action in (expected | {f"guide:{i}" for i in range(len(TEXTS[lang]["guides"]))}
                                       | {"https://t.me/test_bot?startgroup=true"}):
                            self.assertLessEqual(found.get(action, 99), 3, action)
                        self.assertNotIn("admin", found)
                        self.assertEqual("premium" in found, price > 0)
                        if price:
                            self.assertEqual(found["premium"], 2)

    def test_detail_back_returns_to_the_correct_category(self):
        parents = {"link":"checks", "file":"checks", "qr":"checks", "scam":"checks",
                   "guide":"protection", "connect":"protection", "safety":"protection",
                   "help":"helpdesk", "credits":"helpdesk", "privacy":"account_hub", "lang":"settings"}
        for lang in TEXTS:
            for detail, category in parents.items():
                with self.subTest(lang=lang, detail=detail):
                    row = main.screen(detail, lang)[2].inline_keyboard[-1]
                    self.assertEqual([b.callback_data for b in row], [f"screen:{category}", "screen:menu"])


class MenuRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_buttons_have_a_real_callback_handler_not_the_fallback(self):
        # Resolve aiogram's real filters without invoking Telegram methods or mutating state.
        handlers = [handler for router in main.dp.chain_tail for handler in router.callback_query.handlers]
        with patch.object(billing, "PRICE", 20):
            for action in walk("ru", admin=True):
                if action.startswith("https://"):
                    continue
                call = SimpleNamespace(data=action)
                for handler in handlers:
                    matched, _ = await handler.check(call)
                    if matched:
                        self.assertIsNot(handler.callback, main.unknown_callback, action)
                        break
                else:
                    self.fail(f"No callback handler for {action!r}")

    async def test_static_categories_do_not_query_subscription_or_roles(self):
        with patch.object(billing, "account_status", AsyncMock()) as status, \
             patch.object(billing, "is_premium", AsyncMock()) as premium, \
             patch.object(main.admin_roles, "is_admin", AsyncMock()) as admin, \
             patch.object(main.storage, "get_alert_mode", AsyncMock()) as mode:
            for hub in ("checks", "protection", "helpdesk", "settings"):
                self.assertEqual((await main.screen_for(101, hub, "ru"))[1], main.screen(hub, "ru")[1])
        for method in (status, premium, admin, mode):
            method.assert_not_awaited()
