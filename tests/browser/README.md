# Браузерные тесты согласования заявок

Отдельные зависимости для тестов: [Playwright v1.64.0](https://github.com/microsoft/playwright/releases/tag/v1.64.0), релиз от 7 октября 2026 года. Версия и её браузер закреплены через npm lockfile. Ни Playwright, ни Chromium не входят в compose или в образ приложения.

## Подготовка и запуск

Из корня репозитория в Bash (на Windows — Git Bash или WSL), с Docker Compose ≥ 2.20 и Node.js ≥ 20:

```bash
cache_dir="$PWD/.cache/browser-deps"
mkdir -p "$cache_dir"/{npm,chromium,tmp}
host_path() { (cd "$1" && pwd -W 2>/dev/null) || (cd "$1" && pwd); }
export npm_config_cache="$(host_path "$cache_dir/npm")"
export PLAYWRIGHT_BROWSERS_PATH="$(host_path "$cache_dir/chromium")"
export TMPDIR="$cache_dir/tmp"
export TEMP="$(host_path "$TMPDIR")"
export TMP="$TEMP"
npm --prefix tests/browser ci --no-audit --no-fund --ignore-scripts
node tests/browser/node_modules/@playwright/test/cli.js install chromium --only-shell
```

| Режим | Исходники | Проект Compose | Порты HTTP/ERP/AP |
| --- | --- | --- | --- |
| `clean` (основной) | Текущее рабочее дерево на момент копирования | `rfa-clean` | `29080/29443/29444` |
| `red` (диагностика) | Явно указанная Git-ревизия с тем же составом стека | `rfa-browser-red` | `19080/19443/19444` |

```bash
bash tests/browser/prepare-stand.sh clean
bash tests/browser/bootstrap-stand.sh clean
RFA_BROWSER_STAND=clean RFA_BROWSER_FRESH_WORKSPACE=1 RFA_BROWSER_SCREENSHOTS=1 \
  npm --prefix tests/browser test -- --grep 'viewer: стартовый Workspace'
RFA_BROWSER_STAND=clean RFA_BROWSER_SCREENSHOTS=1 npm --prefix tests/browser test
```

`prepare-stand.sh` создаёт `.cache/browser-clean/site/` или `.cache/browser-red/site/`. Он не перезаписывает копию и не подключает существующие ресурсы Compose. `bootstrap-stand.sh` проверяет маркер, параметры и конфигурацию копии, включая образ ERPNext, порты, сети, тома и bind-пути. На `clean` после штатного bootstrap загружается синтетический набор `tracker-seed.sample.json`. Пароли берутся только из сгенерированного `.env` тестовой копии. Telegram отключён.

Результаты и опциональные скриншоты сохраняются в `playwright-results/` и `screenshots/` внутри `.cache/browser-clean/` или `.cache/browser-red/`. Запись трасс и видео отключена.

На `clean` проверяются доступность полей `employee`, `valid_until` и кнопки `Save` в новой форме. Сквозной сценарий проверяет вход в независимых браузерных сессиях, создание и список собственных заявок `ivan`, серверный отказ согласовать свою заявку, решение назначенной `maria` и чтение без Add/Edit под `viewer`. Для `viewer` проверяются стартовый Workspace с четырьмя карточками и графиком, переход в отчёт и отсутствие «Новая заявка». Прогон `RFA_BROWSER_FRESH_WORKSPACE=1` выполняют до первой заявки: он требует четыре нулевые карточки и пустой график без ошибки. Повторный сквозной прогон создаёт ещё одну синтетическую заявку; удаление данных не требуется.

Проверка счётчиков синтетических данных и `smoke` до и после повторного bootstrap:

```bash
bash tests/browser/bootstrap-stand.sh clean --check &&
  bash tests/browser/bootstrap-stand.sh clean &&
  bash tests/browser/bootstrap-stand.sh clean --check
```

## Дополнительная диагностика `red`

Если есть совместимая Git-ревизия, на которой новая форма открывается, но поля и `Save` недоступны `ivan` и `maria`, укажите её в первом вызове вместо `<ревизия>`:

```bash
bash tests/browser/prepare-stand.sh red '<ревизия>'
bash tests/browser/bootstrap-stand.sh red
RFA_BROWSER_STAND=red RFA_BROWSER_SCREENSHOTS=1 npm --prefix tests/browser test
```

В этом режиме ожидаются два падения проверок новой формы. Контрольные проверки должны пройти: у Administrator и временного именованного System Manager доступны оба поля и `Save`, а REST create из отдельной сессии `ivan` возвращает HTTP 200.

Чтобы остановить только нужный тестовый стенд без удаления томов, запустите `bash tests/browser/bootstrap-stand.sh clean --stop` или `bash tests/browser/bootstrap-stand.sh red --stop`.
