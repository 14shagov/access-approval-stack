#!/usr/bin/env bash
# Интерфейс: source scripts/stack-config.sh; rfa_resolve_endpoints [env_file].
# Только несекретные параметры. Парсим литералы dotenv, не выполняем .env.

rfa_config_value() {
  local key="${1:-}" file="${2:-.env}" line value='' raw
  case "$key" in
    STACK_MODE|TLS_MODE|ERP_HOST|AP_HOST|ERP_PORT|AP_PORT|ERPNEXT_SITE_NAME|ACME_EMAIL|ACME_CA|\
    LOCAL_HTTP_PORT|LOCAL_HTTPS_PORT|LOCAL_AP_HTTPS_PORT|PROXY_BIND_ADDRESS|PROXY_HTTP_PORT|PROXY_TRUSTED_CIDR) ;;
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

_rfa_config_error() {
  printf 'Конфигурация стека: %s\n' "$1" >&2
  return 2
}

# Результаты — переменные текущего shell, не меняем входы Compose и не экспортируем.
rfa_resolve_endpoints() {
  local file="${1:-.env}" mode tls erp_host ap_host erp_port ap_port http_port proxy_port bind peer site
  mode="$(rfa_config_value STACK_MODE "$file")"
  tls="$(rfa_config_value TLS_MODE "$file")"
  mode="${mode:-local}"
  tls="${tls:-internal}"
  erp_host="$(rfa_config_value ERP_HOST "$file")"
  ap_host="$(rfa_config_value AP_HOST "$file")"
  erp_port="$(rfa_config_value ERP_PORT "$file")"
  ap_port="$(rfa_config_value AP_PORT "$file")"
  site="$(rfa_config_value ERPNEXT_SITE_NAME "$file")"
  peer=''

  case "$mode" in
    local)
      erp_host="${erp_host:-localhost}"
      ap_host="${ap_host:-localhost}"
      erp_port="${erp_port:-$(rfa_config_value LOCAL_HTTPS_PORT "$file")}"
      ap_port="${ap_port:-$(rfa_config_value LOCAL_AP_HTTPS_PORT "$file")}"
      erp_port="${erp_port:-9443}"
      ap_port="${ap_port:-9444}"
      http_port="$(rfa_config_value LOCAL_HTTP_PORT "$file")"
      http_port="${http_port:-9080}"
      bind=127.0.0.1
      ;;
    vm)
      erp_port="${erp_port:-443}"
      ap_port="${ap_port:-443}"
      http_port=80
      bind=''
      ;;
    *) _rfa_config_error 'STACK_MODE: допустимы local и vm'; return 2 ;;
  esac

  case "$tls" in
    internal) ;;
    acme)
      http_port=80
      if [[ "$erp_port" != 443 && "$ap_port" != 443 ]]; then
        _rfa_config_error 'TLS_MODE=acme: ERP_PORT или AP_PORT должен быть 443'; return 2
      fi
      ;;
    proxy)
      proxy_port="$(rfa_config_value PROXY_HTTP_PORT "$file")"
      http_port="${proxy_port:-$http_port}"
      bind="$(rfa_config_value PROXY_BIND_ADDRESS "$file")"
      bind="${bind:-127.0.0.1}"
      peer="$(rfa_config_value PROXY_TRUSTED_CIDR "$file")"
      ;;
    *) _rfa_config_error 'TLS_MODE: допустимы internal, acme и proxy'; return 2 ;;
  esac

  _rfa_host "$erp_host" && _rfa_host "$ap_host" || {
    _rfa_config_error 'ERP_HOST и AP_HOST: задайте имена без схемы, порта и пути'; return 2
  }
  if [[ "$mode" == vm || "$tls" == acme ]]; then
    local host
    for host in "$erp_host" "$ap_host"; do
      if [[ "$host" != *.* || "${host##*.}" =~ ^[0-9]+$ ]]; then
        _rfa_config_error 'для VM/ACME ERP_HOST и AP_HOST должны быть DNS-именами, не IP'; return 2
      fi
    done
  fi
  _rfa_port "$erp_port" && _rfa_port "$ap_port" && _rfa_port "$http_port" || {
    _rfa_config_error 'порты должны быть целыми числами от 1 до 65535'; return 2
  }
  if [[ "${erp_host,,}" == "${ap_host,,}" && "$erp_port" == "$ap_port" ]]; then
    _rfa_config_error 'ERPNext и Activepieces должны отличаться хостом или портом'; return 2
  fi
  if [[ "$tls" != proxy ]]; then
    local port
    for port in "$erp_port" "$ap_port"; do
      if [[ "$port" == 80 || "$port" == 2019 || "$port" == "$http_port" ]]; then
        _rfa_config_error 'HTTPS-порт не должен совпадать с edge HTTP, 80 или 2019'; return 2
      fi
    done
  fi

  RFA_MODE="$mode" RFA_TLS="$tls"
  RFA_ERP_SITE="${site:-erp.local}"
  RFA_ERP_HOST="$erp_host" RFA_AP_HOST="$ap_host"
  RFA_ERP_PORT="$erp_port" RFA_AP_PORT="$ap_port"
  ERP_ORIGIN="https://$erp_host:$erp_port" AP_ORIGIN="https://$ap_host:$ap_port"
  EDGE_HTTP_PORT="$http_port" RFA_EDGE_BIND_ADDRESS="$bind" RFA_PROXY_TRUSTED_CIDR="$peer"
}
