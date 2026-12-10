import unittest

import frappe

from rfa_access.access_request import telegram
from rfa_access.access_request import exceptions as ex
from rfa_access.api import decide_access_request
from rfa_access.tests.helpers import ANNA, DMITRY, IVAN, MARIA, VIEWER, cleanup_requests, make_request

INTEGRATION = "activepieces-svc@example.local"


class TestTelegramDecide(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		frappe.db.delete("Access Request Telegram Message")

	def tearDown(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		frappe.db.delete("Access Request Telegram Message")

	def _bind(self, user, telegram_user_id, chat_id=None):
		doc = telegram.ensure_invite(user)
		code = frappe.db.get_value("Telegram Invite", doc, "code")
		frappe.set_user("Administrator")
		return telegram.bind(code, telegram_user_id, chat_id or telegram_user_id, "private")

	def test_bound_approver_decides_via_telegram(self):
		self._bind(MARIA, "1002")
		request = make_request(IVAN, employee_user=IVAN)
		doc = make_request(IVAN, employee_user=IVAN)

		frappe.set_user(INTEGRATION)
		result = decide_access_request(doc.name, "Approved", telegram_user_id="1002")

		self.assertEqual(result["result"], "applied")
		doc.reload()
		self.assertEqual(doc.status, "Approved")
		self.assertEqual(doc.decided_by, MARIA)
		self.assertEqual(doc.decided_via, "Telegram")

	def test_not_bound_user(self):
		make_request(IVAN, employee_user=IVAN)
		doc = frappe.get_last_doc("Access Request")
		frappe.set_user(INTEGRATION)
		with self.assertRaises(ex.AccessRequestNotBound):
			decide_access_request(doc.name, "Approved", telegram_user_id="5555")

	def test_integration_role_required_for_telegram_channel(self):
		doc = make_request(IVAN, employee_user=IVAN)
		frappe.set_user(IVAN)
		with self.assertRaises(ex.AccessRequestForbidden):
			decide_access_request(doc.name, "Approved", telegram_user_id="1002")

	def test_bound_user_without_role_rejected(self):
		# Иван временно получает роль, привязывается, затем роль снимается
		user = frappe.get_doc("User", IVAN)
		user.append("roles", {"role": "Access Approver"})
		user.save(ignore_permissions=True)
		try:
			self._bind(IVAN, "1001")
		finally:
			user.reload()
			user.remove_roles("Access Approver")
		doc = make_request(ANNA, employee_user=IVAN)
		frappe.set_user(INTEGRATION)
		with self.assertRaises(ex.AccessRequestForbidden):
			decide_access_request(doc.name, "Approved", telegram_user_id="1001")

	def test_bound_non_approver_of_request(self):
		self._bind(DMITRY, "1003")
		doc = make_request(IVAN, employee_user=IVAN)  # approver = maria
		frappe.set_user(INTEGRATION)
		with self.assertRaises(ex.AccessRequestNotApprover):
			decide_access_request(doc.name, "Approved", telegram_user_id="1003")

	def test_author_bound_cannot_decide_own_request(self):
		self._bind(DMITRY, "1003")
		self._bind(MARIA, "1002")
		doc = make_request(MARIA, employee_user=IVAN)  # approver = dmitry
		self.assertEqual(doc.approver, DMITRY)

		# Мария — автор, решать не может
		frappe.set_user(INTEGRATION)
		with self.assertRaises(ex.AccessRequestSelfDecision):
			decide_access_request(doc.name, "Approved", telegram_user_id="1002")

		# Дмитрий — назначенный согласующий
		frappe.set_user(INTEGRATION)
		result = decide_access_request(doc.name, "Rejected", telegram_user_id="1003")
		self.assertEqual(result["result"], "applied")
		doc.reload()
		self.assertEqual(doc.decided_by, DMITRY)

	def test_disabled_user_binding_rejected(self):
		self._bind(MARIA, "1002")
		doc = make_request(IVAN, employee_user=IVAN)
		frappe.db.set_value("User", MARIA, "enabled", 0)
		try:
			frappe.set_user(INTEGRATION)
			with self.assertRaises(ex.AccessRequestForbidden):
				decide_access_request(doc.name, "Approved", telegram_user_id="1002")
		finally:
			frappe.db.set_value("User", MARIA, "enabled", 1)

	def test_repeat_decision_already_applied(self):
		self._bind(MARIA, "1002")
		doc = make_request(IVAN, employee_user=IVAN)
		frappe.set_user(INTEGRATION)
		decide_access_request(doc.name, "Approved", telegram_user_id="1002")
		frappe.set_user(INTEGRATION)
		result = decide_access_request(doc.name, "Approved", telegram_user_id="1002")
		self.assertEqual(result["result"], "already_applied")

	def test_two_bindings_two_messages(self):
		self._bind(MARIA, "1002", "1002")
		self._bind(MARIA, "1003", "1003")
		doc = make_request(IVAN, employee_user=IVAN)

		info = telegram.prepare_notification(doc.name)
		self.assertEqual(sorted(info["chat_ids"]), ["1002", "1003"])
		self.assertEqual(info["message"]["name"], doc.name)
		self.assertEqual(set(info["message"]), {"name", "employee", "services", "valid_until", "author"})

		for chat_id in info["chat_ids"]:
			telegram.register_message(doc.name, chat_id, f"msg-{chat_id}")
		messages = telegram.get_messages(doc.name)["messages"]
		self.assertEqual(len(messages), 2)

	def test_no_recipients_adds_comment(self):
		doc = make_request(IVAN, employee_user=IVAN)
		info = telegram.prepare_notification(doc.name)
		self.assertEqual(info["chat_ids"], [])
		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Access Request", "reference_name": doc.name},
			pluck="content",
		)
		self.assertTrue(any("Нет привязанного Telegram" in (c or "") for c in comments))

	def test_unbind_stops_notifications_and_decisions(self):
		self._bind(MARIA, "1002")
		telegram.unbind("1002")
		doc = make_request(IVAN, employee_user=IVAN)
		self.assertEqual(telegram.prepare_notification(doc.name)["chat_ids"], [])
		frappe.set_user(INTEGRATION)
		with self.assertRaises(ex.AccessRequestNotBound):
			decide_access_request(doc.name, "Approved", telegram_user_id="1002")


class TestTelegramPermissions(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		code = frappe.get_doc(
			{
				"doctype": "Telegram Invite",
				"user": MARIA,
				"expires_at": frappe.utils.add_to_date(frappe.utils.now_datetime(), days=1),
				"max_uses": 1,
			}
		).insert(ignore_permissions=True)
		self.code = code.name
		self.binding = telegram.bind(self.code, "1002", "1002", "private")["binding"]

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		cleanup_requests()

	def test_other_roles_cannot_read_invites_or_bindings(self):
		for user in (MARIA, VIEWER, IVAN, ANNA, "activepieces-svc@example.local"):
			frappe.set_user(user)
			# v16 выбрасывает PermissionError уже на этапе построения списка
			for doctype in ("Telegram Invite", "Telegram Binding"):
				try:
					rows = frappe.get_list(doctype)
				except frappe.PermissionError:
					rows = []
				self.assertEqual(rows, [], f"{user} видит {doctype}")
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("Telegram Invite", self.code).check_permission("read")
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("Telegram Binding", self.binding).check_permission("read")

	def test_methods_require_integration_role(self):
		doc = make_request(IVAN, employee_user=IVAN)
		frappe.set_user(MARIA)
		from rfa_access.api import prepare_notification, telegram_unbind, telegram_whoami

		for call in (
			lambda: telegram_whoami("1002"),
			lambda: telegram_unbind("1002"),
			lambda: prepare_notification(doc.name),
		):
			with self.assertRaises(ex.AccessRequestForbidden):
				call()
