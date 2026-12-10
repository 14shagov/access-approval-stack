# Стенд согласования заявок на доступ

ERPNext хранит заявки, решения и историю. Activepieces получает события и отправляет
уведомления, а Caddy служит единой точкой входа. Решение по заявке и проверка прав
выполняются на сервере ERPNext.

## Требования

- Docker Engine и Docker Compose **≥ 2.20**.
- Bash и curl. На Windows используйте Git Bash или WSL.
- Для `check-public`: curl **≥ 7.88** с поддержкой `%{certs}` и OpenSSL.
- Для ВМ: Ubuntu 24.04 (x86_64), от 6 ГиБ RAM и от 25 ГиБ свободного места для
  образов и данных; для запуска в фоновом сеансе — `tmux`. Сетевые зависимости
  и доступ к Docker проверяет `scripts/preflight.sh`.

## Размещение и HTTPS

`STACK_MODE` выбирает размещение независимо от `TLS_MODE`:

- `local` — по умолчанию; порты доступны только на loopback.
- `vm` — нужны `ERP_HOST` и `AP_HOST` без схемы, порта и пути. Для двух имён
  можно использовать один HTTPS-порт; для одного имени нужны разные `ERP_PORT`
  и `AP_PORT`. `ERPNEXT_SITE_NAME` — внутреннее имя сайта, не публичный адрес.

| `TLS_MODE` | Подключение | Настройки и условия |
|---|---|---|
| `internal` | TLS завершает Caddy с собственным CA | Для строгой проверки TLS клиенту нужен корневой сертификат этого CA |
| `acme` | TLS завершает Caddy с Let's Encrypt | Публичный DNS, доступ к Caddy на 80/443, хотя бы один HTTPS-адрес на 443; переменные `ACME_EMAIL` и `ACME_CA` (сначала staging, затем production) |
| `proxy` | TLS завершает отдельный HTTPS-шлюз | Закрытый HTTP от шлюза до Caddy; `PROXY_BIND_ADDRESS`, `PROXY_HTTP_PORT`, `PROXY_TRUSTED_CIDR`. Шлюз сохраняет исходный `Host` с нестандартным портом и передаёт `X-Forwarded-Proto: https` |

Не публикуйте внутренний порт режима `proxy` для клиентов. MariaDB, PostgreSQL и
Redis доступны только в сети Compose.

## Настройка и запуск

```bash
test -e .env || cp .env.example .env
```

Заполните параметры нужного режима по шаблону. Для локального запуска достаточно
настроек по умолчанию. Помимо адресов и TLS, основные переменные:

| Назначение | Имена |
|---|---|
| Сайт ERPNext и локальные порты | `ERPNEXT_SITE_NAME`, `RFA_TIMEZONE`, `LOCAL_HTTP_PORT`, `LOCAL_HTTPS_PORT`, `LOCAL_AP_HTTPS_PORT` |
| База и администратор ERPNext | `DB_PASSWORD`, `ADMIN_PASSWORD` |
| Activepieces | `AP_ADMIN_EMAIL`, `AP_ADMIN_PASSWORD`, `AP_POSTGRES_PASSWORD`, `AP_ENCRYPTION_KEY`, `AP_JWT_SECRET` |
| Интеграция | `ERP_API_KEY`, `ERP_API_SECRET`, `RFA_WEBHOOK_SECRET`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_WEBHOOK_BASE_URL` |

Пустые пароли и ключи стенда заполняет `bootstrap`. При пустом `TELEGRAM_BOT_TOKEN`
он пропускает только регистрацию вебхука Telegram. Для повторной настройки
запустите `bootstrap` с тем же `.env`: он использует существующий сайт, пароли
и учётную запись и обновляет конфигурацию интеграции.

На ВМ сначала создайте сеанс `tmux new-session -s deploy`. Выполните в нём:

```bash
bash scripts/preflight.sh && bash scripts/bootstrap.sh && bash scripts/smoke.sh
```

В режиме `local` запускайте `bootstrap.sh` и `smoke.sh` без `preflight.sh`.
Первый запуск с загрузкой образов и созданием сайта обычно занимает **25–30 минут**;
на медленной сети может занять больше. В конце `bootstrap` показывает оба адреса
и логины. Пароли берутся из `.env`. Ещё раз проверьте внешний вход с компьютера
клиента, указав два HTTPS-адреса:

```bash
bash scripts/check-public.sh "$ERP_HTTPS_URL" "$AP_HTTPS_URL"
```

Задайте `ERP_HTTPS_URL` и `AP_HTTPS_URL` адресами из вывода `bootstrap`, без пути и
без параметров запроса. Для `internal` скопируйте корневой сертификат с хоста стека:

```bash
mkdir -p caddy/certs
MSYS_NO_PATHCONV=1 docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt caddy/certs/local-root.crt
```

Передайте клиенту только этот сертификат по доверенному каналу. На клиенте укажите
путь к нему через `CURL_CA_BUNDLE` при запуске `check-public`, который проверяет
сертификат и доступность API обоих сервисов.

## Структура

| Путь | Содержимое |
|---|---|
| `docker-compose.yml`, `profiles/` | Компоновка стека, профили размещения и TLS |
| `erpnext/` | Compose ERPNext и сборка образа с приложением |
| `activepieces/`, `caddy/` | Автоматизация и входной HTTPS-маршрутизатор |
| `apps/rfa_access/` | Заявки, роли, серверное решение, история и отчёт |
| `flows/` | Два флоу: уведомление о заявке, команды и решения Telegram |
| `scripts/`, `tests/` | Запуск, диагностика, резервное копирование и тесты |

Компоненты закреплены по версиям: [frappe_docker v4.3.0](https://github.com/frappe/frappe_docker/tree/v4.3.0),
ERPNext v16.60.0, [Activepieces 0.93.0](https://github.com/activepieces/activepieces/tree/0.93.0)
и Caddy 2.11.9. Остальные версии указаны в Compose-файлах.

## Эксплуатация

- `docker compose config -q` проверяет конфигурацию без запуска; `docker compose ps`
  показывает состояние, `docker compose logs caddy` — журналы входной точки.
- `docker compose stop` останавливает сервисы без удаления томов.
- `bash scripts/backup.sh` сохраняет дампы ERPNext и Activepieces с контрольными
  суммами. Сохраните исходный `.env` отдельно от архива и ограничьте доступ к обоим:
  без `AP_ENCRYPTION_KEY` Activepieces не расшифрует подключения из дампа базы.
- `bash scripts/reset-demo.sh` показывает счётчики без изменений. Режим `--confirm`
  удаляет демонстрационные заявки и связанные записи; нужен простой сервиса и
  свежая резервная копия, которую создаёт скрипт перед удалением.

Не помещайте секреты в Git и журналы. Доступ к редактору, версиям и журналам
запусков Activepieces предоставляйте только доверенным операторам: входные поля
вебхуков и заголовки могут содержать секреты. [Сценарии браузерных тестов](tests/browser/README.md)
запускаются на отдельном Compose-проекте.
