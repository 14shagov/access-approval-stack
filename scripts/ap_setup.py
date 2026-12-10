#!/usr/bin/env python3
"""Холодная настройка Activepieces: API, учётка, переменные и A/B.

В stdout только итоговый JSON, в stderr — сообщения фиксированного формата.
Тела ответов, запросы, секреты и URL в диагностике не печатаются.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from http.client import HTTPException

AP_URL = os.environ.get("AP_INTERNAL_URL", "http://app").rstrip("/")
EMAIL = os.environ.get("AP_ADMIN_EMAIL", "admin@example.local")
PASSWORD = os.environ.get("AP_ADMIN_PASSWORD", "")
FLOWS_DIR = os.environ.get("RFA_FLOWS_DIR", "/opt/rfa/flows")
START_ATTEMPTS = 24
OP_ATTEMPTS = 4
WEBHOOK_PIECE = "@activepieces/piece-webhook"
WEBHOOK_TRIGGER = "catch_webhook"
TRANSIENT_HTTP = {0, 408, 425, 429, 500, 502, 503, 504}
PIECE_MISSING = {"PIECE_NOT_FOUND", "PIECES_METADATA_NOT_FOUND"}
ERROR_TEXT = {
	"INVALID_CREDENTIALS": "неверные учётные данные Activepieces",
	"EXISTING_USER": "учётная запись уже существует",
	"INVITATION_ONLY_SIGN_UP": "регистрация разрешена только по приглашению",
	"AUTHORIZATION": "Activepieces отказал в доступе",
	"VALIDATION": "Activepieces отклонил параметры операции",
	"ENGINE_OPERATION_FAILURE": "воркер Activepieces не смог установить или прочитать пакет",
	"PIECE_NOT_FOUND": "пакет триггера ещё недоступен",
	"PIECES_METADATA_NOT_FOUND": "метаданные триггера ещё недоступны",
	"FLOW_NOT_FOUND": "флоу не найден",
	"FLOW_VERSION_NOT_FOUND": "версия флоу не найдена",
	"INTERNAL_SERVER_ERROR": "внутренняя ошибка Activepieces",
	"TIMEOUT": "истекло время ожидания HTTP",
	"NETWORK": "не удалось обменяться данными с API",
	"BAD_RESPONSE": "ожидался другой формат либо содержимое ответа",
}

VARIABLES = {
	"TELEGRAM_API_BASE": os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org"),
	"TELEGRAM_BOT_TOKEN": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
	"TELEGRAM_WEBHOOK_SECRET": os.environ.get("TELEGRAM_WEBHOOK_SECRET", ""),
	"RFA_WEBHOOK_SECRET": os.environ.get("RFA_WEBHOOK_SECRET", ""),
	"ERP_BASE_URL": os.environ.get("ERP_BASE_URL", "http://frontend:8080"),
	"ERP_API_KEY": os.environ.get("ERP_API_KEY", ""),
	"ERP_API_SECRET": os.environ.get("ERP_API_SECRET", ""),
}

FLOWS = (
	("notify", "RFA · Уведомление о заявке", "__RFA_WEBHOOK_SECRET__", "RFA_WEBHOOK_SECRET"),
	("dispatch", "RFA · События Telegram", "__TELEGRAM_WEBHOOK_SECRET__", "TELEGRAM_WEBHOOK_SECRET"),
)


class SetupError(RuntimeError):
	"""Ожидаемая ошибка с безопасным сообщением для журнала."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
	def redirect_request(self, *args):
		return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def decode(body):
	try:
		data = json.loads(body or b"{}")
	except (ValueError, UnicodeError):
		return {"code": "BAD_RESPONSE"}
	return data if isinstance(data, dict) else {"code": "BAD_RESPONSE"}


def request(path, payload=None, token=None, *, timeout=20):
	data = json.dumps(payload).encode() if payload is not None else None
	headers = {"Content-Type": "application/json"}
	if token:
		headers["Authorization"] = f"Bearer {token}"
	req = urllib.request.Request(f"{AP_URL}/api/v1{path}", data, headers)
	try:
		try:
			with OPENER.open(req, timeout=timeout) as response:
				return response.status, decode(response.read(4_194_304))
		except urllib.error.HTTPError as exc:
			with exc:
				return exc.code, decode(exc.read(16_384))
	except (TimeoutError, urllib.error.URLError, OSError, HTTPException) as exc:
		reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
		return 0, {"code": "TIMEOUT" if isinstance(reason, TimeoutError) else "NETWORK"}


def response_code(data):
	code = data.get("code")
	return code if isinstance(code, str) and code in ERROR_TEXT else "HTTP_ERROR"


