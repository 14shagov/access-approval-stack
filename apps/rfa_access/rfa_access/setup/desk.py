"""Рабочий стол: отчёт, карточки, график, Workspace и права просмотра.

Все объекты создаются идемпотентно: при повторном запуске обновляются по имени.
"""

import json

import frappe

MODULE = "Access Request"
WORKSPACE_NAME = "Заявки на доступ"
REPORT_NAME = "Access Request Summary"
CARD_METHOD = "rfa_access.access_request.report.access_request_summary.access_request_summary.get_status_count"

CARD_SPECS = (
	("RFA · Заявки в работе", "Pending", 0),
	("RFA · Согласовано", "Approved", 0),
	("RFA · Отклонено", "Rejected", 0),
	("RFA · Согласовано за 30 дней", "Approved", 30),
)

STATUS_CHART = "RFA · Заявки по статусам"

VIEWER_ROLE = "Access Viewer"
READ_ROLES = ("Access Requester", "Access Approver", "Access Viewer", "System Manager")


def _ensure_number_card(label: str, status: str, days: int) -> None:
	values = {
		"doctype": "Number Card",
		"label": label,
		"type": "Custom",
		"method": CARD_METHOD,
		"document_type": "Access Request",  # Core uses this to authorize Custom cards.
		"filters_json": json.dumps({"status": status, "days": days}),
		# Счётчик не должен наследовать валюту по умолчанию.
		"currency": "",
		"show_full_number": 1,
		"is_public": 1,
		"show_percentage_stats": 0,
		"module": MODULE,
	}
	if frappe.db.exists("Number Card", label):
		doc = frappe.get_doc("Number Card", label)
		for key, value in values.items():
			if key != "doctype":
				doc.set(key, value)
		doc.save(ignore_permissions=True)
	else:
		values["name"] = label
		frappe.get_doc(values).insert(ignore_permissions=True)


def _ensure_status_chart() -> None:
	values = {
		"doctype": "Dashboard Chart",
		"chart_name": STATUS_CHART,
		"chart_type": "Report",
		"type": "Bar",
		"report_name": REPORT_NAME,
		"use_report_chart": 1,
		"document_type": None,
		"filters_json": "{}",
		"is_public": 1,
		"timeseries": 0,
		"module": MODULE,
	}
	constant_fields = ("chart_type", "document_type", "report_name")
	old = frappe.db.get_value("Dashboard Chart", STATUS_CHART, constant_fields, as_dict=True)
	if old:
		# Эти поля в v16 меняются только при вставке. Мигрируем только нашу запись
		# в той же транзакции, сохраняя имя, ссылки Workspace и остальные настройки.
		changed = {field: values[field] for field in constant_fields if values[field] != old[field]}
		if changed:
			frappe.db.set_value("Dashboard Chart", STATUS_CHART, changed, update_modified=False)
		doc = frappe.get_doc("Dashboard Chart", STATUS_CHART)
		for key, value in values.items():
			if key != "doctype":
				doc.set(key, value)
		doc.save(ignore_permissions=True)
	else:
		values["name"] = STATUS_CHART
		frappe.get_doc(values).insert(ignore_permissions=True)
	frappe.cache.delete_key(f"chart-data:{STATUS_CHART}")


def _shortcut(label: str, shortcut_type: str, link_to: str, doc_view: str | None = None) -> dict:
	row = {"type": shortcut_type, "label": label, "link_to": link_to, "color": "Blue"}
	if doc_view:
		row["doc_view"] = doc_view
	if shortcut_type == "Report":
		row["report_ref_doctype"] = "Access Request"
	return row


