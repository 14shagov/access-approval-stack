"""Отчёт, рабочий стол, трекер и права просмотра (этап 11)."""

import json
import os
import tempfile
import unittest

import frappe
from frappe.utils import add_to_date, now_datetime

from rfa_access.access_request.report.access_request_summary.access_request_summary import (
	_format_duration,
	get_report_data,
	get_status_count,
)
from rfa_access.setup.desk import CARD_SPECS, REPORT_NAME, STATUS_CHART, WORKSPACE_NAME, get_desktop_page, setup_desk
from rfa_access.setup.tracker import seed
from rfa_access.tests.helpers import (
	ANNA,
	DMITRY,
	IVAN,
	MARIA,
	SERVICE,
	VIEWER,
	cleanup_requests,
	make_request,
)


def decide(user: str, name: str, decision: str) -> None:
	from rfa_access.api import decide_access_request

	previous = frappe.session.user
	frappe.set_user(user)
	try:
		decide_access_request(name=name, decision=decision)
	finally:
		frappe.set_user(previous)


def report_for(user: str) -> dict:
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		return get_report_data()
	finally:
		frappe.set_user(previous)


class TestReport(unittest.TestCase):
	"""Отчёт и карточки считают одно и то же и соблюдают права ролей."""

	@classmethod
	def setUpClass(cls):
		cleanup_requests()
		setup_desk()

		cls.ivan_approved = make_request(IVAN, employee_user=IVAN, services=("Jira", "Почта"))
		cls.anna_rejected = make_request(ANNA, employee_user=ANNA, services=("GitLab",))
		cls.ivan_pending = make_request(IVAN, employee_user=ANNA, services=("Jira",))
		cls.maria_pending = make_request(MARIA, employee_user=ANNA, services=("1С",))

		decide(MARIA, cls.ivan_approved.name, "Approved")
		decide(MARIA, cls.anna_rejected.name, "Rejected")

		now = now_datetime()
		# Сроки решения: 90 и 25 минут от создания.
		frappe.db.set_value(
			"Access Request",
			cls.ivan_approved.name,
			{"creation": add_to_date(now, minutes=-120), "decided_at": add_to_date(now, minutes=-30)},
			update_modified=False,
		)
		frappe.db.set_value(
			"Access Request",
			cls.anna_rejected.name,
			{"creation": add_to_date(now, minutes=-40), "decided_at": add_to_date(now, minutes=-15)},
			update_modified=False,
		)
		# Самая давняя необработанная: заявка Ивана ждёт 500 минут.
		frappe.db.set_value(
			"Access Request",
			cls.ivan_pending.name,
			"creation",
			add_to_date(now, minutes=-500),
			update_modified=False,
		)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		cleanup_requests()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_duration_format(self):
		self.assertEqual(_format_duration(90), "1 ч 30 мин")
		self.assertEqual(_format_duration(120), "2 ч")
		self.assertEqual(_format_duration(45), "45 мин")
		self.assertEqual(_format_duration(None), "—")

	def test_requester_sees_only_own(self):
		data = report_for(IVAN)
		self.assertEqual(data["pending"], 1)
		self.assertEqual(data["approved"], 1)
		self.assertEqual(data["rejected"], 0)
		self.assertEqual(data["service_counts"]["Jira"], 2)
		self.assertEqual(data["service_counts"]["GitLab"], 0)
		self.assertEqual(data["oldest"].name, self.ivan_pending.name)

	def test_approver_sees_assigned_only(self):
		data = report_for(MARIA)
		self.assertEqual(data["pending"], 1)
		self.assertEqual(data["approved"], 1)
		self.assertEqual(data["rejected"], 1)
		self.assertEqual(data["service_counts"]["1С"], 0)
		self.assertEqual(data["service_counts"]["GitLab"], 1)

		data = report_for(DMITRY)
		self.assertEqual(data["pending"], 1)
		self.assertEqual(data["approved"], 0)
		self.assertEqual(data["rejected"], 0)

	def test_viewer_sees_all(self):
		data = report_for(VIEWER)
		self.assertEqual(data["pending"], 2)
		self.assertEqual(data["approved"], 1)
		self.assertEqual(data["rejected"], 1)
		self.assertEqual(data["service_counts"]["Jira"], 2)
		self.assertEqual(data["service_counts"]["Почта"], 1)
		self.assertEqual(data["service_counts"]["GitLab"], 1)
		self.assertEqual(data["service_counts"]["1С"], 1)

	def test_decision_duration(self):
		data = report_for(VIEWER)
		self.assertAlmostEqual(data["avg_minutes"], 57.5, places=1)
		self.assertAlmostEqual(data["max_minutes"], 90.0, places=1)
		self.assertGreaterEqual(data["oldest_wait_minutes"], 499)

	def test_number_cards_match_report(self):
		expected = {
			"RFA · Заявки в работе": "pending",
			"RFA · Согласовано": "approved",
			"RFA · Отклонено": "rejected",
			"RFA · Согласовано за 30 дней": "recent_approved",
		}
		for user in (IVAN, MARIA, DMITRY, VIEWER):
			data = report_for(user)
			frappe.set_user(user)
			try:
				for label, key in expected.items():
					card = frappe.get_doc("Number Card", label)
					value = frappe.get_attr(card.method)(card.filters_json)["value"]
					self.assertEqual(
						int(value), data[key], f"{label} у {user}: карточка против отчёта"
					)
			finally:
				frappe.set_user("Administrator")

	def test_number_card_age_is_evaluated_at_request_time(self):
		old_time = frappe.db.get_value("Access Request", self.ivan_approved.name, "decided_at")
		try:
			frappe.db.set_value("Access Request", self.ivan_approved.name, "decided_at", add_to_date(now_datetime(), days=-31))
			frappe.set_user(MARIA)
			self.assertEqual(get_status_count({"status": "Approved", "days": 30})["value"], 0)
			self.assertEqual(get_status_count({"status": "Approved"})["value"], 1)
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_value("Access Request", self.ivan_approved.name, "decided_at", old_time)

	def test_report_is_not_available_to_integration(self):
		report = frappe.get_doc("Report", REPORT_NAME)
		roles = {row.role for row in report.roles}
		self.assertIn("Access Viewer", roles)
		self.assertIn("Access Approver", roles)
		self.assertNotIn("Access Integration", roles)

		frappe.set_user(SERVICE)
		try:
			from frappe.desk.query_report import run

			with self.assertRaises(frappe.PermissionError):
				run(REPORT_NAME)
			with self.assertRaises(frappe.PermissionError):
				get_status_count({"status": "Pending"})
		finally:
			frappe.set_user("Administrator")


