"""Фильтры служебного сброса. Не является HTTP API."""

import frappe

from rfa_access.setup.webhook import WEBHOOK_NAME

_REQUEST = "Access Request"
_REQUEST_NAMES = "SELECT `name` FROM `tabAccess Request`"
# Сначала зависимые строки, затем заявки. Только эти таблицы могут измениться.
_SCOPES = (
	(
		"Access Request Service",
		f"`parenttype` = %(request)s AND `parent` IN ({_REQUEST_NAMES})",
	),
	("Access Request Telegram Message", f"`request` IN ({_REQUEST_NAMES})"),
	("Webhook Request Log", "`webhook` = %(webhook)s AND `reference_doctype` = %(request)s"),
	("Version", f"`ref_doctype` = %(request)s AND `docname` IN ({_REQUEST_NAMES})"),
	("Comment", f"`reference_doctype` = %(request)s AND `reference_name` IN ({_REQUEST_NAMES})"),
	(_REQUEST, "1 = 1"),
)
_PARAMS = {"request": _REQUEST, "webhook": WEBHOOK_NAME}


def _require_innodb() -> None:
	tables = tuple(f"tab{doctype}" for doctype, _ in _SCOPES)
	engines = dict(
		frappe.db.sql(
			"""SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES
			   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN %(tables)s""",
			{"tables": tables},
		)
	)
	if any(engines.get(table) != "InnoDB" for table in tables):
		raise RuntimeError("Reset requires every target table to use InnoDB")


def reset_demo(confirm: bool = False) -> dict[str, int]:
	"""Точка входа bench для scripts/reset-demo.sh; коммит выполняет только bench."""
	if type(confirm) is not bool:
		raise ValueError("Reset confirmation must be a boolean")

	counts = {
		doctype: frappe.db.sql(f"SELECT COUNT(*) FROM `tab{doctype}` WHERE {where}", _PARAMS)[0][0]
		for doctype, where in _SCOPES
	}
	if not confirm:
		return counts

	_require_innodb()
	frappe.db.savepoint("rfa_reset_demo")
	try:
		# Без хуков delete_doc: не меняем серию и не трогаем внешние ссылки или настройки.
		for doctype, where in _SCOPES:
			frappe.db.sql(f"DELETE FROM `tab{doctype}` WHERE {where}", _PARAMS)
			if frappe.db.sql("SELECT ROW_COUNT()")[0][0] != counts[doctype]:
				raise RuntimeError("Reset scope changed during maintenance")
	except Exception:
		frappe.db.rollback(save_point="rfa_reset_demo")
		raise
	return counts
