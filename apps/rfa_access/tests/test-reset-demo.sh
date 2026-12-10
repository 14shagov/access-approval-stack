#!/usr/bin/env bash
# Проверка CLI с подставным Docker; контейнеры и данные не требуются.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
mkdir -p "$repo/tmp"
fixture="$(mktemp -d "$repo/tmp/rfa-reset-test.XXXXXXXX")"
mkdir -p "$fixture/scripts" "$fixture/bin"
export TEST_CALLS="$fixture/calls"

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
cp "$repo/scripts/backup.sh" "$fixture/scripts/"
cp "$repo/scripts/reset-demo.sh" "$fixture/scripts/"
touch "$fixture/.env"

cat > "$fixture/bin/docker" <<'MOCK'
#!/usr/bin/env bash
set -eu
printf '%s\n' "$*" >> "$TEST_CALLS"
case " $* " in
  *' config --environment '*)
    if [[ " $* " = *' --project-name rfa-test '* ]]; then
      printf '%s\n' 'ERPNEXT_SITE_NAME=test.local'
    else
      [[ "${COMPOSE_PROJECT_NAME:-}" = rfa-test && "${ERPNEXT_SITE_NAME:-}" = test.local ]] || exit 44
      printf '%s\n' "ERPNEXT_SITE_NAME=$ERPNEXT_SITE_NAME"
    fi ;;
  *' config --format json '*) printf '{\n  "name": "rfa-test",\n  "services": {}\n}\n' ;;
  *' ps --status running '*' --services '*)
    if [[ "${TEST_WRITERS:-}" = 1 ]] ||
      { [[ "${TEST_WRITER_RESTARTED:-}" = 1 ]] && grep -Fq 'pg_dump' "$TEST_CALLS"; }; then
      printf '%s\n' 'app'
    fi ;;
  *' exec -T backend '*"bench --site test.local execute rfa_access.reset_demo.reset_demo"*)
    printf '%s\n' '{"Access Request": 3}' ;;
  *' exec -T backend '*"mktemp -d /tmp/rfa-backup.XXXXXXXX"*) printf '/tmp/rfa-backup.abcd1234\n' ;;
  *' exec -T backend env/bin/python - test.local /tmp/rfa-backup.'*)
    if [[ "${TEST_ERP_ENCRYPTED:-}" = 1 ]]; then exit 3; fi ;;
  *' exec -T backend '*' rmdir '*) ;;
  *' cp '*database.sql.gz' '*) printf -- '-- MariaDB dump\n-- Dump completed\n' | gzip > "${@: -1}" ;;
  *' cp '*files.tar' '*)
    if [[ "${TEST_BAD_ARCHIVE:-}" = 1 ]]; then printf 'invalid archive' > "${@: -1}"
    else tar -cf "${@: -1}" --files-from /dev/null; fi ;;
  *' cp '*site-config.json' '*) printf '{"db_type":"mariadb"}\n' > "${@: -1}" ;;
  *' exec -T postgres '*'pg_dump'*)
    if [[ "${TEST_PG_FAILURE:-}" = 1 ]]; then exit 42; fi
    printf -- '-- PostgreSQL database dump\n-- PostgreSQL database dump complete\n' ;;
  *) printf 'Unexpected docker call: %s\n' "$*" >&2; exit 43 ;;
esac
MOCK
chmod +x "$fixture/bin/docker"
export PATH="$fixture/bin:$PATH"

run_reset() {
  : > "$TEST_CALLS"
  bash "$fixture/scripts/reset-demo.sh" "$@" > "$fixture/output" 2>&1
}

run_reset || fail 'dry-run должен завершиться успешно'
grep -Fq '"Access Request": 3' "$fixture/output" || fail 'dry-run не показал счётчики'
! grep -Eq ' backup |env/bin/python|pg_dump|\[True\]' "$TEST_CALLS" || fail 'dry-run выполняет запись'

if run_reset --yes; then fail 'неизвестный флаг разрешён'; fi
[[ ! -s "$TEST_CALLS" ]] || fail 'при неизвестном флаге вызван Docker'

if TEST_WRITERS=1 run_reset --confirm; then fail 'сброс при работающих сервисах разрешён'; fi
! grep -Eq ' backup |env/bin/python|pg_dump|\[True\]' "$TEST_CALLS" || fail 'пропущена проверка окна обслуживания'

run_reset --confirm || fail 'успешный backup должен разрешить сброс'
awk '/pg_dump/ {backup=1} /\[True\]/ {if (backup) reset=1} END {exit !reset}' "$TEST_CALLS" \
  || fail 'удаление должно выполняться после свежей копии'
shopt -s nullglob
manifests=("$fixture"/backups/*/SHA256SUMS)
[[ ${#manifests[@]} = 1 ]] || fail 'нет одной проверенной копии'
(cd "$(dirname "${manifests[0]}")" && sha256sum --check --status SHA256SUMS) || fail 'неверная контрольная сумма'

if TEST_PG_FAILURE=1 run_reset --confirm; then fail 'ошибка pg_dump проигнорирована'; fi
! grep -Fq '[True]' "$TEST_CALLS" || fail 'ошибка pg_dump не остановила удаление (даже при наличии старой копии)'

if TEST_BAD_ARCHIVE=1 run_reset --confirm; then fail 'повреждённый архив принят'; fi
! grep -Fq '[True]' "$TEST_CALLS" || fail 'проверка файлов ERPNext не остановила удаление'

if TEST_ERP_ENCRYPTED=1 run_reset --confirm; then fail 'незашифрованная копия разрешена при Encrypt Backup'; fi
grep -Fq 'включено шифрование копий ERPNext' "$fixture/output" || fail 'не объяснён отказ при Encrypt Backup'
! grep -Eq ' (cp|pg_dump) |\[True\]' "$TEST_CALLS" || fail 'запись продолжилась после отказа при Encrypt Backup'

if TEST_WRITER_RESTARTED=1 run_reset --confirm; then fail 'запуск сервиса во время копирования не остановил сброс'; fi
grep -Fq 'pg_dump' "$TEST_CALLS" && ! grep -Fq '[True]' "$TEST_CALLS" \
  || fail 'проверка окна обслуживания после копирования не остановила сброс'

printf 'PASS: dry-run, единая цель, окно обслуживания до и после backup, отказы pg_dump, ERP-архива и Encrypt Backup\n'
