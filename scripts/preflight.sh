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
  if code="$(curl -q -sS --proto '=https' --globoff --connect-timeout 5 --max-time 10 \
    -o /dev/null -w '%{http_code}' -- "$2" 2>/dev/null)" &&
    { [[ "$code" =~ ^[23][0-9]{2}$ ]] || [[ "$3" == registry && "$code" == 401 ]]; }; then
    row PASS "$1" "HTTPS доступен (HTTP $code)"
  else
    [[ "$code" =~ ^[0-9]{3}$ ]] || code=000
    row "$4" "$1" "HTTPS недоступен или неожиданный ответ (HTTP $code)"
  fi
}

wildcard() { [[ "$1" == '*' || "$1" == 0.0.0.0 || "$1" == :: ]]; }
normalize_addr() { local addr="${1#[}"; addr="${addr%]}"; rfa_normalize_bind "$addr" || printf '%s' "$addr"; }
bind_conflicts() {
  [[ "$1" == "$2" || "$1" == '*' || "$2" == '*' || "$1" == :: || "$2" == :: ||
    ( "$1" == 0.0.0.0 && "$2" != *:* ) || ( "$2" == 0.0.0.0 && "$1" != *:* ) ]]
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
  local sockets containers mapping='' caddy='' port wanted name bind addr owner id proto mapped foreign owned
  local -a ids=() own_addrs=() ports=("$RFA_EDGE_HTTP_PORT" "$RFA_ERP_TUNNEL_PORT" "$RFA_AP_TUNNEL_PORT")
  local -A required=(["$RFA_EDGE_HTTP_PORT"]="$RFA_EDGE_BIND_ADDRESS" ["$RFA_ERP_TUNNEL_PORT"]=127.0.0.1 ["$RFA_AP_TUNNEL_PORT"]=127.0.0.1)
  local -A names=(["$RFA_EDGE_HTTP_PORT"]='TCP edge HTTP' ["$RFA_ERP_TUNNEL_PORT"]='TCP ERP-туннель' ["$RFA_AP_TUNNEL_PORT"]='TCP AP-туннель')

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
    wanted="${required[$port]}" name="${names[$port]}"
    own_addrs=() foreign=0 owned=0
    while read -r id proto addr mapped; do
      [[ "$proto" == */tcp && "$mapped" == "$port" ]] || continue
      addr="$(normalize_addr "$addr")"
      if [[ "$id" == "$caddy" && -n "$caddy" ]]; then own_addrs+=("$addr"); fi
      if bind_conflicts "$wanted" "$addr"; then
        if [[ "$id" == "$caddy" && -n "$caddy" ]]; then owned=1; else foreign=1; fi
      fi
    done <<< "$mapping"

    while read -r _ _ _ bind _ owner; do
      [[ "$bind" == *:* && "${bind##*:}" == "$port" ]] || continue
      addr="$(normalize_addr "${bind%:*}")"
      bind_conflicts "$wanted" "$addr" || continue
      for mapped in "${own_addrs[@]}"; do
        if { [[ "$addr" == "$mapped" ]] || { [[ "$addr" == '*' ]] && wildcard "$mapped"; }; } && docker_socket_owner "$owner"; then
          continue 2
        fi
      done
      foreign=1
    done <<< "$sockets"

    if (( foreign )); then
      row FAIL "$name" 'необходимый bind занят вне Caddy этого Compose-проекта'
    elif (( owned )); then
      row PASS "$name" 'пересекающийся bind занят только Caddy этого Compose-проекта'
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
  row FAIL 'Конфигурация VM' 'исправьте ERP_ORIGIN, имя сайта или параметры публикации'; finish
fi
row PASS 'Конфигурация VM' 'обязательные параметры заданы'
if wildcard "$RFA_EDGE_BIND_ADDRESS"; then
  row WARN 'HTTP edge' 'bind на всех интерфейсах; ограничьте прямой вход в сети или на ВМ'
fi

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

check_ports
check_dns ERP_ORIGIN "$RFA_ERP_PUBLIC_HOST"
check_https 'Docker Hub' https://registry-1.docker.io/v2/ registry FAIL
check_https 'GHCR' https://ghcr.io/v2/ registry FAIL
check_https 'GitHub' https://github.com/ web FAIL
check_https 'npm registry' https://registry.npmjs.org/ web FAIL
api_base="$(rfa_config_value TELEGRAM_CONTROL_API_BASE "$ROOT/.env")"
api_base="${api_base:-$(rfa_config_value TELEGRAM_API_BASE "$ROOT/.env")}"
api_base="${api_base:-https://api.telegram.org/}"
if [[ "$api_base" == https://* ]]; then
  check_https 'Telegram Bot API' "$api_base" web WARN
else
  row WARN 'Telegram Bot API' 'HTTPS-проверка пропущена: задан иной протокол'
fi
finish
