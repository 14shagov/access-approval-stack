#!/usr/bin/env bash
# Контракт CLI; системные команды подменены, Docker и сеть не используются.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT/tests/infra" # CLI находит корень не по cwd.
unset DOCKER_HOST DOCKER_CONTEXT
export STACK_MODE=vm TLS_MODE=internal ERP_HOST=erp.example.test AP_HOST=pieces.example.test ERPNEXT_SITE_NAME=erp.local
export ERP_PORT=443 AP_PORT=443 ACME_EMAIL='' ACME_CA=''
export PROXY_TRUSTED_CIDR='' PROXY_BIND_ADDRESS='' PROXY_HTTP_PORT=''
export MOCK_OWN_ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export MOCK_FOREIGN_ID=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb

uname() {
  case "$1" in
    -s) printf '%s\n' "${MOCK_KERNEL:-Linux}" ;;
    -m) printf 'x86_64\n' ;;
    *) return 2 ;;
  esac
}
awk() {
  if [[ "${*: -1}" == /etc/os-release ]]; then
    printf 'ID=ubuntu\nVERSION_ID="24.04"\n' | command awk "${@:1:$#-1}"
  else
    command awk "$@"
  fi
}
id() {
  case "$1" in
    -u) printf '%s\n' "${MOCK_USER_ID:-1000}" ;;
    -Gn) printf '%s\n' "${MOCK_GROUPS:-users docker}" ;;
    *) return 2 ;;
  esac
}
docker() {
  case "$*" in
    'compose version --short') printf '%s\n' "${MOCK_COMPOSE:-v5.1.1}" ;;
    'info --format {{.DockerRootDir}}')
      if [[ "${MOCK_DOCKER:-}" == denied ]]; then printf 'SYNTHETIC_SECRET_VALUE' >&2; return 1; fi
      printf '/var/lib/docker\n' ;;
    'context inspect --format {{.Endpoints.docker.Host}}') printf 'unix:///var/run/docker.sock\n' ;;
    'ps -q --no-trunc')
      if [[ -n "${MOCK_MAPPING:-}" ]]; then printf '%s\n%s\n' "$MOCK_OWN_ID" "$MOCK_FOREIGN_ID"; fi ;;
    compose*'ps -q '*caddy|compose*'ps -q caddy') printf '%s\n' "$MOCK_OWN_ID" ;;
    inspect*)
      case "${MOCK_MAPPING:-}" in
        own) printf '%s 443/tcp 0.0.0.0 443\n' "$MOCK_OWN_ID" ;;
        foreign) printf '%s 80/tcp 0.0.0.0 443\n' "$MOCK_FOREIGN_ID" ;;
        *) return 111 ;;
      esac ;;
    *) printf 'Неожиданный вызов Docker\n' >&2; return 111 ;;
  esac
}
free() {
  printf '%s\n' '              total      used      free    shared  buff/cache   available' \
    "Mem:        ${MOCK_RAM_KIB:-8178896}    200000   7000000      3220      978896     7500000" \
    'Swap:             0         0         0'
}
df() {
  local free_kib=70000000
  if [[ "${*: -1}" == '/var/lib/docker' ]]; then free_kib="${MOCK_DOCKER_DISK_KIB:-$free_kib}"
  else free_kib="${MOCK_BACKUP_DISK_KIB:-$free_kib}"; fi
  printf '    Avail\n %s\n' "$free_kib"
}
timedatectl() { printf '%s\n' "${MOCK_NTP:-yes}"; }
ss() { printf '%s\n' "${MOCK_LISTEN:-}"; }
getent() { return 2; }
curl() {
  case "${*: -1}" in
    https://registry-1.docker.io/v2/|https://ghcr.io/v2/) printf '%s' "${MOCK_REGISTRY_CODE:-401}" ;;
    https://github.com|https://github.com/) printf '%s' "${MOCK_GITHUB_CODE:-200}" ;;
    https://registry.npmjs.org/) printf '%s' "${MOCK_NPM_CODE:-200}" ;;
    https://api.telegram.org|https://api.telegram.org/) printf '000'; return 7 ;;
    *) return 111 ;;
  esac
}
export -f uname awk id docker free df timedatectl ss getent curl

ran=0
expect() {
  local name="$1" status="$2" actual=0 text needle
  shift 2
  text="$(bash "$ROOT/scripts/preflight.sh" 2>&1)" || actual="$?"
  if [[ "$actual" != "$status" ]]; then
    printf 'FAIL %s: exit %s (ожидался %s)\n%s\n' "$name" "$actual" "$status" "$text" >&2
    exit 1
  fi
  for needle in "$@"; do
    if [[ "$text" != *"$needle"* ]]; then
      printf 'FAIL %s: нет строки %s\n%s\n' "$name" "$needle" "$text" >&2
      exit 1
    fi
  done
  if [[ "$text" == *example.test* || "$text" == *SYNTHETIC_SECRET_VALUE* ]]; then
    printf 'FAIL %s: в вывод попало значение конфигурации\n' "$name" >&2
    exit 1
  fi
  printf 'PASS %s\n' "$name"
  ran=$((ran + 1))
}

expect 'Ubuntu, Compose 5, 7.8 GiB; DNS и Telegram недоступны' 0 \
  'PASS  Docker Compose' 'PASS  Docker Hub' 'PASS  GHCR' 'WARN  DNS ERP_HOST' 'WARN  DNS AP_HOST' 'WARN  api.telegram.org'
