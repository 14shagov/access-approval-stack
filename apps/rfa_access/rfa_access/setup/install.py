"""Воспроизводимая настройка: роли, компания, тестовые пользователи и сотрудники.

Все функции идемпотентны: повторный запуск ничего не дублирует и не сбрасывает пароли.
Пароли не хранятся в коде: их приносит bootstrap.sh через переменные окружения
(RFA_PW_*), функция sync_passwords() выставляет их только на время настройки.
"""

import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe

ROLES = ("Access Requester", "Access Approver", "Access Viewer", "Access Integration")

COMPANY_NAME = os.environ.get("RFA_COMPANY_NAME", "RFA Demo")
COMPANY_ABBR = os.environ.get("RFA_COMPANY_ABBR", "RFA")
COMPANY_COUNTRY = os.environ.get("RFA_COMPANY_COUNTRY", "Russian Federation")
COMPANY_CURRENCY = os.environ.get("RFA_COMPANY_CURRENCY", "RUB")

# Демо-сотрудники без учётных записей («новички» для заявок, руководитель — Мария)
DEMO_NEWCOMERS = (
	("Олег", "Петров", "Male"),
	("Елена", "Смирнова", "Female"),
	("Павел", "Козлов", "Male"),
)

# email, имя, роли, руководитель (email), нужен ли Employee
TEST_USERS = (
	("dmitry@example.local", "Dmitry", ("Access Approver",), None, True),
	("maria@example.local", "Maria", ("Access Approver",), "dmitry@example.local", True),
	("ivan@example.local", "Ivan", ("Access Requester",), "maria@example.local", True),
	("anna@example.local", "Anna", ("Access Requester",), "maria@example.local", True),
	("viewer@example.local", "Viewer", ("Access Viewer",), None, False),
	("activepieces-svc@example.local", "Activepieces Service", ("Access Integration",), None, False),
)

PASSWORD_ENV = {
	"dmitry@example.local": "RFA_PW_DMITRY",
	"maria@example.local": "RFA_PW_MARIA",
	"ivan@example.local": "RFA_PW_IVAN",
	"anna@example.local": "RFA_PW_ANNA",
	"viewer@example.local": "RFA_PW_VIEWER",
	"activepieces-svc@example.local": "RFA_PW_ACTIVEPIECES_SVC",
}


# --- роли ---------------------------------------------------------------------


def ensure_roles() -> list[str]:
	"""Роли должны существовать до синхронизации DocType: в JSON указаны DocPerm на них."""
	created = []
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)
			created.append(role)
	if created:
		frappe.db.commit()
	return created


# --- компания -----------------------------------------------------------------


def ensure_company() -> str:
	"""Минимально инвазивно создаёт компанию тем же кодом, что и мастер настройки."""
	existing = frappe.get_all("Company", pluck="name", limit=1)
	if existing:
		return existing[0]

	# Повторяем шаги мастера настройки ERPNext, но без интерфейса:
	# 1) базовые записи (единицы измерения, типы складов, должности и т. п.),
	# 2) финансовый год и компания с типовым планом счетов.
	from erpnext.setup.setup_wizard.operations import install_fixtures as fixtures

	fixtures.install(COMPANY_COUNTRY)

	year = frappe.utils.getdate().year
	args = frappe._dict(
		{
			"company_name": COMPANY_NAME,
			"company_abbr": COMPANY_ABBR,
			"currency": COMPANY_CURRENCY,
			"country": COMPANY_COUNTRY,
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
		}
	)
	fixtures.install_company(args)

	defaults = frappe.get_single("Global Defaults")
	defaults.default_company = COMPANY_NAME
	defaults.default_currency = COMPANY_CURRENCY
	defaults.country = COMPANY_COUNTRY
	defaults.save(ignore_permissions=True)

	frappe.db.commit()
	return COMPANY_NAME


# --- справочники --------------------------------------------------------------


