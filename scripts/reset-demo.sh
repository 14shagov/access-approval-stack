#!/usr/bin/env bash
# Сброс заявок и их служебных записей. По умолчанию только счётчики.
set -euo pipefail

usage() {
  printf '%s\n' 'Использование: bash scripts/reset-demo.sh [--confirm]' \
    'Без флага: вывести счётчики. С --confirm: свежая копия и сброс в окне обслуживания.'
}
die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }

case "$#:${1:-}" in
  0:) confirm=false ;;
  1:--confirm) confirm=true ;;
  1:-h|1:--help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export MSYS_NO_PATHCONV=1
command -v docker >/dev/null 2>&1 || die 'не найдено: docker'
[[ -f .env ]] || die 'нет .env (запустите scripts/bootstrap.sh)'

compose=(docker compose --env-file .env -f docker-compose.yml)
project="$("${compose[@]}" config --format json 2>/dev/null |
  awk '/^  "name": "[a-z0-9][a-z0-9_-]*",?\r?$/ { split($0, fields, "\""); print fields[4] }')" \
  || die 'не удалось прочитать конфигурацию Compose'
[[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die 'не удалось определить имя проекта Compose'
compose+=(--project-name "$project")
site="$("${compose[@]}" config --environment 2>/dev/null |
  awk '/^ERPNEXT_SITE_NAME=/ { sub(/^[^=]*=/, ""); sub(/\r$/, ""); print }')" \
  || die 'не удалось определить сайт ERPNext'
site="${site:-erp.local}"
[[ "$site" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die 'недопустимое имя сайта ERPNext'
printf 'Цель: проект Compose %s, сайт ERPNext %s\n' "$project" "$site"

query=(exec -T backend bench --site "$site" execute rfa_access.reset_demo.reset_demo)
if ! "$confirm"; then
  counts="$("${compose[@]}" "${query[@]}" 2>/dev/null)" || die 'не удалось посчитать записи'
  printf 'Сброс не выполнялся (dry-run). Записей к удалению:\n%s\n' "$counts"
  exit 0
fi

require_maintenance_window() {
  local running
  running="$("${compose[@]}" ps --status running --status restarting --status paused --services \
    caddy frontend websocket scheduler queue-short queue-long app worker 2>/dev/null)" \
    || die 'не удалось проверить окно обслуживания'
  [[ -z "$running" ]] || die 'остановите вход и обработчики: caddy frontend websocket scheduler queue-short queue-long app worker'
}

require_maintenance_window
COMPOSE_PROJECT_NAME="$project" ERPNEXT_SITE_NAME="$site" bash "$ROOT/scripts/backup.sh" \
  || die 'новая резервная копия не создана; сброс отменён'
require_maintenance_window
counts="$("${compose[@]}" "${query[@]}" --args '[True]' 2>/dev/null)" \
  || die 'сброс не подтвердился; перед повтором проверьте счётчики'
printf 'Сброс завершён. Удалено записей:\n%s\n' "$counts"