MOCK_KERNEL=MINGW64_NT expect 'нативная Windows не проходит preflight VM' 1 'FAIL  Linux'
MOCK_COMPOSE=v2.19.9 expect 'Compose ниже 2.20' 1 'FAIL  Docker Compose'
MOCK_COMPOSE=2.20.0 MOCK_USER_ID=0 MOCK_GROUPS=root expect 'минимальная версия Compose и root' 0 'PASS  Доступ Docker'
MOCK_GROUPS=users MOCK_DOCKER=denied expect 'docker group ещё не активна и daemon недоступен' 1 \
  'FAIL  Доступ Docker' 'FAIL  Docker daemon' 'войдите заново'
DOCKER_HOST=ssh://example.test expect 'удалённый Docker не измеряется как локальный' 1 'нужен локальный Docker'
MOCK_RAM_KIB=6291455 MOCK_DOCKER_DISK_KIB=26214399 MOCK_BACKUP_DISK_KIB=26214399 MOCK_NTP=no \
  expect 'пороги RAM, обоих файловых систем и синхронизации времени' 1 \
  'FAIL  RAM' 'FAIL  Диск Docker' 'FAIL  Диск backups' 'FAIL  Синхронизация часов'
MOCK_REGISTRY_CODE=503 MOCK_GITHUB_CODE=503 expect 'обязательные хранилища недоступны' 1 \
  'FAIL  Docker Hub' 'FAIL  GHCR' 'FAIL  GitHub' 'WARN  api.telegram.org'
MOCK_NPM_CODE=503 expect 'npm нужен для установки закреплённого пакета на пустом стенде' 1 \
  'FAIL  npm registry' 'WARN  api.telegram.org'

MOCK_MAPPING=own MOCK_LISTEN=$'LISTEN 0 128 0.0.0.0:443 0.0.0.0:*\nLISTEN 0 128 0.0.0.0:8443 0.0.0.0:*' \
  expect 'повторный запуск: известная публикация Caddy и посторонний, но ненужный порт' 0 \
    'PASS  TCP 443' 'фактически опубликован Caddy' 'WARN  TCP 8443'
MOCK_MAPPING=own MOCK_LISTEN='LISTEN 0 128 0.0.0.0:443 0.0.0.0:* users:(("other-service",pid=90,fd=3))' \
  expect 'маппинг Caddy не скрывает чужой видимый процесс на том же bind' 1 'FAIL  TCP 443'
MOCK_MAPPING=foreign expect 'чужая публикация Docker без слушателя ss' 1 'FAIL  TCP 443'
AP_HOST=ERP.EXAMPLE.TEST expect 'для одного имени одинаковый порт конфликтует' 1 \
  'FAIL  Конфигурация VM' 'должны отличаться хостом или портом'
AP_HOST=ERP.EXAMPLE.TEST AP_PORT=9449 MOCK_LISTEN='LISTEN 0 128 0.0.0.0:9449 0.0.0.0:*' \
  expect 'дополнительный обязательный порт проверяется без публикации значения' 1 'FAIL  TCP AP_PORT'
TLS_MODE=acme expect 'ACME требует contact email' 1 'FAIL  ACME_EMAIL'
TLS_MODE=acme ACME_EMAIL=operator@example.test ACME_CA=https://acme-staging.example.test/directory \
  expect 'ACME допускает staging URL' 0 'PASS  Конфигурация VM'
TLS_MODE=acme ACME_EMAIL=operator@example.test ERP_PORT=9448 AP_PORT=9449 \
  expect 'ACME без стандартного TLS-входа 443' 1 'FAIL  Конфигурация VM' 'ERP_PORT или AP_PORT должен быть 443'
TLS_MODE=proxy PROXY_TRUSTED_CIDR=0.0.0.0/0 expect 'proxy не доверяет произвольным адресам' 1 'FAIL  PROXY_TRUSTED_CIDR'
TLS_MODE=proxy PROXY_TRUSTED_CIDR=192.0.2.0/24 expect 'proxy доверяет IP шлюза, а не подсети' 1 'FAIL  PROXY_TRUSTED_CIDR'
TLS_MODE=proxy PROXY_TRUSTED_CIDR=192.0.2.1/32 PROXY_BIND_ADDRESS=192.0.2.2 PROXY_HTTP_PORT=19080 \
  MOCK_LISTEN=$'LISTEN 0 128 127.0.0.1:19080 0.0.0.0:*\nLISTEN 0 128 0.0.0.0:443 0.0.0.0:*' \
  expect 'proxy публикует только выбранный адрес и HTTP-порт' 0 'PASS  TCP PROXY_HTTP_PORT' 'WARN  TCP 443'
TLS_MODE=proxy PROXY_TRUSTED_CIDR=2001:db8::2/128 PROXY_BIND_ADDRESS=2001:0DB8:0:0:0:0:0:1 \
  MOCK_LISTEN='LISTEN 0 128 [2001:db8::1]:80 [::]:*' \
  expect 'сокет IPv6 сравнивается с bind независимо от написания IPv6' 1 'FAIL  TCP 80'
TLS_MODE=proxy PROXY_TRUSTED_CIDR=2001:db8::2 PROXY_BIND_ADDRESS=0:0:0:0:0:0:0:0 \
  expect 'раскрытая запись IPv6 wildcard отклоняется как bind' 1 'FAIL  PROXY_BIND_ADDRESS'
AP_PORT=2019 expect 'внутренний admin-порт Caddy не публикуется как HTTPS-сайт' 1 'FAIL  Конфигурация VM' 'или 2019'
printf 'Preflight: %s сценариев\n' "$ran"
