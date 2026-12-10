"""Проверки из backend без обращения к публичному DNS или шлюзу.

Не выводит тела HTTP-ответов, URL из ответов, cookies или учётные данные.
"""

import json
import os
import sys
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ERP = "http://frontend:8080"
AP = "http://app/api/v1"


class NoRedirect(HTTPRedirectHandler):
	def redirect_request(self, *args):
		return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


def get_response(url, *, payload=None, headers=None):
	request = Request(url, data=payload, headers=headers or {})
	with OPENER.open(request, timeout=30) as response:
		return response.status, response.headers, response.read(2_097_152)


def get_json(url, **kwargs):
	status, _, body = get_response(url, **kwargs)
	if status != 200:
		raise ValueError("HTTP")
	return json.loads(body)


def origin(url, path=""):
	parsed = urlsplit(url)
	if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
		or parsed.path not in (path, path + "/") or parsed.query or parsed.fragment):
		raise ValueError("origin")
	return parsed.hostname, parsed.port or 443


def erp_session():
	password = os.environ["ADMIN_PASSWORD"]
	if not password:
		raise ValueError("password")
	headers = {"Host": urlsplit(os.environ["ERP_ORIGIN"]).netloc, "X-Forwarded-Proto": "https"}
	status, response_headers, _ = get_response(f"{ERP}/api/method/login",
		payload=urlencode({"usr": "Administrator", "pwd": password}).encode(),
		headers={**headers, "Content-Type": "application/x-www-form-urlencoded"})
	cookies = SimpleCookie()
	for value in response_headers.get_all("Set-Cookie", []):
		cookies.load(value)
	if status != 200 or not cookies.get("sid") or cookies["sid"].value in ("", "Guest"):
		raise ValueError("session")
	return {**headers, "Cookie": f"sid={cookies['sid'].coded_value}"}


def report(headers):
	query = urlencode({"report_name": "Access Request Summary"})
	data = get_json(f"{ERP}/api/method/frappe.desk.query_report.run?{query}", headers=headers)
	return "Средний срок решения" in json.dumps(data.get("message"), ensure_ascii=False)


def workspace(headers):
	query = urlencode({"doctype": "Workspace", "filters": '[["module","=","Access Request"]]',
		"fields": '["name","label"]'})
	data = get_json(f"{ERP}/api/method/frappe.client.get_list?{query}", headers=headers)
	return any(row.get("name") == "Заявки на доступ" for row in data["message"])


def worker():
	credentials = {"email": os.environ.get("AP_ADMIN_EMAIL") or "admin@example.local",
		"password": os.environ["AP_ADMIN_PASSWORD"]}
	data = get_json(f"{AP}/authentication/sign-in", payload=json.dumps(credentials).encode(),
		headers={"Content-Type": "application/json"})
	data = get_json(f"{AP}/worker-machines", headers={"Authorization": f"Bearer {data['token']}"})
	return "workerId" in json.dumps(data)


def ap_flags():
	data = get_json(f"{AP}/flags")
	expected = origin(os.environ["AP_TUNNEL_ORIGIN"])
	return (origin(data["PUBLIC_URL"]) == expected
		and origin(data["WEBHOOK_URL_PREFIX"], "/api/v1/webhooks") == expected)


def erp_host_name():
	site_path = Path("/home/frappe/frappe-bench/sites") / os.environ["ERP_SITE"] / "site_config.json"
	return json.loads(site_path.read_text(encoding="utf-8")).get("host_name") == os.environ["ERP_ORIGIN"]


def main():
	failures = 0

	def check(label, fn):
		nonlocal failures
		try:
			if fn():
				print(f"  OK   {label}")
				return
		except Exception:
			# Исключение HTTP/парсера может содержать данные из запроса или ответа.
			pass
		failures += 1
		print(f"  СБОЙ {label}")

	check("ERPNext ping (внутри сети)", lambda: get_response(f"{ERP}/api/method/ping")[0] == 200)
	check("ERPNext host_name совпадает с публичным ERP_ORIGIN", erp_host_name)
	check("Activepieces health (внутри сети)", lambda: get_response(f"{AP}/health")[0] == 200)
	check("Activepieces PUBLIC_URL и WEBHOOK_URL_PREFIX совпадают с адресом TLS-туннеля", ap_flags)
	check("воркер Activepieces виден", worker)
	try:
		headers = erp_session()
	except Exception:
		check("вход Administrator для проверки Desk", lambda: False)
	else:
		check("отчёт по заявкам строится", lambda: report(headers))
		check("рабочий стол «Заявки на доступ» есть", lambda: workspace(headers))
	return bool(failures)


if __name__ == "__main__":
	sys.exit(main())
