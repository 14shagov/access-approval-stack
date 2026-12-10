"""Загрузка дерева задач трекера из JSON (файл не входит в репозиторий).

Формат файла:
{
  "project": {"name": "...", "description": "...", "start": "2026-12-03", "end": null},
  "groups": [
    {"name": "...", "status": "Completed", "start": "2026-12-03", "end": "2026-12-04",
     "tasks": [
        {"subject": "...", "description": "...", "status": "Completed",
         "priority": "High", "progress": 100, "start": "2026-12-03", "end": "2026-12-04"}
     ]}
  ]
}

Повторный запуск обновляет задачи по паре (проект, родитель, тема), дублей не создаёт.
"""

import json
import os

import frappe

STATUS_MAP = {
	"Open": "Open",
	"Working": "Working",
	"Completed": "Completed",
	"Cancelled": "Cancelled",
}


def _project_name_by_title(title: str) -> str | None:
	return frappe.db.get_value("Project", {"project_name": title}, "name")


def _upsert_project(payload: dict) -> str:
	title = payload.get("name") or "Заявка на доступ"
	values = {"project_name": title, "description": payload.get("description") or ""}
	if payload.get("start"):
		values["expected_start_date"] = payload["start"]
	if payload.get("end"):
		values["expected_end_date"] = payload["end"]
	if payload.get("status"):
		values["status"] = payload["status"]

	existing = _project_name_by_title(title)
	if existing:
		project = frappe.get_doc("Project", existing)
		project.update(values)
		project.save(ignore_permissions=True)
		return project.name

	project = frappe.get_doc({"doctype": "Project", **values})
	project.insert(ignore_permissions=True)
	return project.name


def _upsert_task(project: str, subject: str, values: dict, parent_task: str | None = None) -> str:
	filters = {"project": project, "subject": subject}
	if parent_task:
		filters["parent_task"] = parent_task
	else:
		filters["parent_task"] = ("is", "not set")

	existing = frappe.db.get_value("Task", filters, "name")
	if existing:
		doc = frappe.get_doc("Task", existing)
		for key, value in values.items():
			doc.set(key, value)
		doc.save(ignore_permissions=True)
		return existing

	values = {key: value for key, value in values.items() if value is not None}
	doc = frappe.get_doc({"doctype": "Task", "project": project, "subject": subject, **values})
	if parent_task:
		doc.parent_task = parent_task
	doc.insert(ignore_permissions=True)
	return doc.name


def _task_values(source: dict) -> dict:
	status = STATUS_MAP.get(source.get("status", "Completed"), "Completed")
	values = {
		"description": source.get("description") or "",
		"status": status,
		"priority": source.get("priority") or "Medium",
		"progress": source.get("progress", 100 if status == "Completed" else 0),
	}
	if source.get("start"):
		values["exp_start_date"] = source["start"]
	if source.get("end"):
		values["exp_end_date"] = source["end"]
		if status == "Completed":
			values["completed_on"] = source["end"]
	return values


def seed(path: str | None = None) -> dict:
	if not path or not os.path.exists(path):
		return {"ok": False, "reason": "no_file"}

	with open(path, encoding="utf-8") as handle:
		payload = json.load(handle)

	project = _upsert_project(payload.get("project") or {})

	groups = 0
	tasks = 0
	for group in payload.get("groups") or []:
		group_values = _task_values(group)
		group_values["is_group"] = 1
		group_name = _upsert_task(project, group["name"], group_values)
		groups += 1

		for task in group.get("tasks") or []:
			_upsert_task(project, task["subject"], _task_values(task), parent_task=group_name)
			tasks += 1

	frappe.db.commit()
	return {"ok": True, "project": project, "groups": groups, "tasks": tasks}
