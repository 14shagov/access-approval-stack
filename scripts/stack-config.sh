#!/usr/bin/env bash
# Интерфейс: source scripts/stack-config.sh; rfa_resolve_endpoints [env_file].
# Только несекретные параметры. Парсим литералы dotenv, не выполняем .env.

rfa_config_value() {
  local key="${1:-}" file="${2:-.env}" line value='' raw
  case "$key" in
    ERP_ORIGIN|ERPNEXT_SITE_NAME|PROXY_BIND_ADDRESS|PROXY_HTTP_PORT|\
    ERP_TUNNEL_HTTPS_PORT|AP_TUNNEL_HTTPS_PORT|TELEGRAM_API_BASE|TELEGRAM_CONTROL_API_BASE|TELEGRAM_WEBHOOK_BASE_URL) ;;
    *) _rfa_config_error 'допускаются только ключи несекретной конфигурации'; return 2 ;;
  esac
  if [[ -v $key ]]; then
    printf '%s' "${!key}"
    return
  fi
  [[ -f "$file" ]] || return 0

  # Как в Compose, из повторяющихся присваиваний берём последнее.
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "${line%$'\r'}" =~ ^[[:space:]]*(export[[:space:]]+)?$key[[:space:]]*=(.*)$ ]]; then
      raw="${BASH_REMATCH[2]}"
      if [[ "$raw" =~ ^[[:space:]]*\'([^\']*)\'([[:space:]]+#.*|[[:space:]]*)$ ]] ||
         [[ "$raw" =~ ^[[:space:]]*\"([^\"]*)\"([[:space:]]+#.*|[[:space:]]*)$ ]]; then
        value="${BASH_REMATCH[1]}"
      else
        raw="${raw%%[[:space:]]#*}"
        raw="${raw#"${raw%%[![:space:]]*}"}"
        value="${raw%"${raw##*[![:space:]]}"}"
      fi
    fi
  done < "$file"
  printf '%s' "$value"
}

_rfa_port() {
  [[ "$1" =~ ^[1-9][0-9]{0,4}$ ]] && (( $1 <= 65535 ))
}

_rfa_host() {
  local label='[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
  [[ ${#1} -le 253 && "$1" =~ ^$label(\.$label)*$ ]]
}

_rfa_ipv4() {
  local part
  local -a parts
  [[ "$1" =~ ^(0|[1-9][0-9]{0,2})(\.(0|[1-9][0-9]{0,2})){3}$ ]] || return 1
  IFS=. read -ra parts <<< "$1"
  for part in "${parts[@]}"; do (( part <= 255 )) || return 1; done
}

_rfa_normalize_ipv6() {
  local left="$1" right='' condensed=0 group word canonical='' count
  local -a before=() after=()
  [[ "$1" == *:* && "$1" =~ ^[[:xdigit:]:]+$ ]] || return 1
  if [[ "$1" == *::* ]]; then
    left="${1%%::*}" right="${1#*::}" condensed=1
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

# Одно сравнимое представление для .env, ss и Docker; принимаем IPv4/IPv6 bind.
rfa_normalize_bind() {
  if _rfa_ipv4 "$1"; then printf '%s' "$1"; else _rfa_normalize_ipv6 "$1"; fi
}

# Печатает только hostname (без скобок и порта), если вход — HTTPS-origin.
rfa_https_host() {
  local re='^https://(\[([0-9A-Fa-f:]+)\]|([A-Za-z0-9.-]+))(:([1-9][0-9]{0,4}))?/?$'
  [[ "$1" =~ $re ]] || return 1
  local ipv6="${BASH_REMATCH[2]}" host="${BASH_REMATCH[3]}" port="${BASH_REMATCH[5]:-443}"
  _rfa_port "$port" || return 1
  if [[ -n "$ipv6" ]]; then
    _rfa_normalize_ipv6 "$ipv6" >/dev/null || return 1
    host="$ipv6"
  elif [[ "$host" =~ ^[0-9.]+$ ]]; then
    _rfa_ipv4 "$host" || return 1
  else
    _rfa_host "$host" || return 1
  fi
  printf '%s' "$host"
}

_rfa_config_error() {
  printf 'Конфигурация стека: %s\n' "$1" >&2
  return 2
}

# Результаты — переменные текущего shell, не меняем входы Compose и не экспортируем.
rfa_resolve_endpoints() {
  local file="${1:-.env}" origin public_host public_ip erp_tunnel ap_tunnel edge_port edge_bind edge_probe site
  origin="$(rfa_config_value ERP_ORIGIN "$file")"
  erp_tunnel="$(rfa_config_value ERP_TUNNEL_HTTPS_PORT "$file")"
  ap_tunnel="$(rfa_config_value AP_TUNNEL_HTTPS_PORT "$file")"
  edge_port="$(rfa_config_value PROXY_HTTP_PORT "$file")"
  edge_bind="$(rfa_config_value PROXY_BIND_ADDRESS "$file")"
  site="$(rfa_config_value ERPNEXT_SITE_NAME "$file")"
  erp_tunnel="${erp_tunnel:-39443}" ap_tunnel="${ap_tunnel:-39444}"
  edge_port="${edge_port:-80}" edge_bind="${edge_bind:-127.0.0.1}" site="${site:-erp.local}"

  public_host="$(rfa_https_host "$origin")" || {
    _rfa_config_error 'ERP_ORIGIN: нужен публичный HTTPS-origin без учётных данных, пути, query и fragment'; return 2
  }
  public_ip="$(rfa_normalize_bind "$public_host")" || public_ip=''
  if [[ "${public_host,,}" == localhost || "${public_host,,}" == *.localhost ||
    "$public_ip" == 127.* || "$public_ip" == 0.0.0.0 || "$public_ip" == :: || "$public_ip" == 0:0:0:0:0:0:0:1 ]]; then
    _rfa_config_error 'ERP_ORIGIN: укажите внешний HTTPS-origin, а не адрес туннеля'; return 2
  fi
  _rfa_port "$erp_tunnel" && _rfa_port "$ap_tunnel" && _rfa_port "$edge_port" || {
    _rfa_config_error 'PROXY_HTTP_PORT, ERP_TUNNEL_HTTPS_PORT и AP_TUNNEL_HTTPS_PORT: числа от 1 до 65535'; return 2
  }
  if [[ "$erp_tunnel" == "$ap_tunnel" || "$edge_port" == "$erp_tunnel" || "$edge_port" == "$ap_tunnel" ]]; then
    _rfa_config_error 'HTTP-порт шлюза и два HTTPS-порта туннелей должны различаться'; return 2
  fi
  edge_bind="$(rfa_normalize_bind "$edge_bind")" || {
    _rfa_config_error 'PROXY_BIND_ADDRESS: нужен числовой IPv4 или IPv6 без скобок'; return 2
  }
  case "$edge_bind" in
    0.0.0.0) edge_probe=127.0.0.1 ;;
    ::) edge_probe='[::1]' ;;
    *:*) edge_probe="[$edge_bind]" ;;
    *) edge_probe="$edge_bind" ;;
  esac
  [[ "$site" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || {
    _rfa_config_error 'недопустимое ERPNEXT_SITE_NAME'; return 2
  }

  RFA_ERP_SITE="$site" RFA_ERP_ORIGIN="${origin%/}" RFA_ERP_PUBLIC_HOST="$public_host"
  RFA_ERP_AUTHORITY="${RFA_ERP_ORIGIN#https://}"
  RFA_ERP_TUNNEL_PORT="$erp_tunnel" RFA_AP_TUNNEL_PORT="$ap_tunnel"
  RFA_ERP_TUNNEL_ORIGIN="https://localhost:$erp_tunnel" RFA_AP_TUNNEL_ORIGIN="https://localhost:$ap_tunnel"
  RFA_EDGE_HTTP_PORT="$edge_port" RFA_EDGE_BIND_ADDRESS="$edge_bind"
  RFA_EDGE_PROBE_ORIGIN="http://$edge_probe:$edge_port"
}
