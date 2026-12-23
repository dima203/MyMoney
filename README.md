# MyMoney — учёт доходов и расходов

Домашняя бухгалтерия MySpace: счета, операции, план, категории, бюджеты и аналитика.
Единый источник истины — бэкенд [`MySpaceServer`](https://github.com/dima203/MySpaceServer)
(REST `/api/v1/`, JWT, sync API).

Актуальное поколение клиента — Flutter/Dart (v3): мобильное приложение
`mobile/apps/mymoney` и веб-модуль `/money` в `mobile/apps/web_shell`. Flet-клиент в этом
репозитории — предыдущее поколение (legacy): в нём реализованы более широкие сценарии,
новые клиентские функции пишутся только во Flutter/web.

## Возможности

**Flutter / web v3 (`mobile/apps/mymoney`, `/money`):**

- счета: создание, редактирование, удаление, группа, тип, валюта, накопительный признак, балансы;
- операции: доход, расход, перевод между счетами, список и итоги периода, скрытие технических
  OKX-операций с переключателем;
- план: повторяющиеся/будущие операции, создание/правка/удаление;
- категории: пользовательский словарь, вид, цвет, архив;
- аналитика: расширенный экран из 6 блоков (2.272);
- local-first: локальный профиль без обязательного входа, Drift/SQLite, outbox и sync API,
  конфликт-центр, настройки аккаунта/синхронизации.

**Flet legacy (`MyMoney/`):**

- счета и операции с переводами, плановые операции, «бюджеты» (конверты месяца, цели
  накоплений, шаблоны), категории, аналитика с PDF-отчётом;
- фильтры/поиск операций, CSV экспорт/импорт, массовая разметка OKX-категорий, связывание
  переводов, кросс-планы из задач/событий;
- офлайн-кэш JSON и очередь `PendingStore` с remap временных PK;
- общие настройки (профиль, базовая валюта, тема/акцент), палитра `Ctrl+K`, уведомления.

Часть разделов Flet ещё не перенесена во Flutter/web (бюджеты, фильтры/CSV, «Провести» план,
кросс-планы, общие настройки и др.) — актуальная матрица и задачи:
[`docs/agent/web-parity.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/web-parity.md).

## Стек

- **v3:** Flutter 3.22.0 / Dart 3.4.0, пакеты `myspace_core`, `myspace_api`, `myspace_data`,
  `myspace_auth`, `myspace_platform`, `myspace_ui` из `mobile/packages/`; Drift/SQLite, sync API.
- **Legacy Flet:** Python 3.12, Flet 1.0.3, flet-charts 1.0.3, fpdf2, httpx, pydantic-settings,
  общая библиотека `MySpaceShared` (editable из корня монорепо).
- **Бэкенд:** Django/DRF (`/api/v1/accounts/`, `/transactions/`, `/categories/`, `/envelopes/`,
  `/goals/`, `/budget-templates/`, `/sync/*`, `/interactions/*`).

## Запуск и проверки

Окружение v3 и Flet — единое: см.
[`docs/agent/commands.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/commands.md).

```bash
# Flutter/web v3 (из mobile/)
dart pub get
dart run melos bootstrap
dart run tool/check.dart analyze
dart run tool/check.dart test

cd apps/mymoney
flutter pub get
flutter run
flutter build apk --debug
```

```bash
# Legacy Flet (из каталога MyMoney; используется корневой .venv монорепо)
..\.venv\Scripts\python.exe main.py
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\ruff.exe check . && ..\.venv\Scripts\ruff.exe format --check .
```

Настройки legacy-клиента читаются из `MyMoney/.env` (шаблон — `.env.example`), общий JWT-стор —
`~/.myspace/tokens.json`. Тесты legacy-клиента — в `test/`; актуальные счётчики — в
[`docs/agent/testing.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/testing.md).

## Структура

```
MyMoney/
├── main.py                  # точка входа Flet
├── core/                    # домен: счета, транзакции, деньги, бюджеты, цели, конверты
├── database/                # offline-слой и очереди
├── dataview/                # представления данных (legacy dataview-слой)
├── application/             # Flet UI: экраны, компоненты, planned/undo, аналитика
├── auth/                    # Google OAuth
├── test/                    # pytest
└── tools/                   # скриншоты/манифест
```

## Документация

- Продуктовый бриф: [`docs/apps/MyMoney.md`](https://github.com/dima203/MySpace/blob/main/docs/apps/MyMoney.md)
- Flutter-приложение: [`mobile/apps/mymoney/README.md`](https://github.com/dima203/MySpace/blob/main/mobile/apps/mymoney/README.md)
- Правила Flutter-монорепо: [`docs/agent/flutter.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/flutter.md)
- Веб-шелл: [`docs/agent/web-shell.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/web-shell.md)
- Offline-first: [`docs/agent/offline.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/offline.md)
- REST API и контракт: [`docs/agent/server-api.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/server-api.md)
- Паритет с Flet: [`docs/agent/web-parity.md`](https://github.com/dima203/MySpace/blob/main/docs/agent/web-parity.md)
