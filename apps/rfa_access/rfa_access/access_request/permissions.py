"""Права на заявки и граница режима просмотра."""

import frappe
from frappe import _

from rfa_access.access_request import internal

APPROVER_ROLE = "Access Approver"
REQUESTER_ROLE = "Access Requester"
VIEWER_ROLE = "Access Viewer"
INTEGRATION_ROLE = "Access Integration"


def _roles(user: str) -> set[str]:
	return set(frappe.get_roles(user))


def get_permission_query_conditions(user: str | None = None) -> str:
	"""SQL-условие для списков заявок."""
	user = user or frappe.session.user
	if user == "Administrator":
		return ""

	roles = _roles(user)
	if "System Manager" in roles or VIEWER_ROLE in roles or INTEGRATION_ROLE in roles:
		# эти роли видят все заявки
		return ""

	clauses = []
	# Автор видит свои заявки независимо от того, заявитель он или руководитель-согласующий
	# (заявка руководителя уходит вышестоящему согласующему, но сам автор её видит).
	if roles & {REQUESTER_ROLE, APPROVER_ROLE}:
		clauses.append(f"`tabAccess Request`.`owner` = {frappe.db.escape(user)}")
	if APPROVER_ROLE in roles:
		clauses.append(f"`tabAccess Request`.`approver` = {frappe.db.escape(user)}")

	return f"({' or '.join(clauses)})" if clauses else "1=0"


def has_permission(doc=None, ptype: str = "read", user: str | None = None, **kwargs) -> bool:
	"""Запрет доступа к отдельной заявке. True означает «не возражаю»."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True

	roles = _roles(user)
	if "System Manager" in roles:
		return True

	if doc is not None and doc.get("doctype") != "Access Request":
		return True

	# Создание разрешено заявителю и согласующему (руководитель тоже сотрудник и может
	# создавать заявки; окончательно право проверяет DocPerm).
	if ptype == "create":
		return bool(roles & {REQUESTER_ROLE, APPROVER_ROLE})

	# Всё, кроме чтения, обычным ролям запрещено: решения принимает только серверный метод.
	if ptype != "read":
		return False

	if doc is None:
		# Проверка на уровне DocType: разрешаем, если есть хоть одна подходящая роль.
		return bool(roles & {REQUESTER_ROLE, APPROVER_ROLE, VIEWER_ROLE, INTEGRATION_ROLE})

	if VIEWER_ROLE in roles or INTEGRATION_ROLE in roles:
		return True

	if (roles & {REQUESTER_ROLE, APPROVER_ROLE}) and doc.get("owner") == user:
		return True
	if APPROVER_ROLE in roles and doc.get("approver") == user:
		return True
	return False


def require_comment_writer() -> None:
	"""Frappe разрешает комментарии по праву чтения; для учётки просмотра это исключение."""
	if internal.is_internal():
		return
	roles = _roles(frappe.session.user)
	if VIEWER_ROLE in roles and not roles & {"System Manager", REQUESTER_ROLE, APPROVER_ROLE}:
		frappe.throw(
			_("Учётка просмотра не может добавлять или изменять комментарии."),
			frappe.PermissionError,
		)


def guard_viewer_comment(doc, method=None) -> None:
	# Тип передаёт клиент: Info не должен становиться обходом запрета.
	require_comment_writer()


@frappe.whitelist(methods=["POST", "PUT"])
def add_comment(reference_doctype: str, reference_name: str, content: str, comment_email: str, comment_by: str):
	# Отказываем до извлечения вложений из текста; hook защищает и другие пути записи Comment.
	from frappe.desk.form.utils import add_comment as core_add_comment

	require_comment_writer()
	return core_add_comment(reference_doctype, reference_name, content, comment_email, comment_by)