def _ensure_workspace() -> None:
	shortcuts = [
		_shortcut("Новая заявка", "DocType", "Access Request", "New"),
		_shortcut("Все заявки", "DocType", "Access Request", "List"),
		_shortcut("Отчёт по заявкам", "Report", REPORT_NAME),
	]

	content = [
		{"id": "rfa-header", "type": "header", "data": {"text": '<span class="h4"><b>Заявки на доступ</b></span>', "col": 12}},
		{"id": "rfa-card-pending", "type": "number_card", "data": {"number_card_name": CARD_SPECS[0][0], "col": 3}},
		{"id": "rfa-card-approved", "type": "number_card", "data": {"number_card_name": CARD_SPECS[1][0], "col": 3}},
		{"id": "rfa-card-rejected", "type": "number_card", "data": {"number_card_name": CARD_SPECS[2][0], "col": 3}},
		{"id": "rfa-card-recent", "type": "number_card", "data": {"number_card_name": CARD_SPECS[3][0], "col": 3}},
		{"id": "rfa-spacer-1", "type": "spacer", "data": {"col": 12}},
		{"id": "rfa-chart-status", "type": "chart", "data": {"chart_name": STATUS_CHART, "col": 12}},
		{"id": "rfa-spacer-2", "type": "spacer", "data": {"col": 12}},
		{"id": "rfa-shortcut-new", "type": "shortcut", "data": {"shortcut_name": "Новая заявка", "col": 4}},
		{"id": "rfa-shortcut-all", "type": "shortcut", "data": {"shortcut_name": "Все заявки", "col": 4}},
		{"id": "rfa-shortcut-report", "type": "shortcut", "data": {"shortcut_name": "Отчёт по заявкам", "col": 4}},
		{"id": "rfa-spacer-3", "type": "spacer", "data": {"col": 12}},
		{"id": "rfa-card-requests", "type": "card", "data": {"card_name": "Заявки", "col": 4}},
		{"id": "rfa-card-reports", "type": "card", "data": {"card_name": "Отчёты", "col": 4}},
	]

	links = [
		{"type": "Card Break", "label": "Заявки"},
		{"type": "Link", "label": "Все заявки", "link_type": "DocType", "link_to": "Access Request"},
		{"type": "Card Break", "label": "Отчёты"},
		{"type": "Link", "label": "Отчёт по заявкам", "link_type": "Report", "link_to": REPORT_NAME,
		 "report_ref_doctype": "Access Request", "is_query_report": 1},
	]

	values = {
		"doctype": "Workspace",
		"label": WORKSPACE_NAME,
		"title": WORKSPACE_NAME,
		"module": MODULE,
		"public": 1,
		"is_hidden": 0,
		"sequence_id": 1.0,
		"icon": "users",
		"content": json.dumps(content, ensure_ascii=False),
		"shortcuts": shortcuts,
		"links": links,
		"number_cards": [{"number_card_name": spec[0]} for spec in CARD_SPECS],
		"charts": [{"chart_name": STATUS_CHART}],
		"roles": [{"role": role} for role in READ_ROLES],
	}

	if frappe.db.exists("Workspace", WORKSPACE_NAME):
		doc = frappe.get_doc("Workspace", WORKSPACE_NAME)
		for key in ("content", "shortcuts", "links", "number_cards", "charts", "roles"):
			doc.set(key, values[key])
		for key in ("label", "title", "module", "public", "is_hidden", "sequence_id", "icon"):
			doc.set(key, values[key])
		doc.save(ignore_permissions=True)
	else:
		values["name"] = WORKSPACE_NAME
		frappe.get_doc(values).insert(ignore_permissions=True)


def _ensure_viewer_permissions() -> None:
	"""Чтение Project и Task для роли просмотра.

	`Custom DocPerm` в Frappe не дополняет стандартные права, а **заменяет** их
	целиком (проверено: после одной нашей строки у роли Projects User пропадал
	доступ). Поэтому стандартные права копируются в Custom DocPerm, а сверху
	добавляется строка просмотра только на чтение. При каждом migrate копия
	сверяется со стандартной, поэтому обновление ERPNext не оставляет нас со
	старым снимком прав.
	"""
	flags = [field.fieldname for field in frappe.get_meta("Custom DocPerm").fields if field.fieldtype == "Check"]
	flags = [flag for flag in flags if flag != "impersonate"]

	for doctype in ("Project", "Task"):
		standard = frappe.get_all(
			"DocPerm",
			filters={"parent": doctype},
			fields=["role", "permlevel", *flags],
		)
		if not standard:
			continue

		wanted = {(row.role, row.permlevel or 0): {flag: row.get(flag) or 0 for flag in flags} for row in standard}
		# Минимальные права: роли без чтения не получают и списков/выгрузок.
		# ERPNext по умолчанию даёт `select` многим ролям (например, Employee видит
		# список задач), и заявитель мог бы читать трекер. Гасим это только для
		# строк без права чтения; роль просмотра добавляется отдельно ниже.
		for values in wanted.values():
			if not values.get("read"):
				for flag in ("select", "report", "export", "print", "email", "share"):
					if flag in values:
						values[flag] = 0
		viewer = {flag: 0 for flag in flags}
		viewer["read"] = 1
		wanted[(VIEWER_ROLE, 0)] = viewer

		custom = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": doctype},
			fields=["name", "role", "permlevel", *flags],
		)
		existing = {(row.role, row.permlevel or 0): row for row in custom}

		for (role, permlevel), values in wanted.items():
			row = existing.pop((role, permlevel), None)
			if row:
				changed = any((row.get(flag) or 0) != value for flag, value in values.items())
				if changed:
					doc = frappe.get_doc("Custom DocPerm", row.name)
					doc.update(values)
					doc.save(ignore_permissions=True)
			else:
				frappe.get_doc(
					{
						"doctype": "Custom DocPerm",
						"parent": doctype,
						"parenttype": "DocType",
						"parentfield": "permissions",
						"role": role,
						"permlevel": permlevel,
						**values,
					}
				).insert(ignore_permissions=True)

		# Строки, которых больше нет среди стандартных прав, убираем (кроме просмотра).
		for (role, _permlevel), row in existing.items():
			if role != VIEWER_ROLE:
				frappe.delete_doc("Custom DocPerm", row.name, force=True, ignore_permissions=True)

		frappe.clear_cache(doctype=doctype)


