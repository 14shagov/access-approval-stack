import unittest

import frappe

from rfa_access.access_request import exceptions as ex, telegram
from rfa_access.api import decide_access_request, telegram_pending, telegram_whoami
from rfa_access.tests.helpers import IVAN, MARIA, SERVICE, cleanup_requests, make_request


class TestTelegramPending(unittest.TestCase):
	def setUp(self):
		self.addCleanup(self._cleanup)
		self._cleanup()

	def _cleanup(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Access Request Telegram Message")
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")
		cleanup_requests()
		for telegram_id in ("1201", "1202"):
			telegram.clear_failures(telegram_id)

	def _bind(self, telegram_id="1201"):
		frappe.set_user("Administrator")
		code = telegram.create_invite(MARIA)
		frappe.set_user(SERVICE)
		return telegram.bind(code, telegram_id, telegram_id, "private")

	def test_request_created_without_binding_is_pending_after_bind(self):
		doc = make_request(IVAN)
		own = make_request(MARIA)
		self.assertEqual(doc.approver, MARIA)
		self.assertNotEqual(own.approver, MARIA)

		frappe.set_user(SERVICE)
		self.assertEqual(telegram.prepare_notification(doc.name)["chat_ids"], [])
		self.assertFalse(telegram_whoami("1201")["bound"])
		self._bind()
		self.assertEqual(telegram_whoami("1201")["pending_requests"], 1)
		for undelivered in (False, True):
			items = telegram_pending("1201", "1201", undelivered=undelivered)["requests"]
			self.assertEqual([item["name"] for item in items], [doc.name])
			self.assertEqual(items[0]["services"], ["Jira"])
		self.assertEqual(telegram.get_messages(doc.name)["messages"], [])

	def test_sent_cards_are_listed_but_not_resent_to_that_chat(self):
		doc = make_request(IVAN)
		self._bind()
		self._bind("1202")
		telegram.register_message(doc.name, "1201", "33")

		self.assertEqual(telegram_pending("1201", "1201")["requests"][0]["name"], doc.name)
		self.assertEqual(telegram_pending("1201", "1201", undelivered=True)["requests"], [])
		self.assertEqual(telegram_pending("1202", "1202", undelivered=True)["requests"][0]["name"], doc.name)
		self.assertEqual(telegram_whoami("1201")["pending_requests"], 1)
		telegram.unbind("1201")
		self._bind()
		self.assertEqual(telegram_pending("1201", "1201", undelivered=True)["requests"], [])

	def test_notify_and_backlog_share_one_delivery_lease_per_chat(self):
		doc = make_request(IVAN)
		self._bind()
		self._bind("1202")
		for chat_id in ("1201", "1202"):
			self.addCleanup(frappe.cache.delete_value, telegram._delivery_key(doc.name, chat_id))
		self.assertFalse(telegram.claim_notification(doc.name, "9999")["claimed"])
		self.assertTrue(telegram.claim_notification(doc.name, "1201")["claimed"])
		self.assertEqual(telegram.claim_notification(doc.name, "1201")["reason"], "busy")
		self.assertTrue(telegram.claim_notification(doc.name, "1202")["claimed"])
		telegram.register_message(doc.name, "1201", "33")
		self.assertEqual(telegram.claim_notification(doc.name, "1201")["reason"], "sent")

	def test_closed_request_is_not_listed_or_counted(self):
		doc = make_request(IVAN)
		self._bind()
		frappe.set_user(MARIA)
		decide_access_request(doc.name, "Approved")
		frappe.set_user(SERVICE)
		self.assertEqual(telegram_whoami("1201")["pending_requests"], 0)
		self.assertEqual(telegram_pending("1201", "1201")["requests"], [])

	def test_listing_requires_service_account_and_active_approver_in_same_chat(self):
		make_request(IVAN)
		self._bind()
		self.assertFalse(telegram_pending("1201", "1202")["bound"])
		frappe.set_user(MARIA)
		with self.assertRaises(ex.AccessRequestForbidden):
			telegram_pending("1201", "1201")
		frappe.set_user("Administrator")
		frappe.db.set_value("User", MARIA, "enabled", 0)
		try:
			frappe.set_user(SERVICE)
			with self.assertRaises(ex.AccessRequestForbidden):
				telegram_pending("1201", "1201")
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_value("User", MARIA, "enabled", 1)

	def test_backlog_limit_and_pending_pagination(self):
		docs = [make_request(IVAN).name for _ in range(11)]
		self._bind()
		first = telegram_pending("1201", "1201", undelivered=True)
		self.assertEqual([row["name"] for row in first["requests"]], docs[:10])
		self.assertTrue(first["has_more"])
		next_page = telegram_pending("1201", "1201", page=2)
		self.assertEqual([row["name"] for row in next_page["requests"]], docs[10:])
		self.assertFalse(next_page["has_more"])
