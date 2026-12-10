#!/usr/bin/env bash
# Первичная настройка стенда: .env с секретами, запуск стека, сайт ERPNext,
# первый пользователь Activepieces. Скрипт идемпотентен: повторный запуск
# не перезаписывает существующие значения и не меняет пароли.
#
# Секреты не печатаются. Значения остаются в .env.
set -euo pipefail
set +x
umask 077
# В Git Bash на Windows не преобразовывать пути внутри контейнера.
export MSYS_NO_PATHCONV=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
source scripts/stack-config.sh

HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-900}"

say() { printf '%s\n' "$*"; }
err() { printf 'ОШИБКА: %s\n' "$*" >&2; }
die() { err "$*"; exit 1; }

skip_preflight=no
case "$#:${1:-}" in
  0:) ;;
  1:--skip-preflight) skip_preflight=yes ;;
  1:-h|1:--help) say 'Использование: bash scripts/bootstrap.sh [--skip-preflight]'; exit 0 ;;
  *) die 'использование: bash scripts/bootstrap.sh [--skip-preflight]' ;;
esac

need() {
  command -v "$1" >/dev/null 2>&1 || die "не найдено: $1"
}

# --- генерация значений -------------------------------------------------------

rand_hex() { # $1 — число байт
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$1"
  else
    head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'
  fi
}

rand_password() { # 28 символов, без спецсимволов
  LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 28
}

# --- работа с .env ------------------------------------------------------------

env_get() {
  [ -f .env ] || return 0
  awk -F= -v k="$1" '$1 == k { sub("^"k"=", ""); sub(/\r$/, ""); value=$0 } END { print value }' .env
}

env_set() { # ключ значение
  local key="$1" value="$2" tmp
  tmp="$(mktemp "$ROOT/.env.tmp.XXXXXX")"
  awk -v k="$key" -v v="$value" '
    $0 ~ "^[[:space:]]*(export[[:space:]]+)?"k"[[:space:]]*=" { if (!done) print k"="v; done=1; next }
    { print }
    END { if (!done) print k"="v }
  ' .env > "$tmp"
  mv "$tmp" .env
  chmod 600 .env 2>/dev/null || true
}

ensure_secret() { # ключ команда [аргументы]
  local key="$1" current
  shift
  current="$(env_get "$key")"
  if [ -z "$current" ]; then
    env_set "$key" "$("$@")"
    say "  сгенерировано: $key"
  fi
}
ask() { # вопрос значение_по_умолчанию
  local question="$1" default="${2:-}" answer
  if [ ! -t 0 ]; then printf '%s' "$default"; return; fi
  if [ -n "$default" ]; then
    printf '%s [%s]: ' "$question" "$default" >&2
  else
    printf '%s: ' "$question" >&2
  fi
  read -r answer || true
  printf '%s' "${answer:-$default}"
}

# --- проверки окружения -------------------------------------------------------

need docker
need awk
need grep
docker compose version >/dev/null 2>&1 || die "нужен Docker Compose v2 (команда 'docker compose')"

compose_version="$(docker compose version --short 2>/dev/null | sed 's/^v//')"
[[ "$compose_version" =~ ^([0-9]+)\.([0-9]+) ]] || die 'не удалось определить версию Docker Compose'
(( 10#${BASH_REMATCH[1]} > 2 || (10#${BASH_REMATCH[1]} == 2 && 10#${BASH_REMATCH[2]} >= 20) )) \
  || die 'нужен Docker Compose 2.20 или новее'
say "Docker Compose: $compose_version"

if [ ! -f .env.example ]; then
  die "нет .env.example — запускайте скрипт из корня репозитория"
fi

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env 2>/dev/null || true
  say "Создан .env из .env.example"
else
  say "Используется существующий .env"
fi

# --- режим работы -------------------------------------------------------------

mode="$(rfa_config_value STACK_MODE .env)"
if [ -z "$mode" ]; then
  mode="$(ask 'Режим стека: local или vm' 'local')"
fi
case "$mode" in
  local|vm) ;;
  *) die 'STACK_MODE должен быть local или vm' ;;
esac
env_set STACK_MODE "$mode"
tls="$(rfa_config_value TLS_MODE .env)"
if [ -z "$tls" ]; then
  if [ "$mode" = vm ]; then tls="$(ask 'TLS_MODE: internal, acme или proxy' 'internal')"; else tls=internal; fi
