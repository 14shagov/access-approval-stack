#!/usr/bin/env bash
# Резервная копия: дампы ERPNext (с файлами) и PostgreSQL Activepieces.
# Файл .env с секретами в копию НЕ входит.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export MSYS_NO_PATHCONV=1
umask 077

say() { printf '%s\n' "$*"; }
die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || die "не найдено: docker"
[[ -f .env ]] || die "нет .env (запустите scripts/bootstrap.sh)"

compose=(docker compose --env-file .env -f docker-compose.yml)
site="$("${compose[@]}" config --environment 2>/dev/null |
  awk '/^ERPNEXT_SITE_NAME=/ { sub(/^[^=]*=/, ""); sub(/\r$/, ""); print }')" \
  || die 'не удалось определить сайт ERPNext'
site="${site:-erp.local}"
[[ "$site" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die 'недопустимое имя сайта ERPNext'

mkdir -p backups
out="$(mktemp -d "backups/$(date +%Y%m%d-%H%M%S)-XXXXXXXX")"
say "Каталог копии: $out"

erp_files=(erpnext-database.sql.gz erpnext-files.tar erpnext-private-files.tar erpnext-site-config.json)
remote="$("${compose[@]}" exec -T backend mktemp -d /tmp/rfa-backup.XXXXXXXX 2>/dev/null | tr -d '\r')" \
  || die 'не удалось создать временный каталог ERPNext'
[[ "$remote" =~ ^/tmp/rfa-backup\.[A-Za-z0-9]{8}$ ]] || die 'неожиданный путь временного каталога ERPNext'
cleanup() {
  "${compose[@]}" exec -T backend sh -eu -c '
    dir=$1; shift
    for name do rm -f -- "$dir/$name"; done
    rmdir -- "$dir"
  ' sh "$remote" "${erp_files[@]}" >/dev/null 2>&1 ||
    printf 'ПРЕДУПРЕЖДЕНИЕ: не удалось убрать временную копию внутри backend.\n' >&2
}
trap cleanup EXIT

say "ERPNext: база и файлы сайта $site"
# Генератор Frappe v16 без удаления старых копий, которое выполняет bench backup.
if "${compose[@]}" exec -T backend env/bin/python - "$site" "$remote" "${erp_files[@]}" >/dev/null 2>&1 <<'PY'
import os
import sys
from pathlib import Path

import frappe
from frappe.utils.backups import BackupGenerator

site, directory, db, public, private, config = sys.argv[1:]
path = Path(directory)
# Воспроизводим cwd bench: Frappe открывает общие логи через ../logs.
os.chdir("sites")
frappe.init(site=site)
try:
    frappe.connect()
    # Не создавать backup_encryption_key в конфигурации источника.
    if frappe.get_system_settings("encrypt_backup"):
        sys.exit(3)
    conf = frappe.conf
    backup = BackupGenerator(
        conf.db_name, conf.db_user, conf.db_password,
        db_socket=conf.db_socket, db_host=conf.db_host, db_port=conf.db_port, db_type=conf.db_type,
        backup_path_db=str(path / db), backup_path_files=str(path / public),
        backup_path_private_files=str(path / private), backup_path_conf=str(path / config),
        ignore_conf=True,
    )
    backup.get_backup(force=True, ignore_files=False)
finally:
    frappe.destroy()
PY
then
  :
else
  [[ "$?" != 3 ]] || die 'включено шифрование копий ERPNext; нужен отдельно проверенный процесс'
  die 'не удалось создать дамп и архивы ERPNext'
fi

for file in "${erp_files[@]}"; do
  "${compose[@]}" cp "backend:$remote/$file" "$out/$file" >/dev/null 2>&1 || die "не удалось скопировать $file"
  [[ -s "$out/$file" ]] || die "пустой файл $file"
  chmod 600 "$out/$file"
done
gzip -t "$out/${erp_files[0]}" 2>/dev/null || die 'нечитаемый или зашифрованный дамп ERPNext'
for file in "${erp_files[1]}" "${erp_files[2]}"; do
  tar -tf "$out/$file" >/dev/null 2>&1 || die "нечитаемый или зашифрованный архив $file"
done

say 'Activepieces: pg_dump'
"${compose[@]}" exec -T postgres sh -eu -c '
  exec pg_dump --no-password --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"
' > "$out/activepieces.sql" 2>/dev/null || die 'pg_dump завершился с ошибкой'
grep -Fxq -- '-- PostgreSQL database dump complete' "$out/activepieces.sql" \
  || die 'неполный дамп Activepieces'

# Маркер завершения появляется только после проверок всего комплекта.
(cd "$out" && sha256sum -- "${erp_files[@]}" activepieces.sql > SHA256SUMS.tmp && mv SHA256SUMS.tmp SHA256SUMS)
say 'Готово. Проверьте комплект командой sha256sum -c SHA256SUMS из каталога копии.'
say 'Копия содержит конфиденциальные данные. Храните .env отдельно: для Activepieces нужен исходный AP_ENCRYPTION_KEY.'