def ensure_genders() -> None:
	"""Frappe создаёт эти записи мастером настройки; мы его не проходим — создаём сами."""
	for gender in ("Male", "Female"):
		if not frappe.db.exists("Gender", gender):
			frappe.get_doc({"doctype": "Gender", "gender": gender}).insert(ignore_permissions=True)


# --- пользователи и сотрудники ------------------------------------------------


def ensure_user(email: str, first_name: str, roles: tuple[str, ...]) -> str:
	user = frappe.db.get_value("User", email)
	if not user:
		doc = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": first_name,
				"user_type": "System User",
				"send_welcome_email": 0,
				"enabled": 1,
				"roles": [{"role": role} for role in roles],
			}
		)
		doc.insert(ignore_permissions=True)
		user = doc.name
	else:
		doc = frappe.get_doc("User", user)
		existing_roles = {row.role for row in doc.roles}
		missing = [role for role in roles if role not in existing_roles]
		if missing:
			for role in missing:
				doc.append("roles", {"role": role})
			doc.save(ignore_permissions=True)
	return user


def ensure_employee(user: str, first_name: str, company: str, reports_to: str | None) -> str:
	employee = frappe.db.get_value("Employee", {"user_id": user}, "name")
	reports_to_employee = (
		frappe.db.get_value("Employee", {"user_id": reports_to}, "name") if reports_to else None
	)
	if not employee:
		doc = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": first_name,
				"employee_name": first_name,
				"user_id": user,
				"company": company,
				"status": "Active",
				"date_of_joining": frappe.utils.nowdate(),
				"date_of_birth": "1990-01-01",
				"gender": "Female" if first_name in ("Maria", "Anna") else "Male",
				"reports_to": reports_to_employee,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc.name

	doc = frappe.get_doc("Employee", employee)
	changed = False
	if reports_to_employee and doc.reports_to != reports_to_employee:
		doc.reports_to = reports_to_employee
		changed = True
	if doc.company != company:
		doc.company = company
		changed = True
	if doc.status != "Active":
		doc.status = "Active"
		changed = True
	if changed:
		doc.save(ignore_permissions=True)
	return doc.name


def ensure_settings(fallback_approver: str) -> None:
	settings = frappe.get_single("Access Request Settings")
	if settings.fallback_approver != fallback_approver:
		settings.fallback_approver = fallback_approver
		settings.save(ignore_permissions=True)


def ensure_timezone(tz: str) -> str:
	"""Применяет зону bootstrap и наследуемую зону только именованных демо-учёток."""
	from frappe.core.doctype.system_settings.system_settings import clear_system_settings_cache

	target = tz.strip()
	try:
		ZoneInfo(target)
	except (ValueError, ZoneInfoNotFoundError):
		frappe.throw("RFA_TIMEZONE должен быть часовым поясом IANA, например Europe/Moscow.")
	stored = frappe.db.get_single_value("System Settings", "time_zone")
	previous = stored or frappe.utils.get_system_timezone()
	if stored != target:
		# Меняем только этот параметр. Сохранение всего Single валидирует и
		# изменяет несвязанные настройки; на старом сайте language может быть пуст.
		frappe.db.set_single_value("System Settings", "time_zone", target)
	if frappe.db.get_default("time_zone") != target:
		frappe.db.set_default("time_zone", target)
	# Не меняем сторонних пользователей и персональные зоны демо-учёток, отличные от дефолта.
	for user in ("Administrator", *PASSWORD_ENV):
		zone = frappe.db.get_value("User", user, "time_zone")
		if zone != target and zone in (None, "", previous):
			frappe.db.set_value("User", user, "time_zone", target, update_modified=False)
			frappe.clear_cache(user=user)
	clear_system_settings_cache()
	frappe.local.system_settings = None
	return target


