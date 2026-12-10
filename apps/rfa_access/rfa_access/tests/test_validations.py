import unittest

import frappe
from frappe.utils import add_days, nowdate

from rfa_access.tests.helpers import DMITRY, IVAN, MARIA, cleanup_requests, employee_of, make_request


class TestRequestValidation(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cleanup_requests()

	@classmethod
	def tearDownClass(cls):
		cleanup_requests()

	def tearDown(self):
		frappe.set_user("Administrator")

	def _base(self, **kwargs):
		payload = {
			"doctype": "Access Request",
			"employee": employee_of(IVAN),
			"services": [{"service": "Jira"}],
			"valid_until": add_days(nowdate(), 30),
		}
		payload.update(kwargs)
		return frappe.get_doc(payload)

	def test_services_required(self):
		doc = self._base(services=[])
		with self.assertRaises(frappe.ValidationError):
			doc.insert()

	def test_duplicate_services_rejected(self):
		doc = self._base(services=[{"service": "Jira"}, {"service": "Jira"}])
		with self.assertRaises(frappe.ValidationError):
			doc.insert()

	def test_past_valid_until_rejected(self):
		doc = self._base(valid_until=add_days(nowdate(), -1))
		with self.assertRaises(frappe.ValidationError):
			doc.insert()

	def test_inactive_employee_rejected(self):
		employee = employee_of(IVAN)
		frappe.db.set_value("Employee", employee, "status", "Inactive")
		try:
			doc = self._base()
			with self.assertRaises(frappe.ValidationError):
				doc.insert()
		finally:
			frappe.db.set_value("Employee", employee, "status", "Active")

	def test_status_defaults_to_pending(self):
		doc = make_request(IVAN, employee_user=IVAN)
		self.assertEqual(doc.status, "Pending")

	def test_insert_initializes_server_managed_fields(self):
		frappe.set_user(IVAN)
		doc = self._base(status="Approved", approver=DMITRY, decided_by=DMITRY, decided_via="ERPNext")
		doc.insert()
		self.assertEqual((doc.owner, doc.approver, doc.status), (IVAN, MARIA, "Pending"))
		self.assertFalse(doc.decided_by)
		self.assertFalse(doc.decided_via)

	def test_request_cannot_be_edited_after_creation(self):
		doc = make_request(IVAN, employee_user=IVAN)
		doc.valid_until = add_days(doc.valid_until, 1)
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_internal_flag_allows_service_update(self):
		from rfa_access.access_request import internal

		doc = make_request(IVAN, employee_user=IVAN)
		internal.mark_internal()
		try:
			doc.status = "Approved"
			doc.decided_by = "maria@example.local"
			doc.save()
			self.assertEqual(doc.status, "Approved")
		finally:
			internal.clear_internal()
