"""Стабильные типы ошибок решения по заявке.

Frappe формирует в ответе `exc_type` из имени класса исключения, а HTTP-код — из
атрибута `http_status_code`. Поэтому каждый тип ошибки — отдельный класс.
"""

import frappe


class AccessRequestDecisionError(frappe.ValidationError):
	http_status_code = 417


class AccessRequestNotFound(AccessRequestDecisionError):
	http_status_code = 404


class AccessRequestForbidden(AccessRequestDecisionError):
	http_status_code = 403


class AccessRequestSelfDecision(AccessRequestForbidden):
	pass


class AccessRequestNotApprover(AccessRequestForbidden):
	pass


class AccessRequestAlreadyDecided(AccessRequestDecisionError):
	http_status_code = 409


class AccessRequestChannelDisabled(AccessRequestDecisionError):
	http_status_code = 400


class AccessRequestNotBound(AccessRequestForbidden):
	pass


class TelegramBindError(AccessRequestDecisionError):
	http_status_code = 400


class TelegramRateLimited(TelegramBindError):
	http_status_code = 429
