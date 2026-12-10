"""Webhook ERPNext → Activepieces: создаётся приложением идемпотентно."""

import frappe
from frappe import _

WEBHOOK_NAME = "RFA Access Request Notification"
WEBHOOK_SECRET_HEADER = "X-Rfa-Webhook-Secret"


def ensure_webhook(secret: str | None = None, url: str | None = None) -> str | None:
	"""Создаёт или обновляет Webhook. Без URL запись не создаётся: Frappe её не пропустит."""
	url = url or frappe.db.get_single_value("Access Request Settings", "notification_webhook_url") or ""
	if not url:
		return None
	existing = frappe.db.exists("Webhook", WEBHOOK_NAME)

	payload = {
		"doctype": "Webhook",
		"name": WEBHOOK_NAME,
		"webhook_doctype": "Access Request",
		"webhook_docevent": "after_insert",
		"condition": 'doc.status == "Pending"',
		"request_url": url,
		"request_method": "POST",
		"request_structure": "JSON",
		"enabled": 1,
		"is_dynamic_url": 0,
		"timeout": 10,
		"webhook_json": '{"name": "{{ doc.name }}", "event": "access_request.created"}',
	}

	if existing:
		doc = frappe.get_doc("Webhook", existing)
		for key, value in payload.items():
			if key in ("doctype", "webhook_doctype", "webhook_docevent"):
				continue
			doc.set(key, value)
		doc.webhook_headers = []
		doc.append("webhook_headers", {"key": "Content-Type", "value": "application/json"})
		if secret:
			doc.append("webhook_headers", {"key": WEBHOOK_SECRET_HEADER, "value": secret})
		doc.save(ignore_permissions=True)
	else:
		doc = frappe.get_doc(payload)
		doc.append("webhook_headers", {"key": "Content-Type", "value": "application/json"})
		if secret:
			doc.append("webhook_headers", {"key": WEBHOOK_SECRET_HEADER, "value": secret})
		doc.insert(ignore_permissions=True)

	frappe.db.commit()
	return doc.name


def set_webhook_url(url: str) -> str:
	"""Вызывается bootstrap: обновляет URL и в настройках, и в записи Webhook."""
	frappe.db.set_single_value("Access Request Settings", "notification_webhook_url", url)
	doc = frappe.get_doc("Webhook", WEBHOOK_NAME)
	if doc.request_url != url:
		doc.request_url = url
		doc.save(ignore_permissions=True)
	frappe.db.commit()
	return doc.name


def ensure_api_keys(user: str, secret: str | None = None) -> dict:
	"""Идемпотентно выдаёт api_key и (если передан) api_secret.

	Секрет нельзя прочитать обратно: поле Password шифруется и при чтении маскируется.
	Поэтому секрет генерирует bootstrap и передаёт его сюда; функция сообщает только ключ.
	"""
	if not frappe.db.exists("User", user):
		frappe.throw(_("Пользователь не найден: {0}").format(user))

	doc = frappe.get_doc("User", user)
	if not doc.api_key:
		doc.api_key = frappe.generate_hash(length=15)
	if secret:
		# Значение приходит из .env: повторный запуск выставляет то же самое.
		doc.api_secret = secret
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return {"api_key": doc.api_key, "has_secret": bool(secret or doc.get_password("api_secret", raise_exception=False))}
