#!/usr/bin/env bash
# Read-only проверка Linux-хоста перед развёртыванием VM. .env не исполняется.
set +x
set -uo pipefail
export LC_ALL=C

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" || exit 1
cd "$ROOT" || exit 1

failures=0 warnings=0
row() {
  printf '%s  %-23s %s\n' "$1" "$2" "$3"
  case "$1" in
    FAIL) failures=$((failures + 1)) ;;
    WARN) warnings=$((warnings + 1)) ;;
  esac
}
finish() {
  printf '\nИТОГ: FAIL=%s, WARN=%s\n' "$failures" "$warnings"
  exit "$((failures > 0))"
}

# Одно сравнимое представление для bind из .env, ss и Docker.
normalize_ipv6() {
  local input="$1" left="$1" right='' condensed=0 group word canonical='' count
  local -a before=() after=()
  [[ "$input" == *:* && "$input" =~ ^[[:xdigit:]:]+$ ]] || return 1
  if [[ "$input" == *::* ]]; then
    left="${input%%::*}" right="${input#*::}" condensed=1
  fi
  [[ "$left" != :* && "$left" != *: && "$right" != :* && "$right" != *: && "$right" != *::* ]] || return 1
  IFS=: read -ra before <<< "$left"
  IFS=: read -ra after <<< "$right"
  count=$((${#before[@]} + ${#after[@]}))
  (( (condensed && count < 8) || (!condensed && count == 8) )) || return 1
  while (( count < 8 )); do before+=(0); count=$((count + 1)); done
  for group in "${before[@]}" "${after[@]}"; do
    [[ "$group" =~ ^[[:xdigit:]]{1,4}$ ]] || return 1
    printf -v word '%x' "$((16#$group))"
    canonical+="${canonical:+:}$word"
  done
  if [[ "$canonical" == '0:0:0:0:0:0:0:0' ]]; then canonical=::; fi
  printf '%s' "$canonical"
}
is_ipv6() { normalize_ipv6 "$1" >/dev/null; }

is_ipv4() {
  local part
  local -a parts
  [[ "$1" =~ ^(0|[1-9][0-9]{0,2})(\.(0|[1-9][0-9]{0,2})){3}$ ]] || return 1
  IFS=. read -ra parts <<< "$1"
  for part in "${parts[@]}"; do (( part <= 255 )) || return 1; done
}

is_trusted_host() {
  local addr="${1%%/*}"
  wildcard "$(normalize_addr "$addr")" && return 1
  if is_ipv4 "$addr"; then
    [[ "$1" == "$addr" || "$1" == "$addr/32" ]]
  elif is_ipv6 "$addr"; then
    [[ "$1" == "$addr" || "$1" == "$addr/128" ]]
  else
    return 1
  fi
}

check_dns() {
  if getent ahosts "$2" >/dev/null 2>&1; then
    row PASS "DNS $1" 'имя разрешается на хосте'
  else
    row WARN "DNS $1" 'имя не разрешается на хосте; проверьте DNS снаружи (NAT возможен)'
  fi
}

check_disk() {
  local available
  available="$(df -k --output=avail -- "$2" 2>/dev/null | awk 'NR==2 {print $1}')"
  if [[ "$available" =~ ^[0-9]{1,15}$ ]] && (( 10#$available >= 25 * 1024 * 1024 )); then
    row PASS "$1" 'свободно не менее 25 GiB'
  else
    row FAIL "$1" 'нужно не менее 25 GiB свободного места; проверьте доступ к файловой системе'
  fi
}

check_https() {
  local code
  if code="$(curl -q -sS --proto '=https' --connect-timeout 5 --max-time 10 \
    -o /dev/null -w '%{http_code}' "$2" 2>/dev/null)" &&
    { [[ "$code" =~ ^[23][0-9]{2}$ ]] || [[ "$3" == registry && "$code" == 401 ]]; }; then
    row PASS "$1" "HTTPS доступен (HTTP $code)"
  else
    [[ "$code" =~ ^[0-9]{3}$ ]] || code=000
    row "$4" "$1" "HTTPS недоступен или неожиданный ответ (HTTP $code)"
  fi
}

wildcard() { [[ "$1" == '*' || "$1" == 0.0.0.0 || "$1" == :: ]]; }
normalize_addr() { local addr="${1#[}"; addr="${addr%]}"; normalize_ipv6 "$addr" || printf '%s' "$addr"; }
bind_conflicts() {
  [[ -z "$1" || "$1" == '*' || "$2" == '*' || "$1" == "$2" || "$2" == :: ]] ||
    [[ "$2" == 0.0.0.0 && "$1" != *:* ]]
}

docker_socket_owner() {
  local owner="$1"
  # Без root ss не покажет PID; тогда доверяем лишь точному фактическому bind Docker.
  [[ -n "$owner" ]] || return 0
  [[ "$owner" =~ \"([^\"]+)\" ]] || return 1
  while [[ "$owner" =~ \"([^\"]+)\" ]]; do
    case "${BASH_REMATCH[1]}" in docker-proxy|dockerd|rootlesskit) ;; *) return 1 ;; esac
    owner="${owner#*"${BASH_REMATCH[0]}"}"
  done
}

check_ports() {
  local sockets containers mapping='' caddy='' port wanted name bind addr owner id proto mapped overlap=0 foreign owned
  local -a ids=() own_addrs=() ports=(80 443 8443)
  local -A required=() names=([80]='TCP 80' [443]='TCP 443' [8443]='TCP 8443')
  if [[ "$tls" == proxy ]]; then
    required[$proxy_port]="$proxy_bind"
    if [[ ! -v names[$proxy_port] ]]; then ports+=("$proxy_port"); names[$proxy_port]='TCP PROXY_HTTP_PORT'; fi
  else
    for port in 80 "$erp_port" "$ap_port"; do required[$port]='*'; done
    if [[ ! -v names[$erp_port] ]]; then ports+=("$erp_port"); names[$erp_port]='TCP ERP_PORT'; fi
    if [[ ! -v names[$ap_port] ]]; then ports+=("$ap_port"); names[$ap_port]='TCP AP_PORT'; fi
  fi

  if ! sockets="$(ss -H -ltnp 2>/dev/null)"; then
    row FAIL 'TCP-порты' 'не удалось получить слушающие сокеты (нужен ss из iproute2)'
    return
  fi
  if (( docker_ready )); then
    # Проверяем и публикации без userland-proxy: они могут отсутствовать в ss.
    if ! containers="$(docker ps -q --no-trunc 2>/dev/null)"; then
      row FAIL 'TCP-порты Docker' 'не удалось проверить публикации контейнеров'
      return
    fi
    if [[ -n "$containers" ]]; then
      caddy="$(docker compose --project-directory "$ROOT" -f "$ROOT/docker-compose.yml" ps -q --no-trunc caddy 2>/dev/null)" || caddy=''
      [[ "$caddy" =~ ^[a-f0-9]{64}$ ]] || caddy=''
      while IFS= read -r id; do
        if [[ ! "$id" =~ ^[a-f0-9]{64}$ ]]; then
          row FAIL 'TCP-порты Docker' 'не удалось определить точные ID контейнеров'
          return
        fi
        ids+=("$id")
      done <<< "$containers"
      if ! mapping="$(docker inspect --type container --format \
        '{{ $id := .Id }}{{ range $port, $binds := .NetworkSettings.Ports }}{{ range $binds }}{{ printf "%s %s %s %s\n" $id $port .HostIp .HostPort }}{{ end }}{{ end }}' \
        "${ids[@]}" 2>/dev/null)"; then
        row FAIL 'TCP-порты Docker' 'не удалось сверить фактические публикации контейнеров'
        return
      fi
    fi
  fi

  for port in "${ports[@]}"; do
    wanted="${required[$port]:-}" name="${names[$port]}"
    own_addrs=() overlap=0 foreign=0 owned=0
    while read -r id proto addr mapped; do
      [[ "$proto" == */tcp && "$mapped" == "$port" ]] || continue
      addr="$(normalize_addr "$addr")"
      if [[ "$id" == "$caddy" && -n "$caddy" ]]; then own_addrs+=("$addr"); fi
      if bind_conflicts "$wanted" "$addr"; then
        overlap=1
        if [[ "$id" == "$caddy" && -n "$caddy" ]]; then owned=1; else foreign=1; fi
      fi
    done <<< "$mapping"

    while read -r _ _ _ bind _ owner; do
      [[ "$bind" == *:* && "${bind##*:}" == "$port" ]] || continue
      addr="$(normalize_addr "${bind%:*}")"
      bind_conflicts "$wanted" "$addr" || continue
      overlap=1
      for mapped in "${own_addrs[@]}"; do
        if { [[ "$addr" == "$mapped" ]] || { [[ "$addr" == '*' ]] && wildcard "$mapped"; }; } && docker_socket_owner "$owner"; then
          continue 2
        fi
      done
      foreign=1
    done <<< "$sockets"

    if [[ -z "$wanted" ]]; then
      if (( overlap )); then row WARN "$name" 'занят, но для этого режима не требуется'
      else row PASS "$name" 'свободен, но для этого режима не требуется'; fi
    elif (( foreign )); then
      row FAIL "$name" 'необходимый bind занят вне Caddy этого Compose-проекта'
    elif (( owned )); then
      row PASS "$name" 'фактически опубликован Caddy этого Compose-проекта'
    else
      row PASS "$name" 'конфликтов на требуемом bind не найдено'
    fi
  done
}

printf 'СТАТУС  ПРОВЕРКА                РЕЗУЛЬТАТ\n'
if [[ "$(uname -s 2>/dev/null)" != Linux ]]; then
  row FAIL 'Linux' 'preflight предназначен для Linux-ВМ; эталон Ubuntu 24.04 LTS x86_64'
  finish
fi
os="$(awk -F= '$1 == "ID" { id=$2 } $1 == "VERSION_ID" { version=$2 } END { gsub(/"/, "", version); print id, version }' /etc/os-release 2>/dev/null)"
if [[ "$os" == 'ubuntu 24.04' ]]; then
  row PASS 'Linux' 'Ubuntu 24.04 LTS — эталон'
else
  row WARN 'Linux' 'не эталон Ubuntu 24.04 LTS; совместимость дистрибутива не подтверждена'
fi
case "$(uname -m 2>/dev/null)" in
  x86_64) row PASS 'Архитектура' 'x86_64 — эталон' ;;
  aarch64|arm64) row WARN 'Архитектура' 'arm64: сначала подтвердите поддержку всех закреплённых образов' ;;
  *) row FAIL 'Архитектура' 'поддержка данной архитектуры не подтверждена' ;;
esac

# Подключаем только код из репозитория; настройки .env helper читает как литералы.
# shellcheck source=scripts/stack-config.sh
if [[ ! -r "$ROOT/scripts/stack-config.sh" ]] || ! . "$ROOT/scripts/stack-config.sh"; then
  row FAIL 'Конфигурация VM' 'не удалось подключить scripts/stack-config.sh'; finish
fi
if ! rfa_resolve_endpoints "$ROOT/.env"; then
  row FAIL 'Конфигурация VM' 'исправьте параметры режима, имён и портов'; finish
fi
if [[ "$RFA_MODE" != vm ]]; then row FAIL 'STACK_MODE' 'укажите vm'; finish; fi

tls="$RFA_TLS" erp_host="$RFA_ERP_HOST" ap_host="$RFA_AP_HOST"
erp_port="$RFA_ERP_PORT" ap_port="$RFA_AP_PORT"
config_ok=1
if [[ "$tls" == acme ]]; then
  email="$(rfa_config_value ACME_EMAIL "$ROOT/.env")" ca="$(rfa_config_value ACME_CA "$ROOT/.env")"
  if [[ ! "$email" =~ ^[^[:space:]@]+@[^[:space:]@]+$ ]]; then
    row FAIL 'ACME_EMAIL' 'нужен контактный e-mail в режиме acme'; config_ok=0
  fi
  if [[ -n "$ca" && ! "$ca" =~ ^https://[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]+)?(/[^[:space:]?#@]*)?$ ]]; then
    row FAIL 'ACME_CA' 'нужен HTTPS URL каталога ACME без userinfo/query'; config_ok=0
  fi
elif [[ "$tls" == proxy ]]; then
  proxy_bind="$RFA_EDGE_BIND_ADDRESS" proxy_port="$EDGE_HTTP_PORT"
  if ! is_trusted_host "$RFA_PROXY_TRUSTED_CIDR"; then
    row FAIL 'PROXY_TRUSTED_CIDR' 'укажите один IP шлюза (/32 для IPv4, /128 для IPv6)'; config_ok=0
  fi
  if ! is_ipv4 "$proxy_bind" && ! is_ipv6 "$proxy_bind"; then
    row FAIL 'PROXY_BIND_ADDRESS' 'нужен конкретный IP для bind, не wildcard'; config_ok=0
  else
    proxy_bind="$(normalize_addr "$proxy_bind")"
    if wildcard "$proxy_bind"; then
      row FAIL 'PROXY_BIND_ADDRESS' 'нужен конкретный IP для bind, не wildcard'; config_ok=0
    fi
  fi
fi
if (( config_ok )); then row PASS 'Конфигурация VM' 'обязательные параметры заданы'; fi

docker_ready=0 docker_root=''
if command -v docker >/dev/null 2>&1; then
  compose_version="$(docker compose version --short 2>/dev/null)" || compose_version=''
  if [[ "$compose_version" =~ ^v?([0-9]{1,4})\.([0-9]{1,4})\.[0-9]+([+-][A-Za-z0-9.+-]+)?$ ]] &&
    (( 10#${BASH_REMATCH[1]} > 2 || 10#${BASH_REMATCH[1]} == 2 && 10#${BASH_REMATCH[2]} >= 20 )); then
    row PASS 'Docker Compose' 'версия не ниже 2.20'
  else
    row FAIL 'Docker Compose' "нужен 'docker compose' версии 2.20 или новее"
  fi
  if [[ "$(id -u 2>/dev/null)" == 0 || " $(id -Gn 2>/dev/null) " == *' docker '* ]]; then
    row PASS 'Доступ Docker' 'root или активная группа docker'
  else
    row FAIL 'Доступ Docker' 'нужна группа docker в текущей сессии; после добавления войдите заново'
  fi
  if [[ -n "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" ]]; then
    endpoint="$DOCKER_HOST"
  else
    endpoint="$(docker context inspect --format '{{.Endpoints.docker.Host}}' 2>/dev/null)" || endpoint=''
  fi
  if [[ "$endpoint" != unix:///* ]]; then
    row FAIL 'Docker daemon' 'нужен локальный Docker через Unix-сокет, не удалённый context'
  elif docker_root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)" && [[ "$docker_root" == /* ]]; then
    docker_ready=1
    row PASS 'Docker daemon' 'docker info выполнен'
  else
    row FAIL 'Docker daemon' 'docker info недоступен; проверьте Docker и текущую сессию'
  fi
else
  row FAIL 'Docker' 'команда docker не найдена'
fi

memory_table="$(free -k 2>/dev/null)"
memory="$(awk '$1 == "Mem:" { print $2 }' <<< "$memory_table")"
if [[ "$memory" =~ ^[0-9]{1,15}$ ]] && (( 10#$memory >= 6 * 1024 * 1024 )); then
  row PASS 'RAM' 'не менее 6 GiB'
else
  row FAIL 'RAM' 'нужно не менее 6 GiB физической памяти'
fi
swap="$(awk '$1 == "Swap:" { print $2 }' <<< "$memory_table")"
if [[ "$swap" =~ ^[0-9]{1,15}$ ]] && (( 10#$swap > 0 )); then
  row PASS 'Swap' 'настроен'
else
  row WARN 'Swap' 'не обнаружен; swap может помочь пережить краткий пик RAM'
fi
if (( docker_ready )); then check_disk 'Диск Docker' "$docker_root"; fi
backup_path="$ROOT"
[[ ! -e backups ]] || backup_path="$ROOT/backups"
check_disk 'Диск backups' "$backup_path"

case "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" in
  yes) row PASS 'Синхронизация часов' 'время синхронизировано' ;;
  no) row FAIL 'Синхронизация часов' 'сначала синхронизируйте системное время (NTP)' ;;
  *) row WARN 'Синхронизация часов' 'не удалось проверить NTP; подтвердите синхронизацию вручную' ;;
esac

if (( config_ok )); then
  check_ports
  check_dns ERP_HOST "$erp_host"
  check_dns AP_HOST "$ap_host"
fi
check_https 'Docker Hub' https://registry-1.docker.io/v2/ registry FAIL
check_https 'GHCR' https://ghcr.io/v2/ registry FAIL
check_https 'GitHub' https://github.com/ web FAIL
check_https 'npm registry' https://registry.npmjs.org/ web FAIL
check_https 'api.telegram.org' https://api.telegram.org/ web WARN
finish
