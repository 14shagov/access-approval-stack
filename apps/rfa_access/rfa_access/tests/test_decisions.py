import unittest

import frappe

from rfa_access.access_request import internal
from rfa_access.access_request.decisions import apply_decision
from rfa_access.access_request.exceptions import (
	AccessRequestAlreadyDecided,
	AccessRequestDecisionError,
	AccessRequestForbidden,
	AccessRequestNotApprover,
	AccessRequestNotFound,
	AccessRequestSelfDecision,
)
from rfa_access.tests.helpers import ANNA, DMITRY, IVAN, MARIA, VIEWER, cleanup_requests, employee_of, make_request


class TestDecideAccessRequest(unittest.TestCase):
	def setUp(self):
		cleanup_requests()
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.commit()

	def _pending_for_ivan(self):
		return make_request(IVAN, employee_user=IVAN, services=("Jira", "Почта"))

	def test_approve_sets_fields_history_and_comment(self):
		doc = self._pending_for_ivan()
		versions_before = frappe.get_all("Version", filters={"docname": doc.name}, pluck="name")

		result = apply_decision(doc.name, "Approved", MARIA, via="ERPNext")

		self.assertEqual(result["result"], "applied")
		doc.reload()
		self.assertEqual(doc.status, "Approved")
		self.assertEqual(doc.decided_by, MARIA)
		self.assertEqual(doc.decided_via, "ERPNext")
		self.assertTrue(doc.decided_at)

		versions_after = frappe.get_all("Version", filters={"docname": doc.name}, pluck="name")
		self.assertGreater(len(versions_after), len(versions_before))
		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Access Request", "reference_name": doc.name},
			fields=["content"],
		)
		self.assertTrue(any("Согласовано" in (row.content or "") for row in comments))

	def test_reject_with_comment(self):
		doc = self._pending_for_ivan()
		apply_decision(doc.name, "Rejected", MARIA, comment="Нет оснований", via="ERPNext")
		doc.reload()
		self.assertEqual(doc.status, "Rejected")
		self.assertEqual(doc.decision_comment, "Нет оснований")
		self.assertEqual(doc.decided_by, MARIA)

	def test_user_without_role_denied_before_author_check(self):
		# Порядок проверок из задания: сначала роль согласующего, потом статус, потом автор.
		doc = self._pending_for_ivan()
		with self.assertRaises(AccessRequestForbidden):
			apply_decision(doc.name, "Approved", IVAN)

	def test_author_with_role_cannot_decide_own_request(self):
		doc = self._pending_for_ivan()
		user = frappe.get_doc("User", IVAN)
		user.append("roles", {"role": "Access Approver"})
		user.save(ignore_permissions=True)
		try:
			with self.assertRaises(AccessRequestSelfDecision):
				apply_decision(doc.name, "Approved", IVAN)
		finally:
			user.reload()
			user.remove_roles("Access Approver")

	def test_approver_author_request_goes_upper(self):
		doc = make_request(MARIA, employee_user=IVAN)
		self.assertEqual(doc.approver, DMITRY)
		with self.assertRaises(AccessRequestSelfDecision):
			apply_decision(doc.name, "Approved", MARIA)
		result = apply_decision(doc.name, "Approved", DMITRY)
		self.assertEqual(result["result"], "applied")

	def test_non_approver_of_request_denied(self):
		doc = self._pending_for_ivan()
		with self.assertRaises(AccessRequestNotApprover):
			apply_decision(doc.name, "Approved", DMITRY)

	def test_user_without_approver_role_denied(self):
		doc = self._pending_for_ivan()
		for user in (ANNA, VIEWER):
			with self.assertRaises(AccessRequestForbidden):
				apply_decision(doc.name, "Approved", user)

	def test_disabled_user_denied(self):
		doc = self._pending_for_ivan()
		frappe.db.set_value("User", MARIA, "enabled", 0)
		try:
			with self.assertRaises(AccessRequestForbidden):
				apply_decision(doc.name, "Approved", MARIA)
		finally:
			frappe.db.set_value("User", MARIA, "enabled", 1)

	def test_employee_in_request_cannot_decide(self):
		doc = make_request(IVAN, employee_user=MARIA)
		self.assertEqual(doc.approver, DMITRY)
		with self.assertRaises(AccessRequestSelfDecision):
			apply_decision(doc.name, "Approved", MARIA)

	def test_repeat_same_actor_same_decision_is_idempotent(self):
		doc = self._pending_for_ivan()
		first = apply_decision(doc.name, "Approved", MARIA)
		self.assertEqual(first["result"], "applied")
		decided_at = frappe.db.get_value("Access Request", doc.name, "decided_at")

		second = apply_decision(doc.name, "Approved", MARIA)
		self.assertEqual(second["result"], "already_applied")
		self.assertEqual(frappe.db.get_value("Access Request", doc.name, "decided_at"), decided_at)

	def test_opposite_decision_denied(self):
		doc = self._pending_for_ivan()
		apply_decision(doc.name, "Approved", MARIA)
		with self.assertRaises(AccessRequestAlreadyDecided):
			apply_decision(doc.name, "Rejected", MARIA)

	def test_other_actor_after_decision_denied(self):
		doc = self._pending_for_ivan()
		apply_decision(doc.name, "Approved", MARIA)
		with self.assertRaises(AccessRequestAlreadyDecided):
			apply_decision(doc.name, "Approved", DMITRY)

	def test_invalid_decision(self):
		doc = self._pending_for_ivan()
		with self.assertRaises(AccessRequestDecisionError):
			apply_decision(doc.name, "Maybe", MARIA)

	def test_missing_request(self):
		with self.assertRaises(AccessRequestNotFound):
			apply_decision("ACC-999999", "Approved", MARIA)

	def test_telegram_channel_requires_integration_role(self):
		from rfa_access.api import decide_access_request

		doc = self._pending_for_ivan()
		frappe.set_user(IVAN)
		with self.assertRaises(AccessRequestForbidden):
			decide_access_request(doc.name, "Approved", telegram_user_id="1002")

	def test_telegram_channel_reporting_not_bound(self):
		# С этапа 9 канал включён: без привязки возвращается NotBound.
		from rfa_access.access_request.exceptions import AccessRequestNotBound
		from rfa_access.api import decide_access_request

		doc = self._pending_for_ivan()
		frappe.set_user("activepieces-svc@example.local")
		with self.assertRaises(AccessRequestNotBound):
			decide_access_request(doc.name, "Approved", telegram_user_id="7777")


class TestWriteBypasses(unittest.TestCase):
	def setUp(self):
		cleanup_requests()
		frappe.db.commit()
		self.doc = make_request(IVAN, employee_user=IVAN)

	def tearDown(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.commit()

	def test_direct_update_denied_for_all_roles(self):
		for user in (IVAN, MARIA, VIEWER, "activepieces-svc@example.local"):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				frappe.client.set_value("Access Request", self.doc.name, "status", "Approved")

	def test_direct_save_denied_for_requester(self):
		frappe.set_user(IVAN)
		doc = frappe.get_doc("Access Request", self.doc.name)
		doc.status = "Approved"
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			doc.save()

	def test_delete_denied(self):
		for user in (IVAN, VIEWER):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				frappe.client.delete("Access Request", self.doc.name)