class TestWorkspace(unittest.TestCase):
	"""Workspace и карточки создаются приложением и обновляются идемпотентно."""

	def test_workspace_created_with_blocks(self):
		setup_desk()
		workspace = frappe.get_doc("Workspace", WORKSPACE_NAME)
		self.assertEqual(workspace.label, WORKSPACE_NAME)
		self.assertEqual(
			{row.label for row in workspace.shortcuts},
			{"Новая заявка", "Все заявки", "Отчёт по заявкам"},
		)
		self.assertEqual(
			[card.number_card_name for card in workspace.number_cards],
			[label for label, _status, _days in CARD_SPECS],
		)
		for row in workspace.number_cards:
			card = frappe.get_doc("Number Card", row.number_card_name)
			self.assertFalse(card.currency, f"{card.name}: у счётчика не должно быть валюты")
			self.assertEqual(card.show_full_number, 1)
		self.assertEqual(len(workspace.charts), 1)
		chart = frappe.get_doc("Dashboard Chart", STATUS_CHART)
		self.assertEqual((chart.type, chart.chart_type, chart.report_name), ("Bar", "Report", REPORT_NAME))
		roles = {row.role for row in workspace.roles}
		self.assertIn("Access Requester", roles)
		self.assertIn("Access Viewer", roles)

		blocks = json.loads(workspace.content)
		types = [block["type"] for block in blocks]
		self.assertIn("number_card", types)
		self.assertIn("chart", types)
		self.assertIn("shortcut", types)

	def test_workspace_only_offers_new_request_to_creators(self):
		setup_desk()
		page = json.dumps({"name": WORKSPACE_NAME, "title": WORKSPACE_NAME, "public": 1})
		try:
			for user, has_new in ((IVAN, True), (MARIA, True), (DMITRY, True), (VIEWER, False)):
				frappe.set_user(user)
				items = get_desktop_page(page)["shortcuts"]["items"]
				self.assertEqual(any(item.get("doc_view") == "New" for item in items), has_new, user)
		finally:
			frappe.set_user("Administrator")

	def test_workspace_is_default_for_roles(self):
		setup_desk()
		for user in (IVAN, MARIA, VIEWER):
			self.assertEqual(
				frappe.db.get_value("User", user, "default_workspace"), WORKSPACE_NAME
			)

	def test_workspace_setup_is_idempotent(self):
		setup_desk()
		first = frappe.get_all("Workspace", filters={"label": WORKSPACE_NAME}, pluck="name")
		setup_desk()
		second = frappe.get_all("Workspace", filters={"label": WORKSPACE_NAME}, pluck="name")
		self.assertEqual(first, second)
		self.assertEqual(len(second), 1)


