import os
import unittest

import frappe

from rfa_access.setup.install import (
	DEMO_NEWCOMERS,
	PASSWORD_ENV,
	TEST_USERS,
	create_default_data,
	ensure_timezone,
	sync_passwords,
)


class TestSetupIdempotency(unittest.TestCase):
	def test_create_default_data_is_idempotent(self):
		create_default_data()
		users_after_first = frappe.get_all(
			"User", filters={"name": ["like", "%@example.local"]}, pluck="name"
		)
		employees_after_first = frappe.get_all("Employee", pluck="name")

		create_default_data()

		users_after_second = frappe.get_all(
			"User", filters={"name": ["like", "%@example.local"]}, pluck="name"
		)
		employees_after_second = frappe.get_all("Employee", pluck="name")

		self.assertEqual(sorted(users_after_first), sorted(users_after_second))
		self.assertEqual(sorted(employees_after_first), sorted(employees_after_second))
		self.assertEqual(len(users_after_second), len(TEST_USERS))
		self.assertEqual(len(employees_after_second), 4 + len(DEMO_NEWCOMERS))
		manager = frappe.db.get_value("Employee", {"user_id": "maria@example.local"}, "name")
		for first, last, _gender in DEMO_NEWCOMERS:
			rows = frappe.get_all("Employee", filters={"employee_name": f"{first} {last}"},
				fields=["user_id", "reports_to", "status"])
			self.assertEqual(len(rows), 1)
			self.assertFalse(rows[0].user_id)
			self.assertEqual((rows[0].reports_to, rows[0].status), (manager, "Active"))
		self.assertEqual(
			frappe.db.get_single_value("Access Request Settings", "fallback_approver"),
			"dmitry@example.local",
		)

	def test_timezone_does_not_require_language_or_override_a_personal_zone(self):
		from frappe.core.doctype.system_settings.system_settings import clear_system_settings_cache

		frappe.db.savepoint("rfa_timezone")
		try:
			frappe.db.set_single_value("System Settings", "language", "")
			frappe.db.set_single_value("System Settings", "time_zone", "Asia/Kolkata")
			frappe.db.set_value("User", "ivan@example.local", "time_zone", "Asia/Kolkata")
			frappe.db.set_value("User", "maria@example.local", "time_zone", "Europe/Berlin")
			clear_system_settings_cache()
			frappe.local.system_settings = None
			self.assertEqual(frappe.utils.get_system_timezone(), "Asia/Kolkata")
			for _ in range(2):
				self.assertEqual(ensure_timezone("Europe/Moscow"), "Europe/Moscow")
				self.assertEqual(frappe.utils.get_system_timezone(), "Europe/Moscow")
			self.assertEqual(frappe.db.get_single_value("System Settings", "language"), "")
			self.assertEqual(frappe.db.get_value("User", "ivan@example.local", "time_zone"), "Europe/Moscow")
			self.assertEqual(frappe.db.get_value("User", "maria@example.local", "time_zone"), "Europe/Berlin")
		finally:
			frappe.db.rollback(save_point="rfa_timezone")
			frappe.clear_cache()
			clear_system_settings_cache()
			frappe.local.system_settings = None

	def test_second_run_keeps_password_valid(self):
		from frappe.utils.password import check_password

		email = "ivan@example.local"
		env_name = PASSWORD_ENV[email]
		previous = os.environ.get(env_name)
		os.environ[env_name] = "First#Pass123"
		try:
			sync_passwords()
			self.assertTrue(check_password(email, "First#Pass123"))

			# повторная настройка не сбрасывает пароль
			create_default_data()
			sync_passwords()
			self.assertTrue(check_password(email, "First#Pass123"))

			# новое значение переменной меняет пароль
			os.environ[env_name] = "Second#Pass456"
			sync_passwords()
			self.assertTrue(check_password(email, "Second#Pass456"))
		finally:
			if previous is None:
				os.environ.pop(env_name, None)
			else:
				os.environ[env_name] = previous
