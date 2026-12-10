"""Выбор согласующего по цепочке reports_to и резервному согласующему."""

import frappe
from frappe import _

APPROVER_ROLE = "Access Approver"
MAX_CHAIN_LENGTH = 20


class ApproverNotFound(frappe.ValidationError):
	pass


def _user_is_eligible(user: str | None, author: str, target_user: str | None) -> bool:
	if not user:
		return False
	if user in (author, target_user):
		return False
	if not frappe.db.get_value("User", user, "enabled"):
		return False
	return APPROVER_ROLE in frappe.get_roles(user)


def _author_employee(author: str) -> str | None:
	return frappe.db.get_value("Employee", {"user_id": author}, "name")


def iter_reports_to(employee: str | None):
	"""Идём вверх по цепочке reports_to с защитой от циклов и слишком длинных цепочек."""
	seen = set()
	current = employee
	depth = 0
	while current:
		if current in seen:
			frappe.throw(
				_("Цикл в цепочке руководителей (reports_to): {0}").format(current),
				title=_("Не удалось определить согласующего"),
			)
		seen.add(current)
		depth += 1
		if depth > MAX_CHAIN_LENGTH:
			frappe.throw(
				_("Слишком длинная цепочка руководителей (больше {0}).").format(MAX_CHAIN_LENGTH),
				title=_("Не удалось определить согласующего"),
			)
		manager = frappe.db.get_value("Employee", current, "reports_to")
		if not manager:
			return
		yield manager
		current = manager


def employees_sorted_by_position() -> list[str]:
	return frappe.get_all("Employee", pluck="name")


def resolve_approver(doc) -> str:
	"""Возвращает пользователя-согласующего для заявки или прерывает создание."""
	author = doc.owner or frappe.session.user
	target_employee_user = frappe.db.get_value("Employee", doc.employee, "user_id")

	start = _author_employee(author)
	for employee in iter_reports_to(start):
		candidate = frappe.db.get_value("Employee", employee, "user_id")
		if _user_is_eligible(candidate, author, target_employee_user):
			return candidate

	fallback = frappe.db.get_single_value("Access Request Settings", "fallback_approver")
	if fallback and _user_is_eligible(fallback, author, target_employee_user):
		return fallback

	frappe.throw(
		_(
			"Не удалось определить согласующего: по цепочке руководителей и резервному "
			"согласующему подходящего пользователя с ролью «{0}» нет. "
			"Обратитесь к администратору."
		).format(_(APPROVER_ROLE)),
		title=_("Заявка не создана"),
	)