def ensure_demo_newcomers(company: str, manager_email: str = "maria@example.local") -> list[str]:
	"""Создаёт демо-сотрудников без учётных записей («новички», подчинённые Марии)."""
	reports_to_employee = frappe.db.get_value("Employee", {"user_id": manager_email}, "name")
	if not reports_to_employee:
		return []
	names = []
	for first_name, last_name, gender in DEMO_NEWCOMERS:
		full_name = f"{first_name} {last_name}"
		existing = frappe.db.get_value(
			"Employee",
			{"company": company, "employee_name": full_name, "user_id": ("is", "not set")},
			"name",
		)
		if existing:
			doc = frappe.get_doc("Employee", existing)
			changed = False
			if reports_to_employee and doc.reports_to != reports_to_employee:
				doc.reports_to = reports_to_employee
				changed = True
			if doc.status != "Active":
				doc.status = "Active"
				changed = True
			if changed:
				doc.save(ignore_permissions=True)
			names.append(existing)
			continue

		doc = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": first_name,
				"last_name": last_name,
				"employee_name": full_name,
				"company": company,
				"status": "Active",
				"date_of_joining": frappe.utils.nowdate(),
				"date_of_birth": "1995-01-01",
				"gender": gender,
				"reports_to": reports_to_employee,
			}
		)
		doc.insert(ignore_permissions=True)
		names.append(doc.name)
	return names


def remove_employee_role(user: str) -> None:
	"""Убирает роль Employee у учётки без записи Employee (просмотр, интеграция)."""
	if not frappe.db.exists("User", user):
		return
	if frappe.db.get_value("Employee", {"user_id": user}):
		return
	doc = frappe.get_doc("User", user)
	stale = [row for row in doc.roles if row.role == "Employee"]
	if not stale:
		return
	for row in stale:
		doc.roles.remove(row)
	doc.save(ignore_permissions=True)


def create_default_data() -> dict:
	"""Создаёт компанию, пользователей, сотрудников и настройки. Без паролей."""
	ensure_roles()
	ensure_genders()
	company = ensure_company()

	for email, first_name, roles, _manager, _is_employee in TEST_USERS:
		ensure_user(email, first_name, roles)

	for email, first_name, _roles, manager, is_employee in TEST_USERS:
		if is_employee:
			ensure_employee(email, first_name, company, manager)

	# ERPNext выдаёт роль Employee учётке, связанной с сотрудником. Учётка просмотра и
	# служебная учётка интеграции сотрудниками не являются, и роль Employee дала бы им
	# доступ к карточкам с персональными данными. Снимаем её там, где записи Employee нет.
	for email, _first_name, _roles, _manager, is_employee in TEST_USERS:
		if not is_employee:
			remove_employee_role(email)

	ensure_demo_newcomers(company)
	ensure_settings("dmitry@example.local")
	frappe.db.commit()
	return {"company": company}


def sync_passwords() -> dict:
	"""Выставляет пароли из переменных окружения. Без переменных ничего не трогает."""
	updated = []
	for email, env_name in PASSWORD_ENV.items():
		password = os.environ.get(env_name)
		if not password:
			continue
		if not frappe.db.exists("User", email):
			continue
		frappe.utils.password.update_password(email, password, logout_all_sessions=True)
		updated.append(email)
	frappe.db.commit()
	return {"updated": updated}


# --- хуки ---------------------------------------------------------------------


def before_install() -> None:
	ensure_roles()


def before_migrate() -> None:
	ensure_roles()


def after_install() -> None:
	create_default_data()


def after_migrate() -> None:
	# Лечим отсутствующие роли и данные на существующих сайтах.
	ensure_roles()
	if tz := os.environ.get("RFA_TIMEZONE"):
		ensure_timezone(tz)
	companies = frappe.get_all("Company", pluck="name", limit=1)
	if companies:
		ensure_genders()
		ensure_demo_newcomers(companies[0])
	from rfa_access.setup.desk import setup_desk

	# Рабочий стол: карточки, график, Workspace, права просмотра (идемпотентно).
	setup_desk()
