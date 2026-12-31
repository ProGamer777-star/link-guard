"""Offline role boundaries, confirmation flow and atomic revocation regression tests."""
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Chat, Message, User

import admin
import admin_roles
import billing
import storage
from test_regressions import ADMIN_ID, USER_ID, TemporaryDatabaseTest, buttons, mock_message


DELEGATE = USER_ID
SECOND = USER_ID + 1
TARGET = USER_ID + 2


def call(actor, data, *, bot=None):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=actor), data=data, message=mock_message(actor),
        answer=AsyncMock(), bot=bot,
    )


def real_callback(actor, data, *, chat_type=ChatType.PRIVATE, chat_id=None):
    return CallbackQuery(
        id="role-test", chat_instance="role-test", data=data,
        from_user=User(id=actor, is_bot=False, first_name="Test"),
        message=Message(message_id=1, date=datetime.now(timezone.utc),
                        chat=Chat(id=actor if chat_id is None else chat_id, type=chat_type)),
    )


class RoleStorageTests(TemporaryDatabaseTest):
    async def test_persistent_id_bound_and_owner_immutable(self):
        self.assertEqual(await admin_roles.role(ADMIN_ID), "owner")
        self.assertIsNone(await admin_roles.role(DELEGATE))
        self.assertTrue(await admin_roles.grant_role(ADMIN_ID, DELEGATE, "@Old_Name"))
        self.assertFalse(await admin_roles.grant_role(ADMIN_ID, DELEGATE, "@Old_Name"))
        await admin_roles.init()
        self.assertEqual(await admin_roles.role(DELEGATE), "admin")
        await storage.record_user_identity(DELEGATE, "Renamed")
        await storage.record_user_identity(SECOND, "Old_Name")
        self.assertEqual(await admin_roles.role(DELEGATE), "admin")
        self.assertIsNone(await admin_roles.role(SECOND))
        self.assertEqual((await admin_roles.list_roles(ADMIN_ID))[0][:2], (DELEGATE, "old_name"))
        for action in (admin_roles.grant_role, admin_roles.revoke_role):
            with self.assertRaises(PermissionError):
                await action(DELEGATE, SECOND)
            with self.assertRaises(ValueError):
                await action(ADMIN_ID, ADMIN_ID)
        with self.assertRaises(PermissionError):
            await admin_roles.list_roles(DELEGATE)
        with patch.object(billing, "ADMIN_ID", SECOND):
            self.assertIsNone(await admin_roles.role(DELEGATE))
            self.assertEqual(await admin_roles.role(SECOND), "owner")

    async def test_revocation_checked_in_award_transaction_and_invalidates_generation(self):
        await admin_roles.grant_role(ADMIN_ID, DELEGATE)
        old_generation = (await admin_roles.access(DELEGATE))[1]
        await admin_roles.grant_premium(DELEGATE, TARGET, 1, "days", generation=old_generation)
        before = await storage.premium_until(TARGET)
        self.assertTrue(await admin_roles.revoke_role(ADMIN_ID, DELEGATE))
        self.assertFalse(await admin_roles.revoke_role(ADMIN_ID, DELEGATE))
        self.assertIsNone(await admin_roles.role(DELEGATE))
        with self.assertRaises(PermissionError):
            await admin_roles.grant_premium(DELEGATE, TARGET, 2, "days")
        await admin_roles.grant_role(ADMIN_ID, DELEGATE)
        with self.assertRaises(PermissionError):
            await admin_roles.grant_premium(DELEGATE, TARGET, 2, "days", generation=old_generation)
        self.assertEqual(await storage.premium_until(TARGET), before)
        new_generation = (await admin_roles.access(DELEGATE))[1]
        self.assertNotEqual(old_generation, new_generation)
        await admin_roles.grant_premium(DELEGATE, TARGET, 2, "days", generation=new_generation)
        self.assertAlmostEqual(await storage.premium_until(TARGET), before + 2 * 86400)