class TestTracker(unittest.TestCase):
	"""Загрузка дерева задач: идемпотентность и права."""

	PAYLOAD = {
		"project": {"name": "Тестовый трекер", "description": "<p>Проверка загрузки.</p>"},
		"groups": [
			{
				"name": "Группа А",
				"status": "Working",
				"start": "2026-12-01",
				"end": "2026-12-02",
				"tasks": [
					{
						"subject": "Задача 1",
						"description": "<p>Первая.</p>",
						"status": "Completed",
						"priority": "High",
						"progress": 100,
						"start": "2026-12-01",
						"end": "2026-12-02",
					},
					{
						"subject": "Задача 2",
						"description": "<p>Вторая.</p>",
						"status": "Open",
						"priority": "Low",
						"progress": 0,
						"start": "2026-12-03",
					},
				],
			}
		],
	}

	@classmethod
	def setUpClass(cls):
		cls.path = os.path.join(tempfile.gettempdir(), "rfa-tracker-test.json")
		with open(cls.path, "w", encoding="utf-8") as handle:
			json.dump(cls.PAYLOAD, handle, ensure_ascii=False)

	@classmethod
	def tearDownClass(cls):
		if os.path.exists(cls.path):
			os.remove(cls.path)
		frappe.set_user("Administrator")
		for task in frappe.get_all("Task", filters={"project": "Тестовый трекер"}, pluck="name"):
			frappe.delete_doc("Task", task, force=True, ignore_permissions=True)
		frappe.db.delete("Project", {"project_name": "Тестовый трекер"})
		frappe.db.commit()

	def test_seed_is_idempotent(self):
		first = seed(self.path)
		self.assertTrue(first["ok"])
		self.assertEqual(first["groups"], 1)
		self.assertEqual(first["tasks"], 2)

		second = seed(self.path)
		self.assertTrue(second["ok"])
		self.assertEqual(second["groups"], 1)
		self.assertEqual(second["tasks"], 2)

		project = frappe.db.get_value("Project", {"project_name": "Тестовый трекер"})
		self.assertEqual(frappe.db.count("Task", {"project": project}), 3)
		self.assertEqual(frappe.db.count("Project", {"project_name": "Тестовый трекер"}), 1)

	def test_seed_skips_missing_file(self):
		self.assertEqual(seed(None), {"ok": False, "reason": "no_file"})
		self.assertEqual(seed("/tmp/нет-такого-файла.json"), {"ok": False, "reason": "no_file"})


class TestViewerRights(unittest.TestCase):
	"""Просмотр читает заявки, отчёт, проект и задачи, но ничего не меняет."""

	@classmethod
	def setUpClass(cls):
		setup_desk()
		cls.request = make_request(IVAN, employee_user=IVAN)

	@classmethod
	def tearDownClass(cls):
		cleanup_requests()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_viewer_reads_project_and_tasks(self):
		frappe.set_user(VIEWER)
		self.assertTrue(frappe.has_permission("Project", "read"))
		self.assertTrue(frappe.has_permission("Task", "read"))
		self.assertFalse(frappe.has_permission("Project", "write"))
		self.assertFalse(frappe.has_permission("Task", "write"))

	def test_viewer_denied_personal_and_service_doctypes(self):
		frappe.set_user(VIEWER)
		for doctype in (
			"Employee",
			"Telegram Binding",
			"Telegram Invite",
			"Webhook Request Log",
			"Access Request Settings",
		):
			self.assertFalse(frappe.has_permission(doctype, "read"), doctype)

	def test_viewer_sees_all_requests_and_history(self):
		frappe.set_user(VIEWER)
		self.assertTrue(frappe.has_permission("Access Request", "read", doc=self.request))
		self.assertFalse(frappe.has_permission("Access Request", "write", doc=self.request))
		from frappe.desk.form.load import get_docinfo

		docinfo = frappe.get_doc("Access Request", self.request.name)
		get_docinfo(docinfo)
		self.assertIn("versions", frappe.response["docinfo"])

	def test_requester_and_approver_have_no_tracker_rights(self):
		for user in (IVAN, MARIA):
			frappe.set_user(user)
			self.assertFalse(frappe.has_permission("Project", "read"), user)
			self.assertFalse(frappe.has_permission("Task", "read"), user)
			self.assertFalse(frappe.has_permission("Project", "select"), user)
			self.assertFalse(frappe.has_permission("Task", "select"), user)
			self.assertFalse(frappe.has_permission("Project", "write"), user)
			self.assertFalse(frappe.has_permission("Task", "write"), user)

	def test_standard_project_roles_survive_custom_perms(self):
		# Custom DocPerm не должен стирать права стандартных ролей ERPNext.
		roles = {
			row.role
			for row in frappe.get_all("Custom DocPerm", filters={"parent": "Project"}, fields=["role"])
		}
		self.assertIn("Projects User", roles)
		self.assertIn("Projects Manager", roles)
		self.assertIn("Access Viewer", roles)