def _ensure_employee_link_titles() -> None:
	"""Включает показ `employee_name` вместо ID в полях Link на Employee и дозаполняет старые заявки."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	existing = frappe.db.get_value(
		"Property Setter",
		{"doc_type": "Employee", "property": "show_title_field_in_link", "doctype_or_field": "DocType"},
		"name",
	)
	if not existing:
		make_property_setter(
			"Employee",
			None,
			"show_title_field_in_link",
			1,
			"Check",
			for_doctype=True,
			validate_fields_for_doctype=False,
		)
		frappe.clear_cache(doctype="Employee")

	if frappe.db.has_column("Access Request", "employee_name"):
		rows = frappe.get_all(
			"Access Request",
			filters={"employee_name": ("is", "not set"), "employee": ("is", "set")},
			fields=["name", "employee"],
		)
		if rows:
			names = {row.name: row.employee_name for row in frappe.get_all(
				"Employee", filters={"name": ("in", sorted({r.employee for r in rows}))},
				fields=["name", "employee_name"],
			)}
			for row in rows:
				if emp_name := names.get(row.employee):
					frappe.db.set_value("Access Request", row.name, "employee_name", emp_name, update_modified=False)

	# У нерешённых заявок очищаем ошибочный дефолт decided_via='ERPNext' от старой схемы Select.
	if frappe.db.has_column("Access Request", "decided_via"):
		stale = frappe.get_all(
			"Access Request",
			filters={"status": "Pending", "decided_by": ("is", "not set"), "decided_via": ("!=", "")},
			pluck="name",
		)
		for req_name in stale:
			frappe.db.set_value("Access Request", req_name, "decided_via", "", update_modified=False)


def _set_default_workspace() -> None:
	users = frappe.get_all(
		"Has Role",
		filters={"role": ("in", ("Access Requester", "Access Approver", "Access Viewer")), "parenttype": "User"},
		pluck="parent",
	)
	for user in set(users):
		if frappe.db.get_value("User", user, "default_workspace") != WORKSPACE_NAME:
			frappe.db.set_value("User", user, "default_workspace", WORKSPACE_NAME, update_modified=False)


@frappe.whitelist()
@frappe.read_only()
def get_desktop_page(page: str):
	"""Для нашего стола скрывает `New` без права `create` (в ядре только `read`)."""
	from frappe.desk.desktop import get_desktop_page as core_get_desktop_page

	result = core_get_desktop_page(page)
	if json.loads(page).get("name") != WORKSPACE_NAME:
		return result
	shortcuts = (result or {}).get("shortcuts")
	if shortcuts and isinstance(shortcuts.get("items"), list):
		shortcuts["items"] = [
			item
			for item in shortcuts["items"]
			if not (
				item.get("type") == "DocType"
				and item.get("link_to") == "Access Request"
				and item.get("doc_view") == "New"
				and not frappe.has_permission(item.get("link_to"), "create")
			)
		]
	return result


def setup_desk() -> None:
	for label, status, days in CARD_SPECS:
		_ensure_number_card(label, status, days)
	_ensure_status_chart()
	_ensure_workspace()
	_ensure_viewer_permissions()
	_ensure_employee_link_titles()
	_set_default_workspace()
	frappe.db.commit()
