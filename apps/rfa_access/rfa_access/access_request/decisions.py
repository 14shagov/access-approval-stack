"""Единственное место, где меняется статус заявки.

Все проверки выполняются здесь, на сервере. Публичный вход — `rfa_access.api.decide_access_request`.

Блокировка: `Document.lock()` в Frappe — это файловая блокировка (frappe.file_lock), она не защищает
от гонки на уровне БД. Поэтому строка заявки читается через `SELECT ... FOR UPDATE`
(`frappe.db.get_value(..., for_update=True)`): транзакция удерживает блокировку строки до коммита,
второй процесс ждёт и видит уже изменённый статус.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from rfa_access.access_request import internal
from rfa_access.access_request.exceptions import (
	AccessRequestAlreadyDecided,
	AccessRequestDecisionError,
	AccessRequestForbidden,
	AccessRequestNotApprover,
	AccessRequestNotFound,
	AccessRequestSelfDecision,
)

VALID_DECISIONS = ("Approved", "Rejected")
APPROVER_ROLE = "Access Approver"
INTEGRATION_ROLE = "Access Integration"

DECISION_LABELS = {"Approved": "Согласовано", "Rejected": "Отклонено"}


def _fail(message: str, exc) -> None:
	frappe.throw(message, exc=exc)


def _actor_display(actor: str | None, decided_at) -> tuple[str, str]:
	full_name = (frappe.db.get_value("User", actor, "full_name") if actor else None) or actor or ""
	when = ""
	if decided_at:
		dt = frappe.utils.get_datetime(decided_at)
		when = dt.strftime("%d.%m.%Y %H:%M")
	return full_name, when


def apply_decision(name: str, decision: str, actor: str, comment: str | None = None, via: str = "ERPNext") -> dict:
	if decision not in VALID_DECISIONS:
		_fail(_("Недопустимое решение: {0}").format(decision), AccessRequestDecisionError)

	if not actor or actor == "Guest":
		_fail(_("Не удалось определить пользователя."), AccessRequestForbidden)

	user = frappe.db.get_value("User", actor, ["enabled"], as_dict=True)
	if not user or not user.enabled:
		_fail(_("Пользователь отключён или не найден."), AccessRequestForbidden)

	if APPROVER_ROLE not in frappe.get_roles(actor):
		_fail(_("У вас нет роли согласующего."), AccessRequestForbidden)

	# Блокируем строку до чтения статуса.
	row = frappe.db.get_value(
		"Access Request",
		name,
		["status", "owner", "approver", "employee", "decided_by", "decided_at"],
		as_dict=True,
		for_update=True,
	)
	if not row:
		_fail(_("Заявка не найдена."), AccessRequestNotFound)

	if row.status != "Pending":
		if row.status == decision and row.decided_by == actor:
			full_name, when = _actor_display(row.decided_by, row.decided_at)
			return {
				"ok": True,
				"result": "already_applied",
				"name": name,
				"status": row.status,
				"decided_by": row.decided_by,
				"decided_by_name": full_name,
				"decided_at": str(row.decided_at) if row.decided_at else None,
				"decided_at_display": when,
			}
		_fail(
			_("Заявка уже обработана. Текущий статус: {0}.").format(row.status),
			AccessRequestAlreadyDecided,
		)

	if row.owner == actor:
		_fail(_("Нельзя принимать решение по собственной заявке."), AccessRequestSelfDecision)

	employee_user = frappe.db.get_value("Employee", row.employee, "user_id")
	if employee_user and employee_user == actor:
		_fail(
			_("Нельзя принимать решение по заявке на самого себя."),
			AccessRequestSelfDecision,
		)

	if row.approver != actor:
		_fail(
			_("Вы не назначены согласующим по этой заявке."),
			AccessRequestNotApprover,
		)

	doc = frappe.get_doc("Access Request", name)
	internal.mark_internal()
	try:
		doc.status = decision
		doc.decided_by = actor
		doc.decided_at = now_datetime()
		doc.decision_comment = comment
		doc.decided_via = via
		doc.save(ignore_permissions=True, ignore_version=False)
	finally:
		internal.clear_internal()

	doc.add_comment(
		"Info",
		_("{0} пользователем {1}, канал {2}").format(DECISION_LABELS[decision], actor, via),
	)

	full_name, when = _actor_display(actor, doc.decided_at)
	return {
		"ok": True,
		"result": "applied",
		"name": name,
		"status": decision,
		"decided_by": actor,
		"decided_by_name": full_name,
		"decided_at": str(doc.decided_at),
		"decided_at_display": when,
	}
