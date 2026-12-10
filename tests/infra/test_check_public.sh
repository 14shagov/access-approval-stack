#!/usr/bin/env bash
# Контракт CLI; curl/openssl подменены, ни один запрос не уходит в сеть.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
unset CURL_CA_BUNDLE

curl() {
  local code=200 location='' arg has_ca=0 require_ca=0
  [[ "$1" == -q ]] || return 111
  for arg do
    case "$arg" in -k|--insecure|-L|--location|--location-trusted) return 111 ;; esac
    if (( require_ca )); then [[ "$arg" == '/synthetic roots/root.pem' ]] || return 111; has_ca=1; fi
    if [[ "$arg" == --cacert ]]; then require_ca=1; else require_ca=0; fi
  done
  case "${*: -1}" in
    https://stack.example.test:9449/api/method/ping) ;;
    https://stack.example.test:9449/api/v1/health)
      if [[ "${MOCK_AP_REDIRECT:-}" == yes ]]; then
        code=307 location='//synthetic_user:synthetic_pass@other.example.test/login?key=SYNTHETIC_SECRET_VALUE'
      fi
      ;;
    https://stack.example.test:9449/)
      if [[ "${MOCK_ROOT_OFFLINE:-}" == yes ]]; then printf '000\n\n'; return 7; fi
      code=302 location='https://synthetic_user:synthetic_pass@stack.example.test:9449/login?key=SYNTHETIC_SECRET_VALUE#opaque-fragment'
      ;;
    https://erp.example.test:8443/api/method/ping|https://ap.example.test:5443/api/v1/health) ;;
    https://erp.example.test:8443/)
      code=303 location='/app?access_token=SYNTHETIC_SECRET_VALUE#opaque-fragment'
      ;;
    https://ap.example.test:5443/) ;;
    https://localhost:9443/api/method/ping|https://localhost:9443/api/v1/health|https://localhost:9443/)
      if (( ! has_ca )); then printf '000\n\n'; return 60; fi
      ;;
    *) return 111 ;;
  esac
  printf '%s\n%s\n' "$code" "$location"
  printf '%s\n' 'Subject:CN=stack.example.test' 'Cert:-----BEGIN CERTIFICATE-----' 'TEST' '-----END CERTIFICATE-----'
}

openssl() {
  [[ "$*" == 'x509 -noout -issuer -enddate' && "$(command awk 'NR==2 {print}')" == TEST ]] || return 111
  printf '%s\n' 'issuer=CN = Synthetic CA' 'notAfter=Jan 01 00:00:00 2040 GMT'
}
export -f curl openssl

ran=0
expect() {
  local name="$1" status="$2" actual=0 text needle
  shift 2
  local -a args=()
  while [[ "$1" != '--' ]]; do args+=("$1"); shift; done
  shift
  text="$(bash "$ROOT/scripts/check-public.sh" "${args[@]}" 2>&1)" || actual="$?"
  if [[ "$actual" != "$status" ]]; then
    printf 'FAIL %s: exit %s (ожидался %s)\n%s\n' "$name" "$actual" "$status" "$text" >&2
    exit 1
  fi
  for needle; do
    if [[ "$text" != *"$needle"* ]]; then
      printf 'FAIL %s: нет строки %s\n%s\n' "$name" "$needle" "$text" >&2
      exit 1
    fi
  done
  case "$text" in
    *synthetic_user*|*synthetic_pass*|*SYNTHETIC_SECRET_VALUE*|*opaque-fragment*)
      printf 'FAIL %s: в вывод попало скрываемое значение\n' "$name" >&2; exit 1 ;;
  esac
  printf 'PASS %s\n' "$name"
  ran=$((ran + 1))
}

expect 'один origin, нестандартный порт, редирект без userinfo/query/fragment' 0 \
  'https://stack.example.test:9449/' -- 'ERPNext ping: HTTP 200' 'Activepieces health: HTTP 200' \
  'issuer=CN = Synthetic CA' 'notAfter=Jan 01 00:00:00 2040 GMT' 'HTTPS /: HTTP 302' \
  'Location: https://stack.example.test:9449/login'
expect 'разные origins сохраняют указанные хосты и порты' 0 \
  'https://erp.example.test:8443' 'https://ap.example.test:5443' -- 'ERPNext ping: HTTP 200' \
  'Activepieces health: HTTP 200' 'ERPNext HTTPS /: HTTP 303' 'Activepieces HTTPS /: HTTP 200' 'Location: /app'
MOCK_AP_REDIRECT=yes expect 'редирект API считается отказом и не выполняется' 1 \
  'https://stack.example.test:9449' -- 'Activepieces health: HTTP 307' 'Location: //other.example.test/login' \
  'ожидался HTTP 200 без редиректа'
MOCK_ROOT_OFFLINE=yes expect 'недоступность HTTPS / — только предупреждение при обоих API 200' 0 \
  'https://stack.example.test:9449' -- 'HTTPS /: HTTP 000' 'WARN: не удалось проверить HTTPS-редирект'
expect 'внутренний CA без явного доверия не проходит' 1 \
  'https://localhost:9443' -- 'ERPNext ping: HTTP 000' 'Activepieces health: HTTP 000' 'curl=60' 'проверьте сеть, имя и доверенный CA'
CURL_CA_BUNDLE='/synthetic roots/root.pem' expect 'внутренний CA принимается через bundle без insecure' 0 \
  'https://localhost:9443' -- 'ERPNext ping: HTTP 200' 'Activepieces health: HTTP 200' 'issuer=CN = Synthetic CA'
expect 'простой HTTP не допускается' 2 'http://stack.example.test:9449' -- 'нужен HTTPS-origin'
expect 'userinfo и query во входе отклоняются без повторения значений' 2 \
  'https://synthetic_user:synthetic_pass@stack.example.test:9449/?key=SYNTHETIC_SECRET_VALUE' -- 'нужен HTTPS-origin'
printf 'Check-public: %s сценариев\n' "$ran"
