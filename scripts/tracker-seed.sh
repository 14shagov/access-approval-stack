#!/usr/bin/env bash
# Импортирует явно указанный JSON с проектом и задачами в ERPNext.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

usage() { printf 'Использование: bash scripts/tracker-seed.sh <путь-к-JSON> (путь относительно корня проекта или абсолютный)\n'; }
die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }
if [[ $# == 1 && "$1" == --help ]]; then usage; exit 0; fi
[[ $# == 1 ]] || { usage >&2; exit 2; }

SEED="$1"
[[ -f "$SEED" && -r "$SEED" ]] || die 'нужен читаемый файл JSON'
[[ -f .env ]] || die 'нет .env; сначала запустите scripts/bootstrap.sh'
command -v docker >/dev/null 2>&1 || die 'не найден Docker'
source scripts/stack-config.sh
SITE="$(rfa_config_value ERPNEXT_SITE_NAME .env)"
SITE="${SITE:-erp.local}"
[[ "$SITE" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die 'недопустимое имя сайта ERPNext'

export MSYS_NO_PATHCONV=1
compose=(docker compose --env-file .env -f docker-compose.yml)
remote="$("${compose[@]}" exec -T backend mktemp /tmp/rfa-seed.XXXXXXXX | tr -d '\r')" \
  || die 'не удалось создать временный файл внутри backend'
[[ "$remote" =~ ^/tmp/rfa-seed\.[A-Za-z0-9]{8}$ ]] || die 'неожиданный путь временного файла'
cleanup() { "${compose[@]}" exec -T backend rm -f -- "$remote" >/dev/null 2>&1 || true; }
trap cleanup EXIT
"${compose[@]}" exec -T backend sh -eu -c 'cat > "$1"' sh "$remote" < "$SEED" \
  || die 'не удалось передать JSON'

RESULT="$("${compose[@]}" exec -T backend bench --site "$SITE" execute \
  "frappe.get_attr('rfa_access.setup.tracker.seed')(path='$remote')" 2>&1 | tail -1)" \
  || die 'импорт не завершился; проверьте JSON и доступность сайта ERPNext'

case "$RESULT" in
  *'"ok": true'*) printf 'Проект и задачи импортированы.\n' ;;
  *) die 'ERPNext не подтвердил импорт' ;;
esac
