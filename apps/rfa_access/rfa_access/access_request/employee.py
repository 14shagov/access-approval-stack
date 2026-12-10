"""Минимальный поиск Employee для создания заявки."""

import frappe
from frappe.utils import cint


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_employees(doctype, txt, searchfield, start, page_len, filters, **kwargs):
	if doctype != "Employee" or not frappe.has_permission("Access Request", "create"):
		frappe.throw("Нет прав на поиск сотрудников для заявки.", frappe.PermissionError)
	# В том числе сотрудники без учётки. Не даём права чтения Employee и не используем
	# переданные клиентом searchfield/filters: в ответе только идентификатор и имя.
	term = f"%{txt.strip()}%"
	return frappe.get_all(
		"Employee",
		filters={"status": "Active"},
		or_filters=[["name", "like", term], ["employee_name", "like", term]],
		fields=["name", "employee_name"],
		order_by="employee_name asc, name asc",
		limit_start=max(0, cint(start)),
		limit_page_length=max(1, min(cint(page_len), 50)),
		as_list=True,
	)
