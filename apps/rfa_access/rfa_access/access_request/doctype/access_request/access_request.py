import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, nowdate

from rfa_access.access_request import internal
from rfa_access.access_request.approver import resolve_approver

# Поля, которые нельзя менять после создания (меняет только серверный метод).
LOCKED_FIELDS = (
	"employee",
	"employee_name",
	"naming_series",
	"services",
	"valid_until",
	"status",
	"approver",
	"decided_by",
	"decided_at",
	"decided_via",
	"decision_comment",
)

ALLOWED_SERVICES = ("Jira", "GitLab", "Почта", "1С", "Тестовый стенд")


class AccessRequest(Document):
	def before_insert(self):
		# Read Only в Desk не запрещает передавать поля через REST. На входе новая
		# заявка всегда Pending, а назначение и решение принадлежат серверу.
		self.naming_series = "ACC-.####"
		self.status = "Pending"
		self.decided_by = self.decided_at = self.decided_via = self.decision_comment = None
		self.approver = resolve_approver(self)

	def validate(self):
		if self.is_new():
			self.validate_employee()
		self.validate_services()
		self.validate_valid_until()
		self.validate_immutable()

	def validate_employee(self):
		employee = frappe.db.get_value(
			"Employee", self.employee, ["status", "employee_name"], as_dict=True
		)
		if not employee:
			frappe.throw(_("Сотрудник не найден"), title=_("Проверьте данные заявки"))
		if employee.status != "Active":
			frappe.throw(
				_("Сотрудник {0} не активен (статус: {1})").format(employee.employee_name, employee.status),
				title=_("Проверьте данные заявки"),
			)
		self.employee_name = employee.employee_name

	def validate_services(self):
		rows = [row.service for row in (self.services or [])]
		if not rows:
			frappe.throw(_("Укажите хотя бы один сервис"), title=_("Проверьте данные заявки"))
		duplicates = {service for service in rows if rows.count(service) > 1}
		if duplicates:
			frappe.throw(
				_("Сервисы не должны повторяться: {0}").format(", ".join(sorted(duplicates))),
				title=_("Проверьте данные заявки"),
			)
		for service in rows:
			if service not in ALLOWED_SERVICES:
				frappe.throw(
					_("Неизвестный сервис: {0}").format(service),
					title=_("Проверьте данные заявки"),
				)

	def validate_valid_until(self):
		if not self.valid_until:
			return
		if getdate(self.valid_until) < getdate(nowdate()):
			frappe.throw(
				_("Срок доступа не может быть в прошлом"),
				title=_("Проверьте данные заявки"),
			)

	def validate_immutable(self):
		"""После создания заявку нельзя редактировать.

		Исключение — внутреннее обновление кодом приложения (internal.mark_internal()),
		которое выставляет только серверный код, а не пользователь.
		"""
		if self.is_new() or internal.is_internal():
			return

		before = self.get_doc_before_save()
		if not before:
			return

		changed = [field for field in LOCKED_FIELDS if self.get(field) != before.get(field)]
		if changed:
			frappe.throw(
				_("Заявку нельзя изменять после создания. Отмените её и создайте новую."),
				title=_("Изменение запрещено"),
			)

	def on_trash(self):
		if internal.is_internal():
			return
		frappe.throw(
			_("Удалять заявки нельзя."),
			title=_("Удаление запрещено"),
		)
