import unittest

import frappe
from frappe.utils import add_to_date, now_datetime

from rfa_access.access_request import telegram
from rfa_access.access_request.exceptions import TelegramBindError, TelegramRateLimited
from rfa_access.tests.helpers import IVAN, MARIA, cleanup_requests


class TestTelegramBind(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		frappe.db.set_single_value("Access Request Settings", "max_bind_attempts", 5)
		frappe.db.set_single_value("Access Request Settings", "bind_attempt_window_minutes", 10)
		for tid in ("1002", "1003", "9999"):
			telegram.clear_failures(tid)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		for tid in ("1002", "1003", "9999"):
			telegram.clear_failures(tid)

	def _invite(self, user=MARIA, days=14, uses=10):
		return telegram.create_invite(user, days=days, max_uses=uses)

	def test_valid_code_binds_user(self):
		code = self._invite()
		result = telegram.bind(code, "1002", "1002", "private", "maria_manager")
		self.assertEqual(result["result"], "bound")
		binding = frappe.get_doc("Telegram Binding", result["binding"])
		self.assertEqual(binding.user, MARIA)
		self.assertEqual(binding.chat_id, "1002")
		self.assertEqual(frappe.db.get_value("Telegram Invite", code, "used_count"), 1)

	def test_wrong_code_rejected(self):
		self._invite()
		with self.assertRaises(TelegramBindError):
			telegram.bind("ZZZZZZZZZ", "1002", "1002", "private")

	def test_expired_code_rejected(self):
		code = self._invite()
		frappe.db.set_value("Telegram Invite", code, "expires_at", add_to_date(now_datetime(), hours=-1))
		with self.assertRaises(TelegramBindError):
			telegram.bind(code, "1002", "1002", "private")

	def test_exhausted_code_rejected(self):
		code = self._invite(uses=1)
		telegram.bind(code, "1002", "1002", "private")
		with self.assertRaises(TelegramBindError):
			telegram.bind(code, "1003", "1003", "private")

	def test_inactive_code_rejected(self):
		code = self._invite()
		frappe.db.set_value("Telegram Invite", code, "is_active", 0)
		with self.assertRaises(TelegramBindError):
			telegram.bind(code, "1002", "1002", "private")

	def test_invite_for_non_approver_not_created(self):
		from frappe import ValidationError

		with self.assertRaises(ValidationError):
			self._invite(user=IVAN)

	def test_invite_for_non_approver_cannot_be_used(self):
		# приглашение выдано, пока роль была; затем роль убрали
		user = frappe.get_doc("User", IVAN)
		user.append("roles", {"role": "Access Approver"})
		user.save(ignore_permissions=True)
		try:
			code = self._invite(user=IVAN)
		finally:
			user.reload()
			user.remove_roles("Access Approver")
		with self.assertRaises(TelegramBindError):
			telegram.bind(code, "1002", "1002", "private")

	def test_group_chat_rejected(self):
		code = self._invite()
		with self.assertRaises(TelegramBindError):
			telegram.bind(code, "1002", "-100500", "group")

	def test_already_bound_to_other_user_rejected(self):
		from rfa_access.tests.helpers import DMITRY

		code = self._invite(user=MARIA)
		telegram.bind(code, "1002", "1002", "private")
		# приглашение другому пользователю на тот же telegram_user_id
		other = self._invite(user=DMITRY)
		with self.assertRaises(TelegramBindError):
			telegram.bind(other, "1002", "1002", "private")

	def test_rebind_same_user_is_idempotent(self):
		code = self._invite()
		first = telegram.bind(code, "1002", "1002", "private")
		second = telegram.bind(code, "1002", "1002", "private")
		self.assertEqual(second["result"], "already_bound")
		self.assertEqual(second["binding"], first["binding"])
		self.assertEqual(frappe.db.count("Telegram Binding", {"telegram_user_id": "1002", "is_active": 1}), 1)

	def test_code_normalization(self):
		code = self._invite()
		messy = f" {code[:3].lower()}-{code[3:6].lower()} {code[6:].lower()} "
		result = telegram.bind(messy, "1002", "1002", "private")
		self.assertEqual(result["result"], "bound")

	def test_rate_limit_blocks_even_valid_code(self):
		frappe.db.set_single_value("Access Request Settings", "max_bind_attempts", 3)
		code = self._invite()
		for _ in range(3):
			with self.assertRaises(TelegramBindError):
				telegram.bind("AAAAAAAAB", "1002", "1002", "private")
		with self.assertRaises(TelegramRateLimited):
			telegram.bind(code, "1002", "1002", "private")
		# другой telegram_user_id не затронут
		result = telegram.bind(code, "1003", "1003", "private")
		self.assertEqual(result["result"], "bound")

	def test_unbind_makes_binding_inactive(self):
		code = self._invite()
		binding = telegram.bind(code, "1002", "1002", "private")["binding"]
		self.assertEqual(telegram.unbind("1002")["result"], "unbound")
		self.assertFalse(frappe.db.get_value("Telegram Binding", binding, "is_active"))
		self.assertEqual(telegram.unbind("1002")["result"], "already_unbound")
		# новая привязка новым кодом работает
		code2 = self._invite()
		self.assertEqual(telegram.bind(code2, "1002", "1002", "private")["result"], "bound")

	def test_whoami(self):
		self.assertFalse(telegram.whoami("1002")["bound"])
		code = self._invite()
		telegram.bind(code, "1002", "1002", "private")
		info = telegram.whoami("1002")
		self.assertTrue(info["bound"])
		self.assertEqual(info["user"], MARIA)
		self.assertIn("Access Approver", info["roles"])
