#!/usr/bin/env bash
# Создаёт новое приглашение Telegram и печатает код в stdout.
# Использование: scripts/invite.sh <email> [дни] [лимит]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }

[ -f .env ] || die "нет .env (запустите scripts/bootstrap.sh)"
command -v docker >/dev/null 2>&1 || die "не найдено: docker"

USER_EMAIL="${1:-}"
if [ -z "$USER_EMAIL" ]; then
  die "использование: scripts/invite.sh <email> [дни] [лимит]"
fi
DAYS="${2:-14}"
USES="${3:-10}"

SITE="$(awk -F= '$1=="ERPNEXT_SITE_NAME"{sub("^ERPNEXT_SITE_NAME=","");print;exit}' .env)"
[ -n "$SITE" ] || die "в .env не задан ERPNEXT_SITE_NAME"

CODE="$(docker compose exec -T backend bench --site "$SITE" execute \
  "frappe.get_attr('rfa_access.api.create_invite')(user='${USER_EMAIL}', days=${DAYS}, max_uses=${USES})" \
  2>/dev/null | tr -d '\r' | grep -E '^[A-Z2-9]{8,10}$' | tail -1)"

[ -n "$CODE" ] || die "не удалось создать приглашение (есть ли у пользователя роль Access Approver?)"

printf '%s\n' "$CODE"
