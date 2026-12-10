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

Публичный TLS завершает внешний HTTPS-шлюз. Он передаёт запросы с исходным `Host`
по закрытому HTTP на Caddy. Caddy принудительно выставляет `X-Forwarded-Proto: https`:
только `/api/v1/webhooks/*` обслуживает Activepieces, все остальные пути — ERPNext.
Для шлюзового порта по умолчанию используется loopback. Если шлюз подключается
извне и порт публикуется на всех интерфейсах ВМ, ограничьте доступ к нему на
уровне сети или хоста: напрямую обращаться к нему должен только шлюз.

Интерфейс Activepieces не публикуется через шлюз. Для него (и для отдельного
административного входа ERPNext) Caddy использует внутренний TLS на loopback-портах
ВМ. Подключайтесь через SSH-переадресацию и доверяйте корневому сертификату Caddy
в клиенте, который используется для туннеля. MariaDB, PostgreSQL и Redis доступны
только в сети Compose.

## Настройка и запуск

```bash
test -e .env || cp .env.example .env
```

Заполните параметры по шаблону. Не заменяйте рабочий `.env` при обновлении.

| Назначение | Имена |
|---|---|
| ERPNext | `ERP_ORIGIN` — публичный HTTPS-origin без пути; `ERPNEXT_SITE_NAME` — внутреннее имя сайта; `RFA_TIMEZONE` — часовой пояс |
| Закрытый вход от шлюза | `PROXY_BIND_ADDRESS`, `PROXY_HTTP_PORT` |
| TLS за SSH | `ERP_TUNNEL_HTTPS_PORT`, `AP_TUNNEL_HTTPS_PORT` — порты на loopback ВМ |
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

Первый запуск с загрузкой образов и созданием сайта обычно занимает **25–30 минут**;
на медленной сети может занять больше. `bootstrap` использует `ERP_ORIGIN` для
`host_name` сайта, а не адрес SSH-туннеля. Пароли берутся из `.env`. Проверьте
внешний вход с компьютера клиента, задав `ERP_ORIGIN` тем же адресом, что на ВМ:

```bash
bash scripts/check-public.sh "$ERP_ORIGIN"
```

Ожидаются действительный TLS-сертификат, доступный API ERPNext, отклонение
вебхука без секрета и отсутствие публичного интерфейса Activepieces. Корневой
сертификат внутреннего TLS нужен только для адресов SSH-туннелей. Чтобы получить
его, выполните на ВМ и передайте клиенту только этот сертификат по доверенному каналу:

```bash
mkdir -p caddy/certs
MSYS_NO_PATHCONV=1 docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt caddy/certs/local-root.crt
```

## Структура

| Путь | Содержимое |
|---|---|
| `docker-compose.yml`, `profiles/gateway.yaml` | Компоновка стека и публикация портов Caddy |
| `erpnext/` | Compose ERPNext и сборка образа с приложением |
| `activepieces/`, `caddy/` | Автоматизация и маршрутизация от шлюза и SSH-туннелей |
| `apps/rfa_access/` | Заявки, роли, серверное решение, история и отчёт |
| `flows/` | Два флоу: уведомление о заявке, команды и решения Telegram |
| `scripts/` | Запуск, диагностика и обслуживающие команды |
| `apps/rfa_access/rfa_access/tests/` | Серверные тесты приложения для отдельного сайта |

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
вебхуков и заголовки могут содержать секреты.
