"""Счётчики синтетических данных clean до и после повторного bootstrap."""

import json
import os

import frappe


def main():
	# Bench открывает logs/database.log относительно каталога sites.
	os.chdir("sites")
	frappe.init(site="erp-browser-clean.local", sites_path=".")
	frappe.connect()
	try:
		project = frappe.db.get_value("Project", {"project_name": "Тестовый трекер E2E"}, "name")
		module = {"module": "Access Request"}
		counts = {
			"Project": frappe.db.count("Project"),
			"Task": frappe.db.count("Task"),
			"Employee": frappe.db.count("Employee"),
			"Number Card": frappe.db.count("Number Card", module),
			"Dashboard Chart": frappe.db.count("Dashboard Chart", module),
			"Workspace": frappe.db.count("Workspace", module),
			"Report": frappe.db.count("Report", module),
		}
		expected = {"Project": 1, "Task": 2, "Employee": 7, "Number Card": 4,
			"Dashboard Chart": 1, "Workspace": 1, "Report": 1}
		print(json.dumps(counts, sort_keys=True))
		if counts != expected:
			raise SystemExit("Количество синтетических объектов не совпало с ожиданием")
		if not project or frappe.db.count("Task", {"project": project}) != counts["Task"]:
			raise SystemExit("Две синтетические задачи должны принадлежать тестовому проекту")
	finally:
		frappe.destroy()


main()
