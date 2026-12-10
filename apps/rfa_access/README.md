# Приложение rfa_access

Приложение Frappe/ERPNext для учёта заявок на доступ: DocType, права, серверные методы и привязки
пользователей к Telegram. Логика размещается здесь, а не в Server Script, чтобы код жил в репозитории.

Приложение ставится в сайт командой `bench --site <сайт> install-app rfa_access` и собирается в образ
`rfa/erpnext:<тег>` (см. `erpnext/Dockerfile` в корне репозитория).

## Состояние

Каркас: приложение создано штатной командой `bench new-app` (Frappe v16, `pyproject.toml`), модуль
`Access Request` пуст. DocType, права и серверные методы будут добавлены следующими шагами.

## Структура

```
rfa_access/
├── hooks.py             хуки приложения
├── modules.txt          список модулей (сейчас один: Access Request)
├── patches.txt          патчи, применяемые при migrate
├── access_request/      модуль для DocType
├── config/              настройки для переопределения в сайте
├── public/              статические файлы (пока пусто)
├── templates/           шаблоны страниц
├── tests/               тесты (запуск: bench --site <сайт> run-tests --app rfa_access)
└── www/                 веб-страницы
```

## Тесты

```bash
bench --site <сайт> run-tests --app rfa_access
```

## Лицензия

MIT, см. `license.txt`.
