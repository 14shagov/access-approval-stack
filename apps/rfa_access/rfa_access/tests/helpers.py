"""Общие помощники тестов: тестовые пользователи и создание заявок."""

import frappe

IVAN = "ivan@example.local"
ANNA = "anna@example.local"
MARIA = "maria@example.local"
DMITRY = "dmitry@example.local"
VIEWER = "viewer@example.local"
SERVICE = "activepieces-svc@example.local"


def employee_of(user: str) -> str:
	return frappe.db.get_value("Employee", {"user_id": user}, "name")


def make_request(author: str, *, employee_user: str = IVAN, services=("Jira",), valid_until="2030-12-31"):
	"""Создаёт заявку от имени пользователя author."""
	previous = frappe.session.user
	frappe.set_user(author)
	try:
		doc = frappe.get_doc(
			{
				"doctype": "Access Request",
				"employee": employee_of(employee_user),
				"services": [{"service": service} for service in services],
				"valid_until": valid_until,
			}
		)
		doc.insert()
		return doc
	finally:
		frappe.set_user(previous)


def cleanup_requests() -> None:
	from rfa_access.access_request import internal

	internal.mark_internal()
	try:
		for name in frappe.get_all("Access Request", pluck="name"):
			frappe.delete_doc("Access Request", name, force=True, ignore_permissions=True)
	finally:
		internal.clear_internal()
