"""Сводка по заявкам для руководителя.

Все выборки идут через `frappe.get_list`, то есть через слой прав Frappe
(permission_query_conditions и has_permission). Сырой SQL не используется:
согласующий видит только свои заявки, просматривающий — все, заявитель — свои.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, now_datetime

SERVICE_LIST = ("Jira", "GitLab", "Почта", "1С", "Тестовый стенд")
STATUS_LABELS = {"Pending": "В работе", "Approved": "Согласовано", "Rejected": "Отклонено"}


def _scope() -> dict:
	"""В отличие от списка автора, руководительский отчёт — только назначенные заявки."""
	roles = set(frappe.get_roles())
	if frappe.session.user == "Administrator" or roles & {"System Manager", "Access Viewer"}:
		return {}
	if "Access Approver" in roles:
		return {"approver": frappe.session.user}
	if "Access Requester" in roles:
		return {"owner": frappe.session.user}
	frappe.throw(_("Нет прав на сводку заявок."), frappe.PermissionError)


@frappe.whitelist()
def get_status_count(filters=None) -> dict:
	"""Живая карточка со скользящей границей периода, под правами текущей сессии."""
	where = _scope()
	params = frappe.parse_json(filters) or {}
	if not isinstance(params, dict):
		frappe.throw(_("Неверный фильтр карточки."))
	status, days = params.get("status"), cint(params.get("days"))
	if not isinstance(status, str) or status not in STATUS_LABELS or days not in (0, 30):
		frappe.throw(_("Неверный статус или период карточки."))
	where["status"] = status
	if days:
		where["decided_at"] = [">=", str(add_days(now_datetime(), -days))]
	result = frappe.get_list("Access Request", fields=[{"COUNT": "name"}], filters=where, as_list=True)
	return {
		"value": result[0][0],
		"fieldtype": "Int",
		"route": ["List", "Access Request", "List"],
		"route_options": where,
	}


def _format_duration(minutes: float | None) -> str:
	if minutes is None:
		return "—"
	hours = int(minutes // 60)
	rest = int(round(minutes % 60))
	if hours and rest:
		return f"{hours} ч {rest} мин"
	if hours:
		return f"{hours} ч"
	return f"{rest} мин"


def _minutes_between(start, end) -> float | None:
	if not start or not end:
		return None
	delta = end - start
	return delta.total_seconds() / 60.0


def get_report_data() -> dict:
	rows = frappe.get_list(
		"Access Request",
		fields=["name", "status", "creation", "decided_at"],
		filters=_scope(),
		limit_page_length=0,
	)

	now = now_datetime()
	threshold = add_days(now, -30)

	pending = [row for row in rows if row.status == "Pending"]
	approved = [row for row in rows if row.status == "Approved"]
	rejected = [row for row in rows if row.status == "Rejected"]

	recent = [row for row in rows if row.creation and row.creation >= threshold]
	recent_approved = [row for row in approved if row.decided_at and row.decided_at >= threshold]
	recent_rejected = [row for row in rejected if row.decided_at and row.decided_at >= threshold]

	durations = [
		value
		for value in (_minutes_between(row.creation, row.decided_at) for row in approved + rejected)
		if value is not None
	]
	average = sum(durations) / len(durations) if durations else None
	maximum = max(durations) if durations else None

	oldest = None
	oldest_wait = None
	if pending:
		oldest = min(pending, key=lambda row: row.creation)
		oldest_wait = _minutes_between(oldest.creation, now)

	service_counts = {service: 0 for service in SERVICE_LIST}
	if rows:
		children = frappe.get_all(
			"Access Request Service",
			filters={"parent": ["in", [row.name for row in rows]], "parenttype": "Access Request"},
			fields=["parent", "service"],
		)
		for child in children:
			service_counts[child.service] = service_counts.get(child.service, 0) + 1

	return {
		"rows": rows,
		"pending": len(pending),
		"approved": len(approved),
		"rejected": len(rejected),
		"recent_total": len(recent),
		"recent_approved": len(recent_approved),
		"recent_rejected": len(recent_rejected),
		"avg_minutes": average,
		"max_minutes": maximum,
		"oldest": oldest,
		"oldest_wait_minutes": oldest_wait,
		"service_counts": service_counts,
	}


def execute(filters=None):
	data = get_report_data()
	columns = [
		{"label": "Показатель", "fieldname": "metric", "fieldtype": "Data", "width": 320},
		{"label": "Значение", "fieldname": "value", "fieldtype": "Data", "width": 260},
	]

	oldest_text = "—"
	if data["oldest"]:
		oldest_text = "{0} · ждёт {1}".format(
			data["oldest"].name, _format_duration(data["oldest_wait_minutes"])
		)

	rows = [
		{"metric": "В работе", "value": data["pending"]},
		{"metric": "Согласовано (всего)", "value": data["approved"]},
		{"metric": "Отклонено (всего)", "value": data["rejected"]},
		{"metric": "Создано за 30 дней", "value": data["recent_total"]},
		{"metric": "Согласовано за 30 дней", "value": data["recent_approved"]},
		{"metric": "Отклонено за 30 дней", "value": data["recent_rejected"]},
		{"metric": "Средний срок решения", "value": _format_duration(data["avg_minutes"])},
		{"metric": "Максимальный срок решения", "value": _format_duration(data["max_minutes"])},
		{"metric": "Самая давняя необработанная", "value": oldest_text},
	]
	for service in SERVICE_LIST:
		rows.append({"metric": f"Сервис: {service}", "value": data["service_counts"].get(service, 0)})

	chart = {
		"type": "bar",
		"data": {
			"labels": [_(label) for label in STATUS_LABELS.values()],
			"datasets": [{"name": _("Заявки"), "values": [data[status.lower()] for status in STATUS_LABELS]}],
		},
	}
	return columns, rows, None, chart
