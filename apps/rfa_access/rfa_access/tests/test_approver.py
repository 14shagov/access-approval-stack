import unittest

import frappe

from rfa_access.tests.helpers import ANNA, DMITRY, IVAN, MARIA, cleanup_requests, employee_of, make_request


class TestApproverSelection(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cleanup_requests()

	@classmethod
	def tearDownClass(cls):
		cleanup_requests()

	def tearDown(self):
		frappe.set_user("Administrator")
		# восстанавливаем цепочку руководителей
		maria = employee_of(MARIA)
		if frappe.db.get_value("Employee", maria, "reports_to") != employee_of(DMITRY):
			frappe.db.set_value("Employee", maria, "reports_to", employee_of(DMITRY))
		dmitry = employee_of(DMITRY)
		if frappe.db.get_value("Employee", dmitry, "reports_to"):
			frappe.db.set_value("Employee", dmitry, "reports_to", None)

	def test_requester_gets_manager(self):
		doc = make_request(IVAN, employee_user=IVAN)
		self.assertEqual(doc.approver, MARIA)

	def test_manager_author_gets_upper_manager(self):
		doc = make_request(MARIA, employee_user=IVAN)
		self.assertEqual(doc.approver, DMITRY)

	def test_target_employee_is_skipped(self):
		# Анна просит доступ для Марии: Мария — и руководитель, и сотрудник заявки.
		doc = make_request(ANNA, employee_user=MARIA)
		self.assertEqual(doc.approver, DMITRY)

	def test_no_suitable_approver_raises(self):
		users = [frappe.get_doc("User", MARIA), frappe.get_doc("User", DMITRY)]
		for user in users:
			user.remove_roles("Access Approver")
		frappe.db.set_single_value("Access Request Settings", "fallback_approver", None)
		try:
			with self.assertRaises(frappe.ValidationError):
				make_request(IVAN, employee_user=IVAN)
		finally:
			frappe.db.set_single_value("Access Request Settings", "fallback_approver", DMITRY)
			for user in users:
				user.reload()
				if "Access Approver" not in [row.role for row in user.roles]:
					user.append("roles", {"role": "Access Approver"})
					user.save(ignore_permissions=True)

	def test_cycle_in_reports_to_raises(self):
		ivan = employee_of(IVAN)
		original = frappe.db.get_value("Employee", ivan, "reports_to")
		frappe.db.set_value("Employee", ivan, "reports_to", ivan)
		try:
			with self.assertRaises(frappe.ValidationError):
				make_request(IVAN, employee_user=ANNA)
		finally:
			frappe.db.set_value("Employee", ivan, "reports_to", original)

	def test_fallback_equal_to_author_raises(self):
		frappe.db.set_single_value("Access Request Settings", "fallback_approver", DMITRY)
		try:
			with self.assertRaises(frappe.ValidationError):
				make_request(DMITRY, employee_user=ANNA)
		finally:
			frappe.db.set_single_value("Access Request Settings", "fallback_approver", DMITRY)

	def test_approver_is_read_only_field(self):
		doc = make_request(IVAN, employee_user=IVAN)
		self.assertEqual(doc.approver, MARIA)
		doc.set("approver", DMITRY)
		with self.assertRaises(frappe.ValidationError):
			doc.save()
