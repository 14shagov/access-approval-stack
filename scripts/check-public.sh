#!/usr/bin/env bash
# Публичная диагностика только по HTTPS: сертификат, API и редиректы без перехода.
set +x
set -uo pipefail
export LC_ALL=C

usage() {
  printf '%s\n' 'Использование: bash scripts/check-public.sh <https://ERP[:порт]> [<https://Activepieces[:порт]>]' \
    'Один origin проверяет оба API; два origin нужны для разных хостов или портов.' \
    'При внутреннем CA добавьте корневой сертификат в доверенные или задайте CURL_CA_BUNDLE.' \
    'Требуются curl ≥ 7.88 с поддержкой %{certs} и openssl; HTTP-порт не предполагается.'
}

origin_ok() {
  local re='^https://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?)(:([1-9][0-9]{0,4}))?/?$'
  [[ "$1" =~ $re ]] || return 1
  local port="${BASH_REMATCH[4]:-443}"
  (( port <= 65535 ))
}

if [[ $# == 1 && ( "$1" == --help || "$1" == -h ) ]]; then usage; exit 0; fi
if (( $# < 1 || $# > 2 )) || ! origin_ok "$1" || ! origin_ok "${2-$1}"; then
  printf 'ОШИБКА: нужен HTTPS-origin без userinfo, пути, query и fragment.\n' >&2
  usage >&2
  exit 2
fi
for tool in curl openssl awk; do
  command -v "$tool" >/dev/null 2>&1 || { printf 'ОШИБКА: не найден %s.\n' "$tool" >&2; exit 2; }
done

erp="${1%/}" ap="${2-$1}" failures=0
ap="${ap%/}"
ca_args=()
# Schannel не читает CURL_CA_BUNDLE сам, но принимает явный --cacert.
if [[ -n "${CURL_CA_BUNDLE:-}" ]]; then ca_args=(--cacert "$CURL_CA_BUNDLE"); fi

location_safe() {
  local url="$1" scheme remain authority re='^([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]+)?$'
  url="${url%%\?*}"; url="${url%%\#*}"
  if [[ ! "$url" =~ ^[!-~]+$ || "$url" == *\\* ]]; then
    printf '[скрыто]'; return
  fi
  case "${url,,}" in
    http://*|https://*|//*)
      scheme="${url%%//*}//" remain="${url#*//}"
      authority="${remain%%/*}"
      if [[ "${authority##*@}" =~ $re ]]; then
        printf '%s%s%s' "$scheme" "${authority##*@}" "${remain#"$authority"}"
      else
        printf '[скрыто]'
      fi
      ;;
    *:*) printf '[скрыто]' ;; # Не HTTP(S), в том числе ссылки с непривычной схемой.
    *) printf '%s' "$url" ;;
  esac
}

show_certificate() {
  local pem info issuer expiry
  # Берём leaf с того же TLS-соединения, которое curl уже проверил.
  pem="$(awk '
    /-----BEGIN CERTIFICATE-----/ { sub(/^.*-----BEGIN CERTIFICATE-----/, "-----BEGIN CERTIFICATE-----"); emit=1 }
    emit { sub(/\r$/, ""); print }
    /-----END CERTIFICATE-----/ { exit }
  ' <<< "$1")"
  if [[ -n "$pem" ]] && info="$(openssl x509 -noout -issuer -enddate 2>/dev/null <<< "$pem")"; then
    issuer="${info%%$'\n'*}" expiry="${info#*$'\n'}"
    if [[ "$issuer" == issuer=?* && "$expiry" == notAfter=?* && "$expiry" != *$'\n'* ]]; then
      printf '  %s\n  %s\n' "$issuer" "$expiry"
      return 0
    fi
  fi
  printf '  FAIL: не удалось показать issuer/notAfter; проверьте curl ≥ 7.88 и поддержку %%{certs}.\n'
  failures=$((failures + 1))
}

probe() {
  local label="$1" url="$2" kind="$3" cert="$4" format='%{http_code}\n%{redirect_url}\n' response code location status=0
  [[ "$cert" != cert ]] || format+='%{certs}'
  # -q первым отключает ~/.curlrc (в том числе неявные insecure и location).
  response="$(curl -q -sS --proto '=https' --globoff --connect-timeout 5 --max-time 15 \
    "${ca_args[@]}" -o /dev/null -w "$format" -- "$url" 2>/dev/null)" || status="$?"
  {
    IFS= read -r code || :
    IFS= read -r location || :
  } <<< "$response"
  code="${code%$'\r'}" location="${location%$'\r'}"
  [[ "$code" =~ ^[0-9]{3}$ ]] || code=000
  printf '%s: HTTP %s\n' "$label" "$code"
  if (( status != 0 )) || [[ "$code" == 000 ]]; then
    if [[ "$kind" == api ]]; then
      printf '  FAIL: HTTPS-запрос не выполнен (curl=%s); проверьте сеть, имя и доверенный CA.\n' "$status"
      failures=$((failures + 1))
    else
      printf '  WARN: не удалось проверить HTTPS-редирект (curl=%s).\n' "$status"
    fi
    return
  fi
  if [[ -n "$location" ]]; then printf '  Location: %s\n' "$(location_safe "$location")"; fi
  if [[ "$cert" == cert ]]; then show_certificate "$response"; fi
  if [[ "$kind" == api && "$code" != 200 ]]; then
    printf '  FAIL: ожидался HTTP 200 без редиректа.\n'
    failures=$((failures + 1))
  fi
}

probe 'ERPNext ping' "$erp/api/method/ping" api cert
if [[ "$ap" == "$erp" ]]; then
  probe 'Activepieces health' "$ap/api/v1/health" api no-cert
  probe 'HTTPS /' "$erp/" redirect no-cert
else
  probe 'Activepieces health' "$ap/api/v1/health" api cert
  probe 'ERPNext HTTPS /' "$erp/" redirect no-cert
  probe 'Activepieces HTTPS /' "$ap/" redirect no-cert
fi
exit "$((failures > 0))"
