"""Внутренний флаг для изменений служебных полей.

Заявку нельзя редактировать обычным сохранением: статус и поля решения меняет только
серверный метод (этап 8). Флаг живёт в `frappe.flags` — это состояние процесса внутри
запроса, внешний REST/API не может его выставить. Выставлять его имеет право только код
приложения, который сам проверил права и состояние заявки.
"""

import frappe

INTERNAL_FLAG = "rfa_internal_update"


def mark_internal() -> None:
	frappe.flags[INTERNAL_FLAG] = True


def is_internal() -> bool:
	return bool(frappe.flags.get(INTERNAL_FLAG))


def clear_internal() -> None:
	frappe.flags.pop(INTERNAL_FLAG, None)
