#!/usr/bin/env bash
# Выполняет команды только на проверенной тестовой копии.
set -euo pipefail
set +x

case "$#:${1:-}:${2:-}" in
  1:red:|1:clean:) action=bootstrap ;;
  2:clean:--check) action=check ;;
  2:red:--stop|2:clean:--stop) action=stop ;;
  *) printf 'Использование: bash tests/browser/bootstrap-stand.sh red|clean [--stop] | clean --check\n' >&2; exit 2 ;;
esac
export RFA_BROWSER_STAND="$1"
cd -P "$(dirname "${BASH_SOURCE[0]}")/../.."
dest=".cache/browser-$RFA_BROWSER_STAND/site"
[[ -f "$dest/.browser-stand" && -f "$dest/.env" ]] || { printf 'Сначала prepare-stand.sh\n' >&2; exit 1; }
node --input-type=module -e 'import { credentials } from "./tests/browser/stand.js"; credentials();'
cd -P "$dest"

unset COMPOSE_FILE COMPOSE_PATH_SEPARATOR COMPOSE_ENV_FILES COMPOSE_DISABLE_ENV_FILE COMPOSE_PROFILES
# Берём значения только из тестового .env, а не из окружения терминала.
while IFS='=' read -r name _; do
  if [[ "$name" =~ ^[A-Z_][A-Z0-9_]*$ ]]; then unset "$name"; fi
done <.env
export MSYS_NO_PATHCONV=1

verify_compose() {
  docker compose config --format json | node ../../../tests/browser/verify-compose.js
}
verify_compose

if [[ "$action" == stop ]]; then
  docker compose stop
  exit
fi

[[ ! -L ../tmp ]] || { printf 'Временный каталог должен находиться внутри стенда\n' >&2; exit 1; }
mkdir -p ../tmp
tmpdir="$(cd -P ../tmp && pwd -P)"
[[ "$tmpdir" == "${PWD%/site}/tmp" ]] || { printf 'Временный каталог должен находиться внутри стенда\n' >&2; exit 1; }
export TMPDIR="$tmpdir"

if [[ "$action" == check ]]; then
  docker compose exec -T backend ./env/bin/python -B - < ../../../tests/browser/clean-counts.py
  # Нативному curl нужна конвертация путей в Git Bash.
  unset MSYS_NO_PATHCONV
  bash scripts/smoke.sh
else
  bash scripts/bootstrap.sh
  if [[ "$RFA_BROWSER_STAND" == clean ]]; then
    verify_compose
    bash scripts/tracker-seed.sh ../../../tests/browser/tracker-seed.sample.json
  fi
fi
