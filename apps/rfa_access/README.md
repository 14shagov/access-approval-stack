# Приложение rfa_access

Приложение Frappe/ERPNext для учёта заявок на доступ: DocType, права, серверные методы и привязки
пользователей к Telegram. Логика размещается здесь, а не в Server Script, чтобы код жил в репозитории.

Приложение ставится в сайт командой `bench --site <сайт> install-app rfa_access` и собирается в образ
`rfa/erpnext:<тег>` (см. `erpnext/Dockerfile` в корне репозитория).

## Структура

```
rfa_access/
├── hooks.py             хуки приложения
├── modules.txt          список модулей (сейчас один: Access Request)
├── patches.txt          патчи, применяемые при migrate
├── api.py               серверные методы Desk и интеграции
├── access_request/      DocType, права, решение, Telegram, отчёт
├── public/              статические файлы Desk
├── setup/               роли, демонстрационные данные, Workspace и Webhook
└── tests/               серверные тесты приложения
```

## Тесты

```bash
bench --site <сайт> run-tests --app rfa_access
```

Тесты создают и удаляют тестовые записи; запускайте только на отдельном сайте,
не на рабочей базе.

## Лицензия

MIT, см. `license.txt`.
