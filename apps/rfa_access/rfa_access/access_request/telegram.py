"""Привязка Telegram и методы интеграции.

Все методы вызываются служебным пользователем с ролью `Access Integration`.
Коды приглашений и привязки не видны обычным ролям: права на DocType `Telegram Invite`
и `Telegram Binding` есть только у System Manager, а методы требуют роль интеграции.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

from rfa_access.access_request import exceptions as ex
from rfa_access.access_request.decisions import apply_decision

INTEGRATION_ROLE = "Access Integration"
APPROVER_ROLE = "Access Approver"
PENDING_PAGE_SIZE = 10
DELIVERY_LEASE_SECONDS = 120
MESSAGE_DOCTYPE = "Access Request Telegram Message"

# Нейтральный текст: одинаков для неверного и несуществующего кода.
INVALID_CODE_MESSAGE = "Неверный или недействительный код."


def require_integration() -> None:
	if INTEGRATION_ROLE not in frappe.get_roles(frappe.session.user):
		frappe.throw(
			_("Метод доступен только служебному пользователю интеграции."),
			exc=ex.AccessRequestForbidden,
		)


def normalize_code(code: str | None) -> str:
	"""Нормализация: регистр, пробелы и дефисы не важны."""
	if not code:
		return ""
	return "".join(ch for ch in str(code).upper() if ch.isalnum())


# --- защита от перебора --------------------------------------------------------

# Счётчик неудачных попыток живёт в кэше (Redis). При перезапуске Redis счётчики
# теряются — это осознанный компромисс: лимит защищает от перебора, а не является
# данными учёта; окно короткое, а успешная привязка очищает счётчик.
def _attempt_key(telegram_user_id: str) -> str:
	return f"rfa:telegram_bind_attempts:{telegram_user_id}"


def _limits() -> tuple[int, int]:
	settings = frappe.get_single("Access Request Settings")
	limit = int(settings.max_bind_attempts or 5)
	window = int(settings.bind_attempt_window_minutes or 10)
	return limit, window


def check_rate_limit(telegram_user_id: str) -> None:
	limit, _window = _limits()
	attempts = int(frappe.cache.get_value(_attempt_key(telegram_user_id)) or 0)
	if attempts >= limit:
		frappe.throw(
			_("Слишком много попыток привязки. Попробуйте позже."),
			exc=ex.TelegramRateLimited,
		)


def register_failure(telegram_user_id: str) -> None:
	limit, window = _limits()
	key = _attempt_key(telegram_user_id)
	attempts = int(frappe.cache.get_value(key) or 0) + 1
	frappe.cache.set_value(key, attempts, expires_in_sec=window * 60)


def clear_failures(telegram_user_id: str) -> None:
	frappe.cache.delete_value(_attempt_key(telegram_user_id))


def attempts_left(telegram_user_id: str) -> int:
	limit, _window = _limits()
	attempts = int(frappe.cache.get_value(_attempt_key(telegram_user_id)) or 0)
	return max(0, limit - attempts)


# --- привязка ------------------------------------------------------------------


def active_binding(telegram_user_id: str, for_update: bool = False):
	return frappe.db.get_value(
		"Telegram Binding",
		{"telegram_user_id": str(telegram_user_id), "is_active": 1},
		["name", "user", "chat_id", "telegram_user_id"],
		as_dict=True,
		for_update=for_update,
	)


def bind(code, telegram_user_id, chat_id, chat_type, telegram_username=None) -> dict:
	require_integration()

	telegram_user_id = str(telegram_user_id or "").strip()
	chat_id = str(chat_id or "").strip()
	if not telegram_user_id or not chat_id:
		frappe.throw(_("Нужны telegram_user_id и chat_id."), exc=ex.TelegramBindError)

	if chat_type != "private":
		frappe.throw(
			_("Привязать бота можно только в личном чате. В группе привязка невозможна."),
			exc=ex.TelegramBindError,
		)

	check_rate_limit(telegram_user_id)

	normalized = normalize_code(code)
	invite = None
	if normalized:
		# Блокируем строку приглашения: использование кода атомарно.
		invite = frappe.db.get_value(
			"Telegram Invite",
			{"code": normalized},
			["name", "user", "expires_at", "max_uses", "used_count", "is_active"],
			as_dict=True,
			for_update=True,
		)

	existing = active_binding(telegram_user_id, for_update=True)

	# Уже привязан к другому пользователю — просим сначала отвязаться.
	if existing and (not invite or existing.user != invite.user):
		frappe.throw(
			_("Этот Telegram уже привязан к другому пользователю. Сначала отправьте /unbind."),
			exc=ex.TelegramBindError,
		)

	# Повторная привязка того же пользователя идемпотентна и не тратит код.
	if existing and invite and existing.user == invite.user:
		clear_failures(telegram_user_id)
		return {
			"ok": True,
			"result": "already_bound",
			"binding": existing.name,
			"user": existing.user,
			"chat_id": existing.chat_id,
		}

	valid = (
		invite
		and invite.is_active
		and get_datetime(invite.expires_at) >= now_datetime()
		and invite.used_count < invite.max_uses
	)
	if not valid:
		register_failure(telegram_user_id)
		frappe.throw(_(INVALID_CODE_MESSAGE), exc=ex.TelegramBindError)

	if APPROVER_ROLE not in frappe.get_roles(invite.user):
		register_failure(telegram_user_id)
		frappe.throw(
			_("Приглашение выдано пользователю без роли согласующего."),
			exc=ex.TelegramBindError,
		)

	if not frappe.db.get_value("User", invite.user, "enabled"):
		register_failure(telegram_user_id)
		frappe.throw(
			_("Пользователь приглашения отключён."),
			exc=ex.TelegramBindError,
		)

	frappe.db.set_value(
		"Telegram Invite",
		invite.name,
		"used_count",
		invite.used_count + 1,
		update_modified=False,
	)

	binding = frappe.get_doc(
		{
			"doctype": "Telegram Binding",
			"telegram_user_id": telegram_user_id,
			"chat_id": chat_id,
			"user": invite.user,
			"invite": invite.name,
			"telegram_username": telegram_username,
			"bound_at": now_datetime(),
			"is_active": 1,
		}
	).insert(ignore_permissions=True)

	clear_failures(telegram_user_id)
	return {
		"ok": True,
		"result": "bound",
		"binding": binding.name,
		"user": binding.user,
		"chat_id": binding.chat_id,
	}


def unbind(telegram_user_id) -> dict:
	require_integration()
	binding = active_binding(str(telegram_user_id), for_update=True)
	if not binding:
		return {"ok": True, "result": "already_unbound"}
	frappe.db.set_value("Telegram Binding", binding.name, "is_active", 0, update_modified=False)
	return {"ok": True, "result": "unbound", "binding": binding.name}


def whoami(telegram_user_id) -> dict:
	require_integration()
	binding = active_binding(str(telegram_user_id))
	if not binding:
		return {
			"ok": True,
			"bound": False,
			"message": "Не привязан. Отправьте /start КОД.",
		}
	user = binding.user
	enabled = bool(frappe.db.get_value("User", user, "enabled"))
	roles = [role for role in frappe.get_roles(user) if role not in ("All", "Guest", "Desk User")]
	pending_count = frappe.db.count("Access Request", _pending_filters(user)) if enabled and APPROVER_ROLE in roles else 0
	return {
		"ok": True,
		"bound": True,
		"user": user,
		"user_full_name": frappe.db.get_value("User", user, "full_name"),
		"enabled": enabled,
		"roles": roles,
		"pending_requests": pending_count,
	}


def _pending_filters(user: str) -> dict:
	return {"approver": user, "status": "Pending"}


def _require_active_approver(user: str) -> None:
	if not frappe.db.get_value("User", user, "enabled"):
		frappe.throw(_("Пользователь привязки отключён."), exc=ex.AccessRequestForbidden)
	if APPROVER_ROLE not in frappe.get_roles(user):
		frappe.throw(_("Пользователь привязки не является согласующим."), exc=ex.AccessRequestForbidden)


def pending(telegram_user_id: str, chat_id: str, page: int = 1, undelivered: bool = False) -> dict:
	"""Вручную — страница всех Pending; после привязки — первая десятка без карточки в этом чате."""
	require_integration()
	binding = active_binding(telegram_user_id)
	if not binding or binding.chat_id != chat_id:
		return {"bound": False}
	_require_active_approver(binding.user)
	if not 1 <= page <= 999_999 or (undelivered and page != 1):
		frappe.throw(_("Некорректный номер страницы."), exc=ex.TelegramBindError)

	# Низкоуровневый запрос под учёткой интеграции, строго к назначенному согласующему,
	# взятому из активной привязки. LEFT JOIN нужен только для автоматической доставки.
	request = frappe.qb.DocType("Access Request")
	query = frappe.qb.from_(request).select(request.name)
	for field, value in _pending_filters(binding.user).items():
		query = query.where(request[field] == value)
	if undelivered:
		message = frappe.qb.DocType(MESSAGE_DOCTYPE)
		query = query.left_join(message).on((message.request == request.name) & (message.chat_id == chat_id))
		query = query.where(message.name.isnull())
	rows = query.orderby(request.creation, request.name).limit(PENDING_PAGE_SIZE + 1).offset(
		(page - 1) * PENDING_PAGE_SIZE
	).run()
	return {
		"bound": True,
		"requests": [_message_payload(frappe.get_doc("Access Request", row[0])) for row in rows[:PENDING_PAGE_SIZE]],
		"has_more": len(rows) > PENDING_PAGE_SIZE,
	}


# --- уведомления ---------------------------------------------------------------


def _message_payload(doc) -> dict:
	"""Только те поля, которые нужны для сообщения."""
	employee_name = frappe.db.get_value("Employee", doc.employee, "employee_name") or doc.employee
	return {
		"name": doc.name,
		"employee": employee_name,
		"services": [row.service for row in (doc.services or [])],
		"valid_until": str(doc.valid_until) if doc.valid_until else None,
		"author": doc.owner,
	}


def prepare_notification(name: str) -> dict:
	require_integration()
	if not frappe.db.exists("Access Request", name):
		frappe.throw(_("Заявка не найдена."), exc=ex.AccessRequestNotFound)

	doc = frappe.get_doc("Access Request", name)
	approver = doc.approver
	payload = _message_payload(doc)

	recipients = []
	if approver and frappe.db.get_value("User", approver, "enabled"):
		if APPROVER_ROLE in frappe.get_roles(approver):
			recipients = frappe.get_all(
				"Telegram Binding",
				filters={"user": approver, "is_active": 1},
				fields=["chat_id"],
				pluck="chat_id",
			)

	if not recipients:
		doc.add_comment("Info", _("Нет привязанного Telegram у согласующего"))
		return {"ok": True, "chat_ids": [], "message": payload, "approver": approver}

	return {"ok": True, "chat_ids": recipients, "message": payload, "approver": approver}


def _delivery_key(name: str, chat_id: str) -> str:
	return f"rfa:telegram_delivery:{name}:{chat_id}"


def claim_notification(name: str, chat_id: str) -> dict:
	"""Сериализует обычную доставку и догоняющую отправку по паре (заявка, чат)."""
	require_integration()
	row = frappe.db.get_value("Access Request", name, ["status", "approver"], as_dict=True)
	if not row or row.status != "Pending" or not row.approver:
		return {"claimed": False, "reason": "ineligible"}
	if not frappe.db.get_value("User", row.approver, "enabled") or APPROVER_ROLE not in frappe.get_roles(row.approver):
		return {"claimed": False, "reason": "ineligible"}
	if not frappe.db.exists("Telegram Binding", {"user": row.approver, "chat_id": chat_id, "is_active": 1}):
		return {"claimed": False, "reason": "ineligible"}

	filters = {"request": name, "chat_id": chat_id}
	if frappe.db.exists(MESSAGE_DOCTYPE, filters):
		return {"claimed": False, "reason": "sent"}
	key = frappe.cache.make_key(_delivery_key(name, chat_id))
	if not frappe.cache.set(key, 1, nx=True, ex=DELIVERY_LEASE_SECONDS):
		return {"claimed": False, "reason": "busy"}
	# Повторяем чтение без прежнего snapshot: первая доставка могла записаться
	# перед получением аренды. FOR UPDATE освобождается при завершении этого POST.
	if frappe.db.get_value(MESSAGE_DOCTYPE, filters, "name", for_update=True):
		return {"claimed": False, "reason": "sent"}
	return {"claimed": True}


def register_message(name: str, chat_id, message_id) -> dict:
	require_integration()
	if not frappe.db.exists("Access Request", name):
		frappe.throw(_("Заявка не найдена."), exc=ex.AccessRequestNotFound)
	chat_id = str(chat_id)
	message_id = str(message_id)

	existing = frappe.db.get_value(
		"Access Request Telegram Message",
		{"request": name, "chat_id": chat_id},
		"name",
	)
	if existing:
		frappe.db.set_value(
			"Access Request Telegram Message",
			existing,
			"message_id",
			message_id,
			update_modified=False,
		)
		return {"ok": True, "result": "updated", "name": existing}

	doc = frappe.get_doc(
		{
			"doctype": "Access Request Telegram Message",
			"request": name,
			"chat_id": chat_id,
			"message_id": message_id,
			"sent_at": now_datetime(),
		}
	).insert(ignore_permissions=True)
	return {"ok": True, "result": "created", "name": doc.name}


def get_messages(name: str) -> dict:
	require_integration()
	rows = frappe.get_all(
		"Access Request Telegram Message",
		filters={"request": name},
		fields=["chat_id", "message_id", "sent_at"],
	)
	summary = None
	if frappe.db.exists("Access Request", name):
		summary = _message_payload(frappe.get_doc("Access Request", name))
	return {"ok": True, "name": name, "messages": rows, "summary": summary}


# --- решение канала Telegram ---------------------------------------------------


def decide_from_telegram(name: str, decision: str, telegram_user_id) -> dict:
	"""Канал Telegram: актор определяется по активной привязке, не по параметру."""
	binding = active_binding(str(telegram_user_id))
	if not binding:
		frappe.throw(
			_("Telegram не привязан. Отправьте /start КОД."),
			exc=ex.AccessRequestNotBound,
		)
	_require_active_approver(binding.user)
	return apply_decision(name, decision, binding.user, via="Telegram")


# --- приглашения ---------------------------------------------------------------


def ensure_invite(user: str, days: int = 14, max_uses: int = 10) -> str:
	"""Идемпотентно: если активное приглашение пользователя есть, возвращает его код."""
	existing = frappe.get_all(
		"Telegram Invite",
		filters={"user": user, "is_active": 1},
		fields=["name"],
		order_by="creation desc",
		limit=1,
	)
	if existing:
		return existing[0].name

	doc = frappe.get_doc(
		{
			"doctype": "Telegram Invite",
			"user": user,
			"expires_at": add_to_date(now_datetime(), days=days),
			"max_uses": max_uses,
			"is_active": 1,
			"note": "Создано автоматически при настройке стенда",
		}
	).insert(ignore_permissions=True)
	return doc.name


def create_invite(user: str, days: int = 14, max_uses: int = 10) -> str:
	"""Новое приглашение (для scripts/invite.sh)."""
	doc = frappe.get_doc(
		{
			"doctype": "Telegram Invite",
			"user": user,
			"expires_at": add_to_date(now_datetime(), days=days),
			"max_uses": max_uses,
			"is_active": 1,
			"note": "Создано вручную",
		}
	).insert(ignore_permissions=True)
	return doc.name
