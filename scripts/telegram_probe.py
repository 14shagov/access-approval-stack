#!/usr/bin/env python3
"""Проверка опубликованных флоу из Docker-сети стенда без вывода значений."""

import hmac
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

AP_URL = f'{os.environ.get("AP_INTERNAL_URL", "http://app").rstrip("/")}/api/v1'
HEADER = "X-Telegram-Bot-Api-Secret-Token"


def flow_name(key):
    # Backend получает те же определения, из которых bootstrap публикует флоу.
    root = os.environ.get("RFA_FLOWS_DIR", "/opt/rfa/flows")
    try:
        with open(os.path.join(root, f"{key}.json"), encoding="utf-8") as source:
            return json.load(source)["displayName"]
    except (OSError, KeyError, ValueError):
        raise SystemExit(f"Не удалось прочитать описание флоу {key} из образа backend") from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def request(path, label, *, payload=None, headers=None, read_json=True):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        f"{AP_URL}{path}", data=data, headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with OPENER.open(req, timeout=15) as response:
            if response.status != 200:
                raise SystemExit(f"{label}: HTTP {response.status}, ожидался 200")
            return json.load(response) if read_json else None
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"{label}: HTTP {exc.code}, ожидался 200") from None
    except (OSError, http.client.HTTPException):
        raise SystemExit(f"{label}: нет ответа") from None
    except ValueError:
        raise SystemExit(f"{label}: некорректный ответ") from None


def published_flows(project, token, names):
    # В AP 0.93.0 LOCKED выбирает ровно flow.publishedVersionId; без него API
    # отдаёт последнюю (в том числе черновую) версию.
    query = {"projectId": project, "limit": 100, "versionState": "LOCKED"}
    matches = {name: [] for name in names}
    cursors = set()
    while True:
        page = request(
            f"/flows?{urllib.parse.urlencode(query)}", "Список опубликованных флоу Activepieces",
            headers={"Authorization": f"Bearer {token}"},
        )
        for flow in page["data"]:
            name = flow["version"]["displayName"]
            if name in matches:
                matches[name].append(flow)
        cursor = page.get("next")
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in cursors:
            raise SystemExit("Activepieces: некорректная пагинация списка флоу")
        cursors.add(cursor)
        query["cursor"] = cursor

    result = {}
    for name, candidates in matches.items():
        if len(candidates) != 1:
            raise SystemExit(f"Activepieces: требуется один опубликованный флоу «{name}» в проекте")
        flow = candidates[0]
        version = flow["version"]
        if (
            flow["projectId"] != project or flow["status"] != "ENABLED"
            or not flow["publishedVersionId"] or flow["publishedVersionId"] != version["id"]
            or version["state"] != "LOCKED" or not re.fullmatch(r"[A-Za-z0-9]{21}", flow["id"])
        ):
            raise SystemExit(f"Activepieces: флоу «{name}» не включён или его опубликованная версия не подтверждена")
        result[name] = flow
    return result


def main(action, expected_id):
    password = os.environ.get("AP_ADMIN_PASSWORD", "")
    if not password:
        raise SystemExit("Не задан AP_ADMIN_PASSWORD")
    session = request(
        "/authentication/sign-in", "Вход в Activepieces",
        payload={"email": os.environ.get("AP_ADMIN_EMAIL") or "admin@example.local", "password": password},
    )
    project, token = session["projectId"], session["token"]
    if not isinstance(project, str) or not project or not isinstance(token, str) or not token:
        raise SystemExit("Activepieces: вход не вернул проект и токен")
    dispatch_name = flow_name("dispatch")
    names = (flow_name("notify"), dispatch_name) if action == "check" else (dispatch_name,)
    flow = published_flows(project, token, names)[dispatch_name]
    flow_id = flow["id"]
    if expected_id and flow_id != expected_id:
        raise SystemExit("Activepieces: указанный ID не соответствует опубликованному флоу B")

    secret = os.environ["TELEGRAM_WEBHOOK_SECRET"]
    settings = flow["version"]["trigger"]["settings"]
    config = settings.get("input") or {}
    fields = config.get("authFields") or {}
    value, name = fields.get("headerValue"), fields.get("headerName")
    if (
        settings.get("pieceName") != "@activepieces/piece-webhook"
        or settings.get("triggerName") != "catch_webhook" or config.get("authType") != "header"
        or not isinstance(name, str) or name.lower() != HEADER.lower()
        or not isinstance(value, str) or not hmac.compare_digest(value.encode(), secret.encode())
    ):
        raise SystemExit("Activepieces: заголовок опубликованного флоу B не совпадает с настройками; запустите bootstrap")

    if action == "set":
        # В check этот безопасный запрос идёт через HTTP edge, а не напрямую.
        # Update без message/callback_query не меняет заявку и не отправляет
        # сообщения. HTTP 200 означает постановку в очередь, а не авторизацию.
        request(
            f"/webhooks/{flow_id}", "Прямой probe флоу B в Activepieces",
            payload={"update_id": 0}, headers={HEADER: secret}, read_json=False,
        )
    print(flow_id)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (AttributeError, KeyError, TypeError, ValueError):
        raise SystemExit("Activepieces: неожиданный формат конфигурации или ответа") from None