fi
case "$tls" in internal|acme|proxy) ;; *) die 'TLS_MODE должен быть internal, acme или proxy' ;; esac
env_set TLS_MODE "$tls"
export STACK_MODE="$mode" TLS_MODE="$tls"

if [ "$mode" = vm ] || [ "$tls" = acme ]; then
  erp_host="$(rfa_config_value ERP_HOST .env)"
  ap_host="$(rfa_config_value AP_HOST .env)"
  [ -n "$erp_host" ] || erp_host="$(ask 'DNS-имя ERPNext (ERP_HOST)')"
  [ -n "$ap_host" ] || ap_host="$(ask 'DNS-имя Activepieces (AP_HOST)')"
  [ -n "$erp_host" ] && [ -n "$ap_host" ] || die 'задайте ERP_HOST и AP_HOST'
  export ERP_HOST="$erp_host" AP_HOST="$ap_host"
fi
if [ "$tls" = acme ]; then
  email="$(rfa_config_value ACME_EMAIL .env)"
  [ -n "$email" ] || email="$(ask 'Контактный адрес для ACME (ACME_EMAIL)')"
  [[ "$email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ ]] || die 'задайте корректный ACME_EMAIL'
  export ACME_EMAIL="$email"
fi

rfa_resolve_endpoints .env || exit 2
site="$RFA_ERP_SITE"
[[ "$site" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die 'недопустимое ERPNEXT_SITE_NAME'
if [ "$mode" = vm ] || [ "$tls" = acme ]; then
  env_set ERP_HOST "$RFA_ERP_HOST"
  env_set AP_HOST "$RFA_AP_HOST"
fi
[ "$tls" != acme ] || env_set ACME_EMAIL "$email"
say "Режим: $RFA_MODE, TLS: $RFA_TLS"
if [ "$RFA_MODE" = vm ]; then
  if [ "$skip_preflight" = yes ]; then
    say 'Предварительные проверки ВМ пропущены по --skip-preflight'
  else
    bash scripts/preflight.sh || die 'предварительные проверки ВМ не прошли'
  fi
fi

# --- секреты ------------------------------------------------------------------

say "Проверяю секреты в .env (существующие значения не меняются)"
ensure_secret DB_PASSWORD rand_password
ensure_secret ADMIN_PASSWORD rand_password
ensure_secret AP_POSTGRES_PASSWORD rand_hex 24
ensure_secret AP_ENCRYPTION_KEY rand_hex 16   # 32 hex-символа, как требует документация
ensure_secret AP_JWT_SECRET rand_hex 32       # 64 hex-символа
ensure_secret AP_ADMIN_PASSWORD rand_password
ensure_secret TELEGRAM_WEBHOOK_SECRET rand_hex 24
ensure_secret RFA_WEBHOOK_SECRET rand_hex 24

# Пароли тестовых учёток приложения: в репозиторий не попадают, только в .env.
for account in DMITRY MARIA IVAN ANNA VIEWER ACTIVEPIECES_SVC; do
  ensure_secret "RFA_PW_${account}" rand_password
done

# Адреса внутренних сервисов ERPNext; публичные origin на них не влияют.
[ -n "$(env_get DB_HOST)" ] || env_set DB_HOST db
[ -n "$(env_get DB_PORT)" ] || env_set DB_PORT 3306
[ -n "$(env_get REDIS_CACHE)" ] || env_set REDIS_CACHE redis-cache:6379
[ -n "$(env_get REDIS_QUEUE)" ] || env_set REDIS_QUEUE redis-queue:6379
[ -n "$(env_get PULL_POLICY)" ] || env_set PULL_POLICY missing

# --- запуск -------------------------------------------------------------------

say "Проверяю конфигурацию compose"
docker compose config --quiet || die "docker compose config завершился с ошибкой"

# Собственный образ ERPNext: официальный frappe/erpnext плюс приложение rfa_access.
image="${CUSTOM_IMAGE:-$(env_get CUSTOM_IMAGE)}:${CUSTOM_TAG:-$(env_get CUSTOM_TAG)}"
retry_docker() {
  local label="$1" attempt
  shift
  for attempt in 1 2 3; do
    say "  $label: попытка $attempt из 3"
    if "$@"; then return 0; fi
    [ "$attempt" = 3 ] || sleep "$((attempt * 5))"
  done
  return 1
}

if [ "$RFA_MODE" = vm ]; then
  say 'Загружаю закреплённые образы (первый запуск зависит от сети)'
  images="$(docker compose config --images)" || die 'не удалось определить образы Compose'
  base="${RFA_BASE_IMAGE:-$(env_get RFA_BASE_IMAGE)}"
  while IFS= read -r remote_image; do
    remote_image="${remote_image%$'\r'}"
    [ -n "$remote_image" ] && [ "$remote_image" != "$image" ] || continue
    retry_docker "скачивание $remote_image" docker pull "$remote_image" || die "не удалось скачать $remote_image"
  done < <(printf '%s\n%s\n' "$images" "${base:-frappe/erpnext:v16.60.0}" | sort -u)
fi
say "Образ ERPNext: $image"
# Собираем всегда: при том же теге в образе может быть старый код приложения.
# С кешем сборка занимает секунды, полная — только при изменении приложения или базы.
say 'Сборка ERPNext: на холодном кеше обычно несколько минут; при повторе быстрее'
retry_docker 'сборка ERPNext' docker compose build backend || die "не удалось собрать $image"
say "  образ собран"

say "Поднимаю стек (первый запуск может скачивать образы)"
# Первый старт может вернуть ошибку: база ещё инициализируется и её healthcheck не прошёл.
# Поэтому ошибку не считаем фатальной — ниже повторяем up до готовности.
docker compose up -d || say "  запуск вернул ошибку, повторяю по мере готовности баз"

say "Жду готовности сервисов (до $((HEALTH_TIMEOUT / 60)) мин)"
deadline=$((SECONDS + HEALTH_TIMEOUT))
attempt=0
while :; do
  pending=""
  for service in $(docker compose config --services); do
    container="$(docker compose ps -aq "$service" 2>/dev/null || true)"
    if [ -z "$container" ]; then
      pending="$pending $service(нет контейнера)"
      continue
    fi
    state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container")"
    case "$state" in
      healthy|running) ;;
      exited)
        code="$(docker inspect -f '{{.State.ExitCode}}' "$container")"
        # configurator — одноразовый сервис, он обязан завершиться с кодом 0
        if [ "$service" = "configurator" ] && [ "$code" = "0" ]; then
          :
        else
          pending="$pending $service(exited:$code)"
        fi
        ;;
      *) pending="$pending $service($state)" ;;
    esac
  done

  if [ -z "$pending" ]; then
    say "Все сервисы готовы"
    break
  fi
  # Сервисы, которые ждали готовности баз, остаются в состоянии created и сами
  # не поднимутся: повторяем up на каждой итерации (compose идемпотентен).
  if [ "$attempt" -lt 60 ]; then
    attempt=$((attempt + 1))
    say "  запуск/повтор $attempt: не готово:$pending"
    docker compose up -d >/dev/null 2>&1 || true
  fi

  if [ "$SECONDS" -ge "$deadline" ]; then
    err "не дождался готовности:$pending"
    err "смотрите логи: docker compose logs --tail 50"
    exit 1
  fi
  sleep 5
done

# --- сайт ERPNext -------------------------------------------------------------

say "Проверяю сайт ERPNext: $site"
apps="$(docker compose exec -T backend bench --site "$site" list-apps 2>/dev/null || true)"
if printf '%s' "$apps" | grep -q erpnext; then
  say "  сайт уже существует"
else
  say "  создаю сайт (несколько минут)"
  DB_PASSWORD="$(env_get DB_PASSWORD)" ADMIN_PASSWORD="$(env_get ADMIN_PASSWORD)" \
    docker compose exec -T -e DB_PASSWORD -e ADMIN_PASSWORD -e ERP_SITE="$site" backend bash -c \
    'printf "%s\n%s\n%s\n" "$DB_PASSWORD" "$ADMIN_PASSWORD" "$ADMIN_PASSWORD" | \
     bench new-site "$ERP_SITE" --mariadb-user-host-login-scope="172.%.%.%" --install-app erpnext' \
    >/dev/null || die "не удалось создать сайт, смотрите: docker compose logs backend"
  say "  сайт создан"
fi

docker compose exec -T backend bench --site "$site" set-config host_name "$ERP_ORIGIN" >/dev/null \
  || die 'не удалось записать внешний адрес ERPNext'
docker compose exec -T backend bench --site "$site" enable-scheduler >/dev/null 2>&1 \
  || die 'не удалось включить планировщик ERPNext'
say "  планировщик включён"

apps="$(docker compose exec -T backend bench --site "$site" list-apps 2>/dev/null || true)"
if printf '%s' "$apps" | grep -q rfa_access; then
  say "  приложение rfa_access уже установлено"
else
  say "  устанавливаю приложение rfa_access"
  docker compose exec -T backend bench --site "$site" install-app rfa_access >/dev/null \
    || die "не удалось установить rfa_access (docker compose logs backend)"
  say "  приложение установлено"
fi

say "  применяю миграции приложения"
site_tz="${RFA_TIMEZONE:-$(env_get RFA_TIMEZONE)}"
docker compose exec -T -e RFA_TIMEZONE="${site_tz:-Europe/Moscow}" backend bench --site "$site" migrate >/dev/null \
  || die "не удалось выполнить migrate (docker compose logs backend)"

say "  выдаю ключи API служебному пользователю"
ensure_secret ERP_API_SECRET rand_hex 20
keys_json="$(ERP_API_SECRET="$(env_get ERP_API_SECRET)" \
  docker compose exec -T -e ERP_API_SECRET backend bench --site "$site" execute \
  "frappe.get_attr('rfa_access.setup.webhook.ensure_api_keys')(user='activepieces-svc@example.local', secret=__import__('os').environ.get('ERP_API_SECRET'))['api_key']" \
  2>/dev/null | tail -1)" || die 'не удалось настроить ключи ERPNext для Activepieces'
api_key="$(printf '%s' "$keys_json" | tail -1 | tr -d '\r"')"
[[ "$api_key" =~ ^[A-Za-z0-9]+$ ]] || die 'ERPNext не вернул ключ API'
# После восстановления или пересоздания сайта ключ в .env может устареть.
[ "$(env_get ERP_API_KEY)" = "$api_key" ] || env_set ERP_API_KEY "$api_key"
say '  ключи в .env (ERP_API_KEY, ERP_API_SECRET)'

say "  выставляю пароли тестовых учёток из .env"
docker compose exec -T \
  -e RFA_PW_DMITRY="$(env_get RFA_PW_DMITRY)" \
  -e RFA_PW_MARIA="$(env_get RFA_PW_MARIA)" \
  -e RFA_PW_IVAN="$(env_get RFA_PW_IVAN)" \
  -e RFA_PW_ANNA="$(env_get RFA_PW_ANNA)" \
  -e RFA_PW_VIEWER="$(env_get RFA_PW_VIEWER)" \
  -e RFA_PW_ACTIVEPIECES_SVC="$(env_get RFA_PW_ACTIVEPIECES_SVC)" \
  backend bench --site "$site" execute "frappe.get_attr(\"rfa_access.setup.install.sync_passwords\")()" >/dev/null \
  || echo "  предупреждение: не удалось выставить пароли"

# --- настройки Desk и интеграции ----------------------------------------------

ap_email="$(env_get AP_ADMIN_EMAIL)"
[ -n "$ap_email" ] || ap_email="admin@example.local"
[ -n "$(env_get AP_ADMIN_EMAIL)" ] || env_set AP_ADMIN_EMAIL "$ap_email"

say "  готовлю приглашение Telegram для maria@example.local"
invite_code="$(docker compose exec -T backend bench --site "$site" execute \
  "frappe.get_attr('rfa_access.api.ensure_invite')(user='maria@example.local')" 2>/dev/null \
  | tr -d '\r' | grep -E '^[A-Z2-9]{8,10}$' | tail -1 || true)"
if [ -n "$invite_code" ]; then
  env_set RFA_INVITE_CODE_MARIA "$invite_code"
  say "  приглашение готово: код в .env (RFA_INVITE_CODE_MARIA)"
else
  say "  предупреждение: не удалось подготовить приглашение"
fi

say "  собираю рабочий стол и отчёт"
docker compose exec -T backend bench --site "$site" execute \
  "frappe.get_attr('rfa_access.setup.desk.setup_desk')()" >/dev/null \
  || say "  предупреждение: не удалось собрать рабочий стол"

# Seed трекера применяется только отдельной командой после согласования текста.

say 'Жду API Activepieces, настраиваю учётную запись, переменные и флоу'
tg_base="${TELEGRAM_API_BASE:-$(env_get TELEGRAM_API_BASE)}"
tg_token="${TELEGRAM_BOT_TOKEN:-$(env_get TELEGRAM_BOT_TOKEN)}"
tg_secret="${TELEGRAM_WEBHOOK_SECRET:-$(env_get TELEGRAM_WEBHOOK_SECRET)}"
erp_base="$(env_get ERP_BASE_URL)"
ap_status=0
ap_output="$(
  AP_ADMIN_EMAIL="$ap_email" AP_ADMIN_PASSWORD="$(env_get AP_ADMIN_PASSWORD)" \
  TELEGRAM_API_BASE="${tg_base:-https://api.telegram.org}" TELEGRAM_BOT_TOKEN="$tg_token" \
  TELEGRAM_WEBHOOK_SECRET="$tg_secret" RFA_WEBHOOK_SECRET="$(env_get RFA_WEBHOOK_SECRET)" \
  ERP_BASE_URL="${erp_base:-http://frontend:8080}" ERP_API_KEY="$(env_get ERP_API_KEY)" \
  ERP_API_SECRET="$(env_get ERP_API_SECRET)" \
  docker compose exec -T -e AP_INTERNAL_URL=http://app \
    -e AP_ADMIN_EMAIL -e AP_ADMIN_PASSWORD -e TELEGRAM_API_BASE -e TELEGRAM_BOT_TOKEN \
    -e TELEGRAM_WEBHOOK_SECRET -e RFA_WEBHOOK_SECRET -e ERP_BASE_URL -e ERP_API_KEY -e ERP_API_SECRET \
    backend python /opt/rfa/ap_setup.py 2>&1
)" || ap_status=$?
mkdir -p logs
{
  printf '%s Activepieces: код настройки %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$ap_status"
  # Только сообщения Python фиксированного формата. Сырые ответы API не выводим.
  printf '%s\n' "$ap_output" | tr -d '\r' | awk '/^AP setup: /'
} | tee -a logs/bootstrap-activepieces.log
[ "$ap_status" -eq 0 ] || die 'Activepieces не настроен; см. logs/bootstrap-activepieces.log'
notify_id="$(printf '%s\n' "$ap_output" | sed -n 's/.*"notify_flow_id": "\([[:alnum:]]\{21\}\)".*/\1/p')"
dispatch_id="$(printf '%s\n' "$ap_output" | sed -n 's/.*"dispatch_flow_id": "\([[:alnum:]]\{21\}\)".*/\1/p')"
[ -n "$notify_id" ] && [ -n "$dispatch_id" ] || die 'не получены оба ID опубликованных флоу'

