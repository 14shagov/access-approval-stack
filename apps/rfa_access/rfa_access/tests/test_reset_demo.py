import unittest
from unittest.mock import patch

import frappe

from rfa_access.reset_demo import reset_demo
from rfa_access.setup.webhook import WEBHOOK_NAME


class TestResetDemo(unittest.TestCase):
	def setUp(self):
		frappe.db.savepoint("test_reset_fixture")
		self.addCleanup(frappe.db.rollback, save_point="test_reset_fixture")
		self.baseline = reset_demo()
		request = self._record("Access Request")
		self.targets = (
			request,
			self._record("Access Request Service", parent=request.name, parenttype=request.doctype, parentfield="services"),
			self._record("Access Request Telegram Message", request=request.name),
			self._record("Webhook Request Log", webhook=WEBHOOK_NAME, reference_doctype=request.doctype, reference_document=request.name),
			self._record("Version", ref_doctype=request.doctype, docname=request.name),
			self._record("Comment", reference_doctype=request.doctype, reference_name=request.name),
		)
		self.preserved = (
			self._record("Webhook Request Log", webhook="Other webhook", reference_doctype=request.doctype, reference_document=request.name),
			self._record("Webhook Request Log", webhook=WEBHOOK_NAME, reference_doctype="Task", reference_document=request.name),
			self._record("Version", ref_doctype="Task", docname=request.name),
			self._record("Comment", reference_doctype="Task", reference_name=request.name),
		)

	@staticmethod
	def _record(doctype, **fields):
		# Только тестовые строки; без нумерации, уведомлений или сценариев документооборота.
		doc = frappe.new_doc(doctype)
		doc.update(fields)
		doc.name = f"rfa-reset-{frappe.generate_hash(length=12)}"
		doc.db_insert()
		return doc

	def _exists(self, doc):
		return bool(frappe.db.exists(doc.doctype, doc.name))

	def test_preview_and_confirm_preserve_outside_scope(self):
		protected = ("User", "Employee", "Company", "Telegram Binding", "Telegram Invite", "Project", "Task", "Webhook")
		protected_before = {doctype: frappe.db.count(doctype) for doctype in protected}
		settings_before = frappe.db.get_singles_dict("Access Request Settings")
		series_before = frappe.db.sql("SELECT `current` FROM `tabSeries` WHERE `name` = 'ACC-'")
		preview = reset_demo()
		self.assertEqual(preview, {doctype: count + 1 for doctype, count in self.baseline.items()})
		self.assertTrue(all(self._exists(doc) for doc in self.targets))
		with self.assertRaises(ValueError):
			reset_demo(confirm="true")
		self.assertEqual(reset_demo(confirm=True), preview)
		self.assertTrue(all(count == 0 for count in reset_demo().values()))
		self.assertTrue(all(not self._exists(doc) for doc in self.targets))
		self.assertTrue(all(self._exists(doc) for doc in self.preserved))
		self.assertEqual({doctype: frappe.db.count(doctype) for doctype in protected}, protected_before)
		self.assertTrue(frappe.db.get_singles_dict("Access Request Settings") == settings_before)
		self.assertEqual(frappe.db.sql("SELECT `current` FROM `tabSeries` WHERE `name` = 'ACC-'"), series_before)

	def test_write_failure_rolls_back_prior_deletions(self):
		preview = reset_demo()
		sql = frappe.db.sql

		def fail_after_dependent_rows_deleted(query, *args, **kwargs):
			if query.startswith("DELETE FROM `tabVersion`"):
				raise RuntimeError("test rollback")
			return sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", side_effect=fail_after_dependent_rows_deleted):
			with self.assertRaisesRegex(RuntimeError, "test rollback"):
				reset_demo(confirm=True)
		self.assertEqual(reset_demo(), preview)
		self.assertTrue(all(self._exists(doc) for doc in self.targets))
