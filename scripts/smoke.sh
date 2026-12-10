#!/usr/bin/env bash
# Короткая проверка здоровья стенда. Секретов не печатает.
# Возвращает ненулевой код, если что-то не так.
set -uo pipefail
set +x

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
source scripts/stack-config.sh

failures=0

ok() { printf '  OK   %s\n' "$*"; }
bad() { printf '  СБОЙ %s\n' "$*"; failures=$((failures + 1)); }

env_get() {
  [ -f .env ] || return 0
  awk -F= -v k="$1" '$1 == k { sub("^"k"=", ""); sub(/\r$/, ""); value=$0 } END { print value }' .env
}

[ -f .env ] || { printf 'СБОЙ: нет .env (запустите scripts/bootstrap.sh)\n'; exit 1; }
command -v docker >/dev/null 2>&1 || { printf 'СБОЙ: нет docker\n'; exit 1; }

rfa_resolve_endpoints .env || exit 2

printf 'Режим: %s, TLS: %s, сайт: %s\n' "$RFA_MODE" "$RFA_TLS" "$RFA_ERP_SITE"

printf 'Контейнеры:\n'
for service in $(docker compose config --services); do
  container="$(docker compose ps -aq "$service" 2>/dev/null || true)"
  if [ -z "$container" ]; then
    bad "$service: нет контейнера"
    continue
  fi
  state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container")"
  case "$state" in
    healthy|running) ok "$service: $state" ;;
    exited)
      code="$(docker inspect -f '{{.State.ExitCode}}' "$container")"
      if [ "$service" = "configurator" ] && [ "$code" = "0" ]; then
        ok "$service: завершился с кодом 0 (одноразовый)"
      else
        bad "$service: вышел с кодом $code"
      fi
      ;;
    *) bad "$service: $state" ;;
  esac
done

printf 'Проверки сервисов из сети Compose:\n'
ERP_ORIGIN="$ERP_ORIGIN" AP_ORIGIN="$AP_ORIGIN" ADMIN_PASSWORD="$(env_get ADMIN_PASSWORD)" \
  AP_ADMIN_EMAIL="$(env_get AP_ADMIN_EMAIL)" AP_ADMIN_PASSWORD="$(env_get AP_ADMIN_PASSWORD)" \
  docker compose exec -T -e ERP_ORIGIN -e AP_ORIGIN -e ADMIN_PASSWORD -e AP_ADMIN_EMAIL -e AP_ADMIN_PASSWORD \
  backend python - < scripts/stack_probe.py || bad 'не все внутренние HTTP-проверки прошли'

printf 'Граница Caddy:\n'
if [ "$RFA_TLS" = proxy ]; then
  printf '  SKIP внешний HTTPS через шлюз: проверьте с клиента командой bash scripts/check-public.sh\n'
else
  # Здесь только публичные ping/health, без авторизации. Доверие к сертификату
  # и доступ снаружи проверяются отдельно (internal и staging здесь допустимы).
  probe=(curl --disable --silent --noproxy '*' --max-time 20 --output /dev/null)
  erp_ping="$("${probe[@]}" --insecure --write-out '%{http_code}' \
    --resolve "$RFA_ERP_HOST:$RFA_ERP_PORT:127.0.0.1" "$ERP_ORIGIN/api/method/ping" || true)"
  ap_health="$("${probe[@]}" --insecure --write-out '%{http_code}' \
    --resolve "$RFA_AP_HOST:$RFA_AP_PORT:127.0.0.1" "$AP_ORIGIN/api/v1/health" || true)"
  [ "$erp_ping" = 200 ] && ok 'ERPNext ping через Caddy: 200' || bad "ERPNext ping через Caddy: ${erp_ping:-нет ответа}"
  [ "$ap_health" = 200 ] && ok 'Activepieces health через Caddy: 200' || bad "Activepieces health через Caddy: ${ap_health:-нет ответа}"
  redirect="$("${probe[@]}" --write-out '%{http_code} %{redirect_url}' \
    --resolve "$RFA_ERP_HOST:$EDGE_HTTP_PORT:127.0.0.1" "http://$RFA_ERP_HOST:$EDGE_HTTP_PORT/" || true)"
  http_code="${redirect%% *}"
  location="${redirect#* }"
  if [[ "$http_code" =~ ^30[18]$ ]] && { [ "$location" = "$ERP_ORIGIN/" ] ||
    { [ "$RFA_ERP_PORT" = 443 ] && [ "$location" = "https://$RFA_ERP_HOST/" ]; }; }; then
    ok "редирект HTTP→HTTPS: $http_code"
  else
    bad "редирект HTTP→HTTPS (код ${http_code:-нет ответа} или неправильное назначение)"
  fi
fi

printf 'Флоу Activepieces:\n'
bash scripts/telegram-webhook.sh check || bad "проверка флоу Activepieces и webhook Telegram"

printf 'Опубликованные порты:\n'
before_ports=$failures
caddy_ports=no
for service in $(docker compose config --services); do
  container="$(docker compose ps -q "$service" 2>/dev/null || true)"
  [ -n "$container" ] || continue
  published="$(docker port "$container" 2>/dev/null || true)"
  [ -n "$published" ] || continue
  if [ "$service" != caddy ]; then
    bad "$service публикует порты наружу"
  else
    caddy_ports=yes
    if [ "$RFA_MODE" = local ] && printf '%s\n' "$published" | grep -qv ' 127\.0\.0\.1:'; then
      bad 'Caddy публикует порт не на 127.0.0.1'
    fi
  fi
done
[ "$caddy_ports" = yes ] || bad 'нет опубликованных портов Caddy'
[ "$failures" -ne "$before_ports" ] || ok 'публикует только Caddy'

printf '\n'
if [ "$failures" -eq 0 ]; then
  printf 'ИТОГ: всё в порядке\n'
  exit 0
fi
printf 'ИТОГ: проблем — %s\n' "$failures"
exit 1