say '  флоу готовы, создаю webhook ERPNext'
RFA_WEBHOOK_SECRET="$(env_get RFA_WEBHOOK_SECRET)" \
  docker compose exec -T -e RFA_WEBHOOK_SECRET backend bench --site "$site" execute \
  "frappe.get_attr('rfa_access.setup.webhook.ensure_webhook')(secret=__import__('os').environ.get('RFA_WEBHOOK_SECRET'), url='http://app/api/v1/webhooks/$notify_id')" \
  >/dev/null || die 'не удалось настроить webhook ERPNext'
docker compose exec -T backend bench --site "$site" execute \
  "frappe.get_attr('rfa_access.setup.webhook.set_webhook_url')(url='http://app/api/v1/webhooks/$notify_id')" \
  >/dev/null || die 'не удалось сохранить URL вебхука в настройках ERPNext'

if [ -n "$tg_token" ]; then
  say "  регистрирую webhook Telegram"
  AP_ADMIN_EMAIL="$ap_email" AP_ADMIN_PASSWORD="$(env_get AP_ADMIN_PASSWORD)" \
    bash scripts/telegram-webhook.sh set "$dispatch_id" || die "не удалось настроить webhook Telegram"
else
  say "  TELEGRAM_BOT_TOKEN пуст: setWebhook пропущен"
fi

# --- итог ---------------------------------------------------------------------

say ""
say "Готово. Адреса:"
say "  ERPNext:      $ERP_ORIGIN"
say "  Activepieces: $AP_ORIGIN"
say ""
say "Секреты лежат в .env (в Git не попадает). Пароли не печатаются:"
say "  ERPNext:      Administrator, пароль в ADMIN_PASSWORD"
say "  Activepieces: $(env_get AP_ADMIN_EMAIL), пароль в AP_ADMIN_PASSWORD"
say ""
say "Сохраните .env отдельно от машины: без AP_ENCRYPTION_KEY подключения Activepieces"
say "не расшифровать даже из резервной копии базы."
say "Проверка здоровья: bash scripts/smoke.sh"
