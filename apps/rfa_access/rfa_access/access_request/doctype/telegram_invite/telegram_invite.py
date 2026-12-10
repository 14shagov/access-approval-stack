import secrets

import frappe
from frappe import _
from frappe.model.document import Document

# Алфавит без похожих символов: нет 0/O, 1/I/L.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 9


def generate_code(length: int = CODE_LENGTH) -> str:
	"""Код из криптостойкого генератора: 32 символа на позицию, 9 позиций ≈ 45 бит."""
	return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


class TelegramInvite(Document):
	def before_insert(self):
		if not self.code:
			self.code = self._unique_code()

	def validate(self):
		if self.user and "Access Approver" not in frappe.get_roles(self.user):
			frappe.throw(
				_("Приглашение можно выдать только пользователю с ролью согласующего."),
				title=_("Приглашение не создано"),
			)

	def _unique_code(self) -> str:
		for _ in range(10):
			code = generate_code()
			if not frappe.db.exists("Telegram Invite", code):
				return code
		frappe.throw(_("Не удалось сгенерировать уникальный код."))