def describe(phase, status, data):
	code = response_code(data)
	text = ERROR_TEXT.get(code, "ответ не соответствует ожидаемому; произвольный текст сервера не сохраняется")
	return f"{phase}: HTTP {status:03d}; {code} — {text}"


def log(message):
	print(f"AP setup: {message}", file=sys.stderr, flush=True)


def retry(message, attempt, attempts):
	if attempt >= attempts:
		raise SetupError(message)
	pause = min(attempt * 2, 10)
	log(f"{message}; повтор {attempt + 1}/{attempts} через {pause} с")
	time.sleep(pause)


def checked(phase, path, payload=None, token=None, *, expected=(200,), attempts=OP_ATTEMPTS, valid=None):
	for attempt in range(1, attempts + 1):
		status, data = request(path, payload, token)
		if status in expected and (valid is None or valid(data)):
			return data
		if status in expected:
			data = {"code": "BAD_RESPONSE"}
		elif status not in TRANSIENT_HTTP and response_code(data) not in PIECE_MISSING:
			raise SetupError(describe(phase, status, data))
		retry(describe(phase, status, data), attempt, attempts)


def wait_for_api() -> bool:
	checked("готовность API health", "/health", attempts=START_ATTEMPTS)
	# В 0.93.0 до регистрации первой учётки ключ USER_CREATED отсутствует.
	# Готовность определяем по полям API, а не по наличию учётной записи.
	flags = checked("готовность API flags", "/flags", attempts=START_ATTEMPTS,
		valid=lambda data: isinstance(data.get("USER_CREATED", False), bool)
		and all(isinstance(data.get(key), str) and data[key] for key in ("PUBLIC_URL", "WEBHOOK_URL_PREFIX")))
	log("API health и flags готовы")
	return flags.get("USER_CREATED", False)


def session(data):
	token, project = data.get("token"), data.get("projectId")
	if isinstance(token, str) and token and isinstance(project, str) and project:
		return token, project
	return None


def login(user_created: bool) -> tuple[str, str]:
	credentials = {"email": EMAIL, "password": PASSWORD}
	for attempt in range(1, OP_ATTEMPTS + 1):
		status, data = request("/authentication/sign-in", credentials)
		if status == 200 and (result := session(data)):
			return result
		phase = "вход"
		if not user_created and response_code(data) == "INVALID_CREDENTIALS":
			phase = "создание первой учётной записи"
			status, data = request("/authentication/sign-up", {
				**credentials, "firstName": "Platform", "lastName": "Admin", "trackEvents": False, "newsLetter": False,
			})
			if status in (200, 201) and (result := session(data)):
				log("первая учётная запись создана")
				return result
			# После неопределённого результата сначала снова пробуем войти.
			if status in (200, 201, 409) or response_code(data) == "EXISTING_USER":
				retry(describe(phase, status, data), attempt, OP_ATTEMPTS)
				continue
		if status == 200:
			data = {"code": "BAD_RESPONSE"}
		elif status not in TRANSIENT_HTTP:
			raise SetupError(describe(phase, status, data))
		retry(describe(phase, status, data), attempt, OP_ATTEMPTS)


def ensure_pieces(token: str, version: str) -> None:
	"""Установить точную версию, не ожидая синхронизации всего каталога."""
	if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
		raise SetupError("в определении флоу нужна точная версия пакета webhook")
	path = f"/pieces/{WEBHOOK_PIECE}?version={version}"
	accepted = False
	# Последнее чтение сверяет результат даже после последней попытки записи.
	for attempt in range(1, OP_ATTEMPTS + 2):
		phase = "чтение точной версии webhook"
		status, data = request(path, token=token)
		if status == 200:
			triggers = data.get("triggers")
			if (data.get("name"), data.get("version")) != (WEBHOOK_PIECE, version) or (
				not isinstance(triggers, dict) or WEBHOOK_TRIGGER not in triggers
			):
				raise SetupError(describe(phase, status, {"code": "BAD_RESPONSE"}))
			log(f"точная версия webhook {version} и триггер catch_webhook доступны")
			return
		if status != 404 and status not in TRANSIENT_HTTP:
			raise SetupError(describe(phase, status, data))
		if status == 404 and not accepted and attempt <= OP_ATTEMPTS:
			phase = "установка закреплённого пакета webhook"
			status, data = request("/pieces", {
				"scope": "PLATFORM", "packageType": "REGISTRY", "pieceName": WEBHOOK_PIECE, "pieceVersion": version,
			}, token, timeout=120)
			if status in (201, 409):
				accepted = True
				continue
			if status not in TRANSIENT_HTTP:
				raise SetupError(describe(phase, status, data))
		# При потерянном ответе сначала перечитываем метаданные, а не повторяем запись вслепую.
		retry(describe(phase, status, data), attempt, OP_ATTEMPTS + 1)


