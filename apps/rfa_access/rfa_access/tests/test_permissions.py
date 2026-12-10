import unittest

import frappe
from frappe.desk.search import search_link

from rfa_access.access_request.employee import search_employees
from rfa_access.access_request.exceptions import AccessRequestSelfDecision
from rfa_access.access_request.permissions import add_comment
from rfa_access.api import decide_access_request
from rfa_access.tests.helpers import ANNA, DMITRY, IVAN, MARIA, SERVICE, VIEWER, cleanup_requests, make_request


class TestRequestPermissions(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cleanup_requests()
		cls.ivan_request = make_request(IVAN, employee_user=IVAN, services=("Jira", "Почта"))
		cls.anna_request = make_request(ANNA, employee_user=ANNA, services=("GitLab",))

	@classmethod
	def tearDownClass(cls):
		cleanup_requests()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_requester_sees_only_own(self):
		frappe.set_user(IVAN)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(self.ivan_request.name, names)
		self.assertNotIn(self.anna_request.name, names)

	def test_requester_cannot_read_foreign_request_directly(self):
		frappe.set_user(IVAN)
		doc = frappe.get_doc("Access Request", self.anna_request.name)
		self.assertFalse(frappe.has_permission("Access Request", "read", doc=doc))

	def test_anna_does_not_see_ivan_requests(self):
		frappe.set_user(ANNA)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(self.anna_request.name, names)
		self.assertNotIn(self.ivan_request.name, names)

	def test_viewer_sees_all_but_cannot_modify(self):
		frappe.set_user(VIEWER)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(self.ivan_request.name, names)
		self.assertIn(self.anna_request.name, names)
		doc = frappe.get_doc("Access Request", self.ivan_request.name)
		self.assertTrue(frappe.has_permission("Access Request", "read", doc=doc))
		self.assertFalse(frappe.has_permission("Access Request", "write", doc=doc))
		self.assertFalse(frappe.has_permission("Access Request", "delete", doc=doc))

	def test_approver_sees_only_assigned(self):
		frappe.set_user(MARIA)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(self.ivan_request.name, names)
		self.assertIn(self.anna_request.name, names)

		frappe.set_user(DMITRY)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertNotIn(self.ivan_request.name, names)

	def test_approver_can_read_own_request_but_cannot_decide_it(self):
		maria_request = make_request(MARIA, employee_user=ANNA, services=("1С",))
		self.assertEqual(maria_request.approver, DMITRY)

		frappe.set_user(MARIA)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(maria_request.name, names)
		self.assertTrue(frappe.has_permission("Access Request", "read", doc=maria_request))
		self.assertFalse(frappe.has_permission("Access Request", "write", doc=maria_request))
		with self.assertRaises(AccessRequestSelfDecision):
			decide_access_request(maria_request.name, "Approved")
		self.assertEqual(frappe.db.get_value("Access Request", maria_request.name, "status"), "Pending")

		frappe.set_user(DMITRY)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(maria_request.name, names)

		frappe.set_user(IVAN)
		self.assertNotIn(maria_request.name, frappe.get_list("Access Request", pluck="name"))
		self.assertFalse(frappe.has_permission("Access Request", "read", doc=maria_request))

	def test_can_create_without_doctype_write_permission(self):
		for user in (IVAN, MARIA):
			frappe.set_user(user)
			self.assertTrue(frappe.has_permission("Access Request", "create"))
			self.assertFalse(frappe.has_permission("Access Request", "write"))

	def test_employee_picker_returns_name_and_id_without_employee_document(self):
		frappe.set_user(IVAN)
		rows = search_link("Employee", "Олег Петров", query=f"{search_employees.__module__}.search_employees")
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["label"], "Олег Петров")
		self.assertEqual(rows[0]["description"], rows[0]["value"])
		self.assertEqual(set(rows[0]), {"label", "description", "value"})
		employee = frappe.get_doc("Employee", rows[0]["value"])
		self.assertFalse(frappe.has_permission("Employee", "read", doc=employee))

	def test_viewer_cannot_comment_via_desk(self):
		frappe.set_user(VIEWER)
		with self.assertRaises(frappe.PermissionError):
			add_comment("Access Request", self.ivan_request.name, "Test", VIEWER, "Viewer")
		for comment_type in ("Comment", "Info"):
			with self.subTest(comment_type=comment_type), self.assertRaises(frappe.PermissionError):
				frappe.get_doc({
					"doctype": "Comment", "comment_type": comment_type, "reference_doctype": "Access Request",
					"reference_name": self.ivan_request.name, "content": "Test",
				}).insert(ignore_permissions=True)

	def test_requester_cannot_change_status(self):
		frappe.set_user(IVAN)
		doc = frappe.get_doc("Access Request", self.ivan_request.name)
		doc.status = "Approved"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_requester_cannot_delete(self):
		frappe.set_user(IVAN)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Access Request", self.ivan_request.name)

	def test_integration_user_reads_all_and_writes_nothing(self):
		frappe.set_user(SERVICE)
		names = frappe.get_list("Access Request", pluck="name")
		self.assertIn(self.ivan_request.name, names)
		doc = frappe.get_doc("Access Request", self.ivan_request.name)
		self.assertTrue(frappe.has_permission("Access Request", "read", doc=doc))
		self.assertFalse(frappe.has_permission("Access Request", "write", doc=doc))
