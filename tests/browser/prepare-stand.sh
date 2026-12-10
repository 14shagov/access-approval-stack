#!/usr/bin/env bash
# Создаёт отдельную копию для браузерной приёмки. Основной .env не читается.
set -euo pipefail

cd -P "$(dirname "${BASH_SOURCE[0]}")/../.."
case "$#:${1:-}" in
  1:clean) variant=clean; project=rfa-clean; port=29 ;;
  2:red)
    variant=red; project=rfa-browser-red; port=19
    revision="$(git rev-parse --verify --quiet --end-of-options "${2}^{commit}")" || {
      printf 'Для red нужна доступная Git-ревизия исходников\n' >&2; exit 2;
    }
    ;;
  *) printf 'Использование: bash tests/browser/prepare-stand.sh clean | red <ревизия>\n' >&2; exit 2 ;;
esac

# Локальные пути в Docker Desktop Windows не переписываются MSYS.
export MSYS_NO_PATHCONV=1
dest=".cache/browser-$variant/site"
for dir in .cache "${dest%/*}"; do
  if [[ -L "$dir" || ( -e "$dir" && "$(cd -P "$dir" && pwd -P)" != "$PWD/$dir" ) ]]; then
    printf 'Каталог стенда должен находиться по пути %s внутри репозитория\n' "$dir" >&2
    exit 1
  fi
done
if [[ -e "$dest" || -L "$dest" ]]; then
  printf 'Каталог уже существует: %s (существующая копия не перезаписывается)\n' "$dest" >&2
  exit 1
fi
containers="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
networks="$(docker network ls -q --filter "label=com.docker.compose.project=$project")"
volumes="$(docker volume ls -q --filter "label=com.docker.compose.project=$project")"
if [[ -n "$containers$networks$volumes" ]]; then
  printf 'Ресурсы Compose проекта %s уже существуют; повторное использование запрещено\n' "$project" >&2
  exit 1
fi

paths=(.env.example .dockerignore docker-compose.yml profiles/ erpnext/ activepieces/ caddy/ apps/rfa_access/ flows/ scripts/)
mkdir -p "${dest%/*}"
mkdir "$dest"
if [[ "$variant" == clean ]]; then
  # Только исходники стека, включая новые неигнорируемые файлы текущего исправления.
  git ls-files -z --cached --others --exclude-standard -- "${paths[@]}" |
    while IFS= read -r -d '' path; do
      case "$path" in .env.example) ;; *.env|*.env.*) continue ;; esac
      [[ -f "$path" && ! -L "$path" ]] || continue
      mkdir -p "$dest/$(dirname "$path")"
      cp "$path" "$dest/$path"
    done
else
  git archive "$revision" -- "${paths[@]}" | tar -xf - -C "$dest"
fi

cd "$dest"
# Compose интерполирует последнее значение, а bootstrap читает первое: без дубликатов.
awk -F= '$1 !~ /^(COMPOSE_PROJECT_NAME|STACK_MODE|TLS_MODE|LOCAL_HTTP_PORT|LOCAL_HTTPS_PORT|LOCAL_AP_HTTPS_PORT|AP_FRONTEND_URL|CUSTOM_IMAGE|CUSTOM_TAG|ERPNEXT_SITE_NAME|TELEGRAM_BOT_TOKEN|TELEGRAM_API_BASE|TELEGRAM_CONTROL_API_BASE|TELEGRAM_WEBHOOK_BASE_URL)$/' \
  .env.example >.env
{
  printf 'COMPOSE_PROJECT_NAME=%s\nSTACK_MODE=local\nTLS_MODE=internal\n' "$project"
  printf 'LOCAL_HTTP_PORT=%s080\nLOCAL_HTTPS_PORT=%s443\nLOCAL_AP_HTTPS_PORT=%s444\n' "$port" "$port" "$port"
  printf 'AP_FRONTEND_URL=https://localhost:%s444\n' "$port"
  printf 'CUSTOM_IMAGE=rfa/erpnext-browser\nCUSTOM_TAG=v16.60.0-%s\nERPNEXT_SITE_NAME=erp-browser-%s.local\n' "$variant" "$variant"
  printf 'TELEGRAM_BOT_TOKEN=\nTELEGRAM_API_BASE=http://telegram.invalid\nTELEGRAM_CONTROL_API_BASE=\nTELEGRAM_WEBHOOK_BASE_URL=\n'
} >>.env
chmod 600 .env 2>/dev/null || true
printf '%s\n' "$project" >.browser-stand

printf 'Копия: %s; Compose: %s; ERPNext: https://localhost:%s443\n' "$PWD" "$project" "$port"