def rows_valid(data):
	return isinstance(data.get("data"), list) and not data.get("next")


def upsert_variables(token: str, project_id: str) -> None:
	path = f"/variables?projectId={project_id}&limit=100"
	data = checked("список переменных", path, token=token, valid=rows_valid)
	existing = {row["name"]: row["id"] for row in data["data"]}
	for name, value in VARIABLES.items():
		if not value:
			continue
		for attempt in range(1, OP_ATTEMPTS + 1):
			if name in existing:
				checked(f"обновление переменной {name}", f"/variables/{existing[name]}",
					{"value": value}, token, expected=(200, 204))
				break
			status, result = request("/variables", {"projectId": project_id, "name": name, "value": value}, token)
			if status in (200, 201):
				break
			phase = f"создание переменной {name}"
			if status not in TRANSIENT_HTTP and status != 409:
				raise SetupError(describe(phase, status, result))
			retry(describe(phase, status, result), attempt, OP_ATTEMPTS)
			data = checked("повторное чтение переменных", path, token=token, valid=rows_valid)
			existing = {row["name"]: row["id"] for row in data["data"]}


def flow_ids(token: str, project_id: str, names: set[str]) -> dict[str, str]:
	data = checked("список флоу", f"/flows?projectId={project_id}&limit=100", token=token, valid=rows_valid)
	result = {}
	for row in data["data"]:
		name = row.get("displayName") or (row.get("version") or {}).get("displayName")
		if name not in names:
			continue
		if name in result:
			raise SetupError("найдены дублирующиеся флоу; проверьте проект перед повтором")
		result[name] = row["id"]
	return result


def ensure_flow(token: str, project_id: str, key: str, legacy_display: str, placeholder: str, secret_name: str, *, definition: dict) -> str:
	display = definition["displayName"]
	for attempt in range(1, OP_ATTEMPTS + 1):
		ids = flow_ids(token, project_id, {display, legacy_display})
		# Переименовываем существующий флоу: URL зависит от ID, не от заголовка.
		if len(ids) > 1:
			raise SetupError(f"конфликт названий флоу {key}: найдены прежнее и новое названия")
		flow_id = ids.get(display) or ids.get(legacy_display)
		if flow_id:
			break
		status, data = request("/flows", {"projectId": project_id, "displayName": display}, token)
		if status == 201 and isinstance(data.get("id"), str) and data["id"]:
			flow_id = data["id"]
			break
		phase = f"создание флоу {key}"
		if status == 201:
			data = {"code": "BAD_RESPONSE"}
		elif status not in TRANSIENT_HTTP and status != 409:
			raise SetupError(describe(phase, status, data))
		# После ошибки создания повторно читаем список, а не создаём флоу вслепую.
		retry(describe(phase, status, data), attempt, OP_ATTEMPTS)

	trigger_input = definition["trigger"]["settings"]["input"]
	trigger_input["authFields"]["headerValue"] = VARIABLES.get(secret_name) or placeholder
	path = f"/flows/{flow_id}"
	checked(f"импорт флоу {key}", path, {"type": "IMPORT_FLOW", "request": definition}, token)
	checked(f"публикация флоу {key}", path, {"type": "LOCK_AND_PUBLISH", "request": {}}, token)
	log(f"флоу {key} опубликован")
	return flow_id


def main() -> None:
	definitions, versions = {}, set()
	for key, *_ in FLOWS:
		with open(os.path.join(FLOWS_DIR, f"{key}.json"), encoding="utf-8") as handle:
			definitions[key] = json.load(handle)
		settings = definitions[key]["trigger"]["settings"]
		if settings["pieceName"] != WEBHOOK_PIECE or settings["triggerName"] != WEBHOOK_TRIGGER:
			raise SetupError(f"неожиданный тип триггера во флоу {key}")
		versions.add(settings["pieceVersion"])
	token, project_id = login(wait_for_api())
	for version in sorted(versions):
		ensure_pieces(token, version)
	upsert_variables(token, project_id)
	result = {}
	for key, legacy_display, placeholder, secret_name in FLOWS:
		result[f"{key}_flow_id"] = ensure_flow(token, project_id, key, legacy_display, placeholder, secret_name, definition=definitions[key])
	print(json.dumps(result))


if __name__ == "__main__":
	try:
		main()
	except SetupError as exc:
		log(str(exc))
		sys.exit(1)
	except Exception:
		# Произвольное исключение JSON/HTTP тоже может содержать исходные данные.
		log("неожиданная ошибка формата конфигурации или ответа API")
		sys.exit(1)
