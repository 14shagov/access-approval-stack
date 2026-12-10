"""Публичные методы приложения, доступные через API.

`decide_access_request` — единственный вход для решения; канал Telegram включается
параметром `telegram_user_id` и работает только для служебного пользователя интеграции.
Остальные методы — служебные, тоже только для роли `Access Integration`.
"""

import frappe

from rfa_access.access_request.decisions import apply_decision


def _telegram():
	from rfa_access.access_request import telegram

	return telegram


@frappe.whitelist(methods=["POST"])
def decide_access_request(name: str, decision: str, comment: str | None = None, telegram_user_id: str | None = None):
	"""Принять решение по заявке.

	Канал ERPNext: актор — текущий пользователь сессии.
	Канал Telegram: передаётся `telegram_user_id`; актор определяется по активной привязке,
	вызывать может только пользователь с ролью `Access Integration`.
	"""
	if telegram_user_id:
		telegram = _telegram()
		telegram.require_integration()
		return telegram.decide_from_telegram(name, decision, telegram_user_id)

	return apply_decision(name, decision, frappe.session.user, comment=comment, via="ERPNext")


@frappe.whitelist(methods=["POST"])
def telegram_bind(code: str, telegram_user_id: str, chat_id: str, chat_type: str, telegram_username: str | None = None):
	return _telegram().bind(code, telegram_user_id, chat_id, chat_type, telegram_username)


@frappe.whitelist(methods=["POST"])
def telegram_whoami(telegram_user_id: str):
	return _telegram().whoami(telegram_user_id)


@frappe.whitelist(methods=["POST"])
def telegram_pending(telegram_user_id: str, chat_id: str, page: int = 1, undelivered: bool = False):
	return _telegram().pending(telegram_user_id, chat_id, page, undelivered)


@frappe.whitelist(methods=["POST"])
def telegram_unbind(telegram_user_id: str):
	return _telegram().unbind(telegram_user_id)


@frappe.whitelist(methods=["POST"])
def prepare_notification(name: str):
	return _telegram().prepare_notification(name)


@frappe.whitelist(methods=["POST"])
def claim_telegram_notification(name: str, chat_id: str):
	return _telegram().claim_notification(name, chat_id)


@frappe.whitelist(methods=["POST"])
def register_telegram_message(name: str, chat_id: str, message_id: str):
	return _telegram().register_message(name, chat_id, message_id)


@frappe.whitelist(methods=["POST"])
def get_telegram_messages(name: str):
	return _telegram().get_messages(name)


@frappe.whitelist()
def ensure_invite(user: str, days: int = 14, max_uses: int = 10):
	"""Служебный вызов для bootstrap: вернуть код активного приглашения пользователя."""
	return _telegram().ensure_invite(user, int(days), int(max_uses))


@frappe.whitelist()
def create_invite(user: str, days: int = 14, max_uses: int = 10):
	return _telegram().create_invite(user, int(days), int(max_uses))
