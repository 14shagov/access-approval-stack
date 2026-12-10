#!/usr/bin/env bash
# Регистрация и проверка вебхука Telegram на опубликованном флоу B.
# Использование: bash scripts/telegram-webhook.sh [set|check] [flow_id] [base_url]
set -euo pipefail
set +x

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }
get() {
  if [ -f .env ]; then
    awk -F= -v k="$1" '$1 == k { sub("^" k "=", ""); sub(/\r$/, ""); print; exit }' .env
  fi
}

action=set
case "${1:-}" in
  set|check) action="$1"; shift ;;
esac
[ "$#" -le 2 ] || die "использование: telegram-webhook.sh [set|check] [flow_id] [base_url]"
expected_id="${1:-}"
command -v docker >/dev/null 2>&1 || die "не найдено: docker"

bot_token="${TELEGRAM_BOT_TOKEN:-$(get TELEGRAM_BOT_TOKEN)}"
probe=no
if [ -n "$bot_token" ]; then
  command -v curl >/dev/null 2>&1 || die "не найдено: curl"
  [[ "$bot_token" =~ ^[A-Za-z0-9:_-]+$ ]] || die "некорректный TELEGRAM_BOT_TOKEN"
  export TELEGRAM_WEBHOOK_SECRET="${TELEGRAM_WEBHOOK_SECRET:-$(get TELEGRAM_WEBHOOK_SECRET)}"
  # В Git Bash ERE-интервал {1,256} не поддерживается; длину проверяем отдельно.
  [[ "$TELEGRAM_WEBHOOK_SECRET" =~ ^[A-Za-z0-9_-]+$ && ${#TELEGRAM_WEBHOOK_SECRET} -le 256 ]] \
    || die "отсутствует или некорректен TELEGRAM_WEBHOOK_SECRET"
  probe=yes
elif [ "$action" = set ]; then
  die "не задан TELEGRAM_BOT_TOKEN"
fi

# Используем Python из backend, но код проверки берём из рабочей копии:
# чтение через stdin не требует пересборки backend для отдельного check.
export AP_ADMIN_EMAIL="${AP_ADMIN_EMAIL:-$(get AP_ADMIN_EMAIL)}"
export AP_ADMIN_PASSWORD="${AP_ADMIN_PASSWORD:-$(get AP_ADMIN_PASSWORD)}"
flow_id="$(docker compose exec -T -e AP_INTERNAL_URL=http://app \
  -e AP_ADMIN_EMAIL -e AP_ADMIN_PASSWORD -e TELEGRAM_WEBHOOK_SECRET \
  backend python - "$action" "$expected_id" "$probe" < scripts/telegram_probe.py)" \
  || die "не удалось проверить опубликованный флоу Activepieces"
flow_id="${flow_id%$'\r'}"
[[ "$flow_id" =~ ^[A-Za-z0-9]{21}$ ]] || die "не получен ID опубликованного флоу B"
if [ "$action" = check ]; then
  printf '  OK   флоу A и B включены и опубликованы\n'
fi
if [ "$probe" = no ]; then
  printf '  SKIP Telegram: не задан TELEGRAM_BOT_TOKEN\n'
  exit 0
fi

api_base="${TELEGRAM_CONTROL_API_BASE:-$(get TELEGRAM_CONTROL_API_BASE)}"
api_base="${api_base:-${TELEGRAM_API_BASE:-$(get TELEGRAM_API_BASE)}}"
api_base="${api_base:-https://api.telegram.org}"
webhook_base="${2:-${TELEGRAM_WEBHOOK_BASE_URL:-$(get TELEGRAM_WEBHOOK_BASE_URL)}}"
if [ -z "$webhook_base" ]; then
  source scripts/stack-config.sh
  rfa_resolve_endpoints .env || exit 2
  webhook_base="$AP_ORIGIN"
  # Bot API сравнивает строку URL; на стандартном 443 порт не нужен.
  [ "$RFA_AP_PORT" != 443 ] || webhook_base="${AP_ORIGIN%:443}"
fi
valid_base() { [[ "$1" =~ ^https?://[A-Za-z0-9][A-Za-z0-9.:/_-]*$ ]]; }
valid_base "$api_base" || die "некорректен базовый адрес Bot API"
valid_base "$webhook_base" || die "некорректен базовый адрес вебхука"
webhook_url="${webhook_base%/}/api/v1/webhooks/$flow_id"

bot_api() {
  local method="$1" response status
  # Конфигурация curl через stdin: токен и тело не попадают в аргументы процесса.
  response="$(
    {
      printf 'url = "%s/bot%s/%s"\n' "${api_base%/}" "$bot_token" "$method"
      if [ "$method" = setWebhook ]; then
        printf 'header = "Content-Type: application/json"\n'
        printf 'data-binary = "{\\"url\\":\\"%s\\",\\"secret_token\\":\\"%s\\",\\"allowed_updates\\":[\\"message\\",\\"callback_query\\"]}"\n' \
          "$webhook_url" "$TELEGRAM_WEBHOOK_SECRET"
      fi
    } | curl --disable --silent --max-time 15 --write-out $'\n%{http_code}' --config -
  )" || die "Telegram $method: нет ответа (проверьте адрес Bot API и TLS)"
  status="${response##*$'\n'}"
  [ "$status" = 200 ] || die "Telegram $method: HTTP $status, ожидался 200"
  # Не печатаем тело ответа и подробности исключений, в них могут быть чувствительные данные.
  printf '%s' "${response%$'\n'*}" | docker compose exec -T backend python -c '
import json, sys
body = json.load(sys.stdin)
result = body.get("result")
matches = (result is True if sys.argv[1] == "setWebhook" else
           isinstance(result, dict) and result.get("url") == sys.argv[2]
           and set(result.get("allowed_updates", [])) == {"message", "callback_query"})
sys.exit(0 if body.get("ok") is True and matches else 1)
' "$method" "$webhook_url" 2>/dev/null \
    || die "Telegram $method: ответ не подтверждает регистрацию URL и типов обновлений флоу B"
}

if [ "$action" = set ]; then
  bot_api setWebhook
fi
bot_api getWebhookInfo
printf '  OK   Telegram: URL и типы обновлений совпадают, заголовок опубликованного флоу B совпадает, прямой probe HTTP 200 (приём в очередь)\n'
