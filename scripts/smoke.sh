#!/usr/bin/env bash
# Короткая проверка здоровья стенда. Секретов не печатает.
# Возвращает ненулевой код, если что-то не так.
set -uo pipefail
set +x

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1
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
command -v curl >/dev/null 2>&1 || { printf 'СБОЙ: нет curl\n'; exit 1; }

rfa_resolve_endpoints .env || exit 2

check_caddy_ports() {
  local target address port want_address want_port
  local -A seen=()
  while read -r target address port; do
    [[ -n "$target" ]] || continue
    case "$target" in
      8081/tcp) want_address="$RFA_EDGE_BIND_ADDRESS" want_port="$RFA_EDGE_HTTP_PORT" ;;
      9443/tcp) want_address=127.0.0.1 want_port="$RFA_ERP_TUNNEL_PORT" ;;
      9444/tcp) want_address=127.0.0.1 want_port="$RFA_AP_TUNNEL_PORT" ;;
      *) bad 'Caddy: лишняя публикация порта'; continue ;;
    esac
    address="$(rfa_normalize_bind "$address")" || address=''
    if [[ "$address" != "$want_address" || "$port" != "$want_port" || -v 'seen[$target]' ]]; then
      bad "Caddy: неверная публикация $target (ожидался единственный bind $want_address, порт $want_port)"
    else
      ok "Caddy: $target опубликован на $want_address, порт $want_port"
    fi
    seen[$target]=1
  done <<< "$1"
  for target in 8081/tcp 9443/tcp 9444/tcp; do
    [[ -v 'seen[$target]' ]] || bad "Caddy: нет публикации $target"
  done
}

printf 'Сайт: %s\n' "$RFA_ERP_SITE"
services="$(docker compose config --services 2>/dev/null)" || { bad 'не удалось прочитать сервисы Compose'; exit 1; }
[[ -n "$services" ]] || { bad 'Compose не вернул список сервисов'; exit 1; }

printf 'Контейнеры и фактические публикации:\n'
while IFS= read -r service; do
  if ! containers="$(docker compose ps -aq "$service" 2>/dev/null)" || [[ -z "$containers" ]]; then
    bad "$service: нет контейнера"
    continue
  fi
  while IFS= read -r container; do
    if ! state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}} {{.State.ExitCode}}' "$container" 2>/dev/null)"; then
      bad "$service: не удалось прочитать состояние контейнера"
      continue
    fi
    case "$state" in
      'healthy '*|'running '*) ok "$service: ${state%% *}" ;;
      'exited 0')
        if [[ "$service" == configurator ]]; then ok "$service: завершился с кодом 0 (одноразовый)"
        else bad "$service: остановлен"; fi ;;
      *) bad "$service: $state" ;;
    esac
    if ! published="$(docker inspect --type container --format \
      '{{range $port, $binds := .NetworkSettings.Ports}}{{range $binds}}{{printf "%s %s %s\n" $port .HostIp .HostPort}}{{end}}{{end}}' "$container" 2>/dev/null)"; then
      bad "$service: не удалось проверить публикации Docker"
    elif [[ "$service" == caddy ]]; then
      check_caddy_ports "$published"
    elif [[ -n "$published" ]]; then
      bad "$service: не должен публиковать порты на хосте"
    fi
  done <<< "$containers"
done <<< "$services"

printf 'Проверки сервисов из сети Compose:\n'
ERP_ORIGIN="$RFA_ERP_ORIGIN" ERP_SITE="$RFA_ERP_SITE" AP_TUNNEL_ORIGIN="$RFA_AP_TUNNEL_ORIGIN" \
  ADMIN_PASSWORD="$(env_get ADMIN_PASSWORD)" \
  AP_ADMIN_EMAIL="$(env_get AP_ADMIN_EMAIL)" AP_ADMIN_PASSWORD="$(env_get AP_ADMIN_PASSWORD)" \
  docker compose exec -T -e ERP_ORIGIN -e ERP_SITE -e AP_TUNNEL_ORIGIN -e ADMIN_PASSWORD -e AP_ADMIN_EMAIL -e AP_ADMIN_PASSWORD \
  backend python - < scripts/stack_probe.py || bad 'не все внутренние HTTP-проверки прошли'

probe_status() {
  local label="$1" expected="$2" url="$3" code
  shift 3
  if code="$(curl -q --silent --globoff --noproxy '*' --connect-timeout 5 --max-time 20 \
    --output /dev/null --write-out '%{http_code}' "$@" -- "$url")" && [[ "$code" == "$expected" ]]; then
    ok "$label: HTTP $code"
  else
    [[ "$code" =~ ^[0-9]{3}$ ]] || code=000
    bad "$label: HTTP $code, ожидался $expected"
  fi
}

printf 'Граница Caddy:\n'
# Проверяем только loopback TLS с внутренним CA; публичный CA проверяет check-public.
erp_tls=(--proto '=https' --insecure --resolve "localhost:$RFA_ERP_TUNNEL_PORT:127.0.0.1")
ap_tls=(--proto '=https' --insecure --resolve "localhost:$RFA_AP_TUNNEL_PORT:127.0.0.1")
edge_http=(--proto '=http' --header "Host: $RFA_ERP_AUTHORITY")
probe_status 'ERPNext ping через TLS-туннель' 200 "$RFA_ERP_TUNNEL_ORIGIN/api/method/ping" "${erp_tls[@]}"
probe_status 'Activepieces health через TLS-туннель' 200 "$RFA_AP_TUNNEL_ORIGIN/api/v1/health" "${ap_tls[@]}"
probe_status 'Activepieces UI через TLS-туннель' 200 "$RFA_AP_TUNNEL_ORIGIN/" "${ap_tls[@]}"
probe_status 'ERPNext ping через HTTP edge' 200 "$RFA_EDGE_PROBE_ORIGIN/api/method/ping" "${edge_http[@]}"
for path in /api/v1/health /api/v1/flags; do
  probe_status "HTTP edge: Activepieces $path не опубликован" 404 "$RFA_EDGE_PROBE_ORIGIN$path" "${edge_http[@]}"
done

printf 'Флоу Activepieces и вебхук Telegram:\n'
bash scripts/telegram-webhook.sh check || bad 'проверка флоу, маршрута webhook или регистрации Telegram'

printf '\n'
if [ "$failures" -eq 0 ]; then
  printf 'ИТОГ: всё в порядке\n'
  exit 0
fi
printf 'ИТОГ: проблем — %s\n' "$failures"
exit 1