class RolePanelTests(TemporaryDatabaseTest):
    async def test_callback_and_owner_only_action_boundaries(self):
        await admin_roles.grant_role(ADMIN_ID, DELEGATE)
        for data in ("admin", "admin:stats", "admin:grant"):
            allowed, _ = await admin.router.callback_query.check_root_filters(event=real_callback(DELEGATE, data))
            self.assertTrue(allowed, data)
        for data in ("admin:payments", "admin:broadcast", "admin:send", "admin:refund:1",
                     "admin:refundok:1", "admin:roles", "admin:roles:grant", "campaigns:home"):
            allowed, _ = await admin.router.callback_query.check_root_filters(event=real_callback(DELEGATE, data))
            self.assertFalse(allowed, data)
        for event in (real_callback(DELEGATE, "admin:grant", chat_type=ChatType.GROUP, chat_id=-1),
                      real_callback(DELEGATE, "admin:grant", chat_id=TARGET),
                      real_callback(TARGET, "admin:grant")):
            allowed, _ = await admin.router.callback_query.check_root_filters(event=event)
            self.assertFalse(allowed)

        home = call(DELEGATE, "admin")
        await admin.home(home)
        visible = {b.callback_data for b in buttons(home.message.answer.await_args.kwargs["reply_markup"])}
        self.assertEqual(visible, {"admin:stats", "admin:grant", "menu_new"})
        stats = call(DELEGATE, "admin:stats")
        await admin.stats(stats)
        text = stats.message.answer.await_args.args[0]
        self.assertIn("Проверок сегодня", text)
        self.assertNotIn("Звёзд", text)
        self.assertNotIn("💰", text)

        denied = call(DELEGATE, "admin:refundok:1")
        bot = SimpleNamespace(refund_star_payment=AsyncMock())
        await admin.refund(denied, bot)
        bot.refund_star_payment.assert_not_awaited()
        denied.answer.assert_awaited_once()

        await admin_roles.revoke_role(ADMIN_ID, DELEGATE)
        allowed, _ = await admin.router.callback_query.check_root_filters(event=real_callback(DELEGATE, "admin:grant"))
        self.assertFalse(allowed)

    async def test_numeric_grant_then_revoke_requires_owner_confirmation(self):
        await admin.ask_role_input(call(ADMIN_ID, "admin:roles:grant"))
        await admin.handle_input(mock_message(ADMIN_ID, str(DELEGATE)))
        self.assertIsNone(await admin_roles.role(DELEGATE))
        token = admin.state[ADMIN_ID]["role_confirm"]["token"]
        await admin.confirm_role(call(ADMIN_ID, "admin:roles:confirm:" + "x" * 22))
        self.assertIsNone(await admin_roles.role(DELEGATE))
        await admin.confirm_role(call(ADMIN_ID, f"admin:roles:confirm:{token}"))
        self.assertEqual(await admin_roles.role(DELEGATE), "admin")
        await admin.confirm_role(call(ADMIN_ID, f"admin:roles:confirm:{token}"))
        self.assertEqual(len(await admin_roles.list_roles(ADMIN_ID)), 1)

        await admin.ask_input(call(DELEGATE, "admin:grant"))
        await admin.ask_role_input(call(ADMIN_ID, "admin:roles:revoke"))
        await admin.handle_input(mock_message(ADMIN_ID, str(DELEGATE)))
        token = admin.state[ADMIN_ID]["role_confirm"]["token"]
        self.assertTrue(await admin_roles.is_admin(DELEGATE))
        await admin.confirm_role(call(ADMIN_ID, f"admin:roles:confirm:{token}"))
        self.assertFalse(await admin_roles.is_admin(DELEGATE))
        self.assertNotIn(DELEGATE, admin.state)
        self.assertFalse(await admin.handle_input(mock_message(DELEGATE, f"{TARGET} 1d")))
        self.assertEqual(await storage.premium_until(TARGET), 0)

    async def test_unknown_username_picker_and_confirmation_token(self):
        await admin.ask_role_input(call(ADMIN_ID, "admin:roles:grant"))
        bot = SimpleNamespace(get_chat=AsyncMock())
        await admin.handle_input(mock_message(ADMIN_ID, "@New_User", bot=bot))
        pending = admin.state[ADMIN_ID]["grant_share"]
        wrong = SimpleNamespace(request_id=pending["request_id"],
                                users=[SimpleNamespace(user_id=DELEGATE, username="Different")])
        await admin.handle_input(mock_message(ADMIN_ID, bot=bot, users_shared=wrong))
        self.assertIsNone(await admin_roles.role(DELEGATE))
        pending = admin.state[ADMIN_ID]["grant_share"]
        chosen = SimpleNamespace(request_id=pending["request_id"],
                                 users=[SimpleNamespace(user_id=DELEGATE, username="new_user")])
        await admin.handle_input(mock_message(ADMIN_ID, bot=bot, users_shared=chosen))
        self.assertIsNone(await admin_roles.role(DELEGATE))
        token = admin.state[ADMIN_ID]["role_confirm"]["token"]
        await admin.confirm_role(call(ADMIN_ID, f"admin:roles:confirm:{token}"))
        self.assertEqual(await admin_roles.role(DELEGATE), "admin")
        self.assertIsNone(await admin_roles.role(SECOND))
        bot.get_chat.assert_not_awaited()

    async def test_live_username_rechecked_at_confirmation(self):
        await storage.record_user_identity(DELEGATE, "Old_Name")
        await admin.ask_role_input(call(ADMIN_ID, "admin:roles:grant"))
        bot = SimpleNamespace(get_chat=AsyncMock(side_effect=[
            SimpleNamespace(id=DELEGATE, type=ChatType.PRIVATE, username="Old_Name"),
            SimpleNamespace(id=DELEGATE, type=ChatType.PRIVATE, username="Changed"),
        ]))
        await admin.handle_input(mock_message(ADMIN_ID, "@Old_Name", bot=bot))
        token = admin.state[ADMIN_ID]["role_confirm"]["token"]
        await admin.confirm_role(call(ADMIN_ID, f"admin:roles:confirm:{token}", bot=bot))
        self.assertIsNone(await admin_roles.role(DELEGATE))
        self.assertEqual(bot.get_chat.await_count, 2)

    async def test_admin_states_isolated_across_users(self):
        await admin_roles.grant_role(ADMIN_ID, DELEGATE)
        await admin_roles.grant_role(ADMIN_ID, SECOND)
        await admin.ask_input(call(ADMIN_ID, "admin:grant"))
        await admin.ask_input(call(DELEGATE, "admin:grant"))
        await admin.ask_input(call(SECOND, "admin:grant"))
        await admin.reset_state(mock_message(DELEGATE))
        self.assertNotIn(DELEGATE, admin.state)
        self.assertEqual(admin.state[ADMIN_ID]["step"], "grant")
        self.assertEqual(admin.state[SECOND]["step"], "grant")
        await admin.handle_input(mock_message(SECOND, f"{TARGET} 1h"))
        self.assertGreater(await storage.premium_until(TARGET), time.time())
        self.assertEqual(admin.state[ADMIN_ID]["step"], "grant")
        self.assertNotIn(SECOND, admin.state)
