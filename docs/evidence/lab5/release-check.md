# Lab 5 Delivery — release/lockfile check

Дата проверки: **2026-12-09 UTC**  
Проверяемый commit приложения: `948d491ef6d2c99687641592496e81b21c4b0ac1`  
Ветка: `lab5-delivery-testing`

## Зависимости и инструменты

- Исходная проверенная среда: Python 3.14.2, pip 26.2.1.
- Сгенерированы [`requirements.txt`](../../../requirements.txt) и
  [`requirements-dev.txt`](../../../requirements-dev.txt) через pip-tools
  7.7.0 с `--generate-hashes`.
- Direct inputs: `requirements.in` и `requirements-dev.in`; production/dev
  locks содержат соответственно 49 и 57 закреплённых пакетов. Версии
  production-графа совпадают между lock-файлами.
- Чистая установка: новое venv Python 3.14.2, команда
  `python -m pip install --require-hashes -r requirements-dev.txt` завершилась
  успешно; `pip check` сообщил `No broken requirements found`.
- GigaChat: `gigachat==0.2.4` установлен в чистом venv и в Docker без смены
  версии; импорты `fastapi`, `gigachat`, `PIL`, `psycopg`, `prometheus_client`
  и OpenTelemetry прошли.
- Не создавались значения секретов; файл `.env` не добавлялся в Git.

## Фактически выполненные проверки

| Команда / сценарий | Результат |
|---|---|
| `python --version` | Python 3.14.2 |
| `python -m ruff check .` | Успешно |
| `python -m black --check .` | Успешно; 22 файла без изменений |
| `python -m pytest -q` | **48 passed**, 34 предупреждения deprecation от Starlette/FastAPI |
| `python -m pip check` | `No broken requirements found` |
| `docker build --pull --no-cache --tag uborochka-lab5:release-check .` | Успешно, Python 3.14.2 runtime, production lock установлен с hash check |
| `docker run ... python -m pip check` на собранном образе | `No broken requirements found` |
| Импорты приложений внутри собранного Docker image | Успешно |
| Compose base, staging, monitoring, metrics-auth | Все `config` завершились успешно |
| `tests/load/compose.codespaces.yml`, `compose.mock-gigachat.yml`, совместное подключение | Все `config` завершились успешно |
| Реальный Compose smoke с Pillow | Успешно; подробности ниже |
| Реальный Compose smoke с mock GigaChat | Успешно; подробности ниже |

Команды Compose запускались с `--env-file /dev/null`, чтобы не читать локальные
значения `.env`. Синтаксические проверки конфигураций не считаются фактическим
запуском всех вариантов. При двух нагрузочных smoke запусках миграции прошли,
API и отдельная PostgreSQL работали; созданные проекты и их volumes удалены.

## Load-runner smoke

Оба прогона использовали текущий test-only host-gateway override из-за
известного ограничения bridge TCP в Codespaces. Нагрузка ограничена одним
пользователем и количеством запросов; это проверка сценария и воспроизводимой
сборки, не повтор полноценного capacity-теста из
[`docs/load-testing.md`](../../load-testing.md).

| Сценарий | Запросы | HTTP 200 | Ошибки / 429 / 5xx | RPS | p50 | p95 / p99 | Провайдер |
|---|---:|---:|---:|---:|---:|---:|---|
| Pillow fallback | 15 за 3.43 с | 15 | 0 / 0 / 0 | 4.37 | 108.5 мс | 228.9 / 228.9 мс | `baseline`, `baseline-heuristic-v1` |
| Mock GigaChat | 10 за 2.63 с | 10 | 0 / 0 / 0 | 3.81 | 117.6 мс | 466.4 / 466.4 мс | `gigachat`, `GigaChat-2-Max` |

Mock имитировал задержку 50 мс, заданную `tests/load/compose.mock-gigachat.yml`.
Этот результат **не является** измерением GigaChat-2-Max. Реальные обращения к
провайдеру не выполнялись. Среда: Linux amd64, Python 3.14.2, 2 логических CPU.

## Образы и релизный тег

Dockerfile использует `python:3.14.2-slim-bookworm` с manifest-index digest;
Compose закрепляет PostgreSQL `16.15-alpine`, Prometheus `2.55.1`, Grafana
`11.3.1`, Loki `3.2.1`, Tempo `2.6.1` и Alloy `1.5.1` по версиям и digest.
Подробные digest и команды генерации находятся в
[`docs/release.md`](../../release.md).

После `git fetch --tags` список тегов был пуст. Официальное задание требует
релизный Git tag и lockfiles, но не фиксирует имя. Планируемое имя согласно
предпочтению задачи — `lab5-delivery-release`. Проверка YAML подтвердила, что
существующие workflows не имеют tag-trigger; тег намеренно не создавался и не
публиковался. PR, merge и production deployment не выполнялись.

## Ограничения

- GigaChat SDK и fallback проверены без production key; изменения внешней
  модели за алиасом `GigaChat-2-Max` не контролируются приложением.
- Docker/build и lock установка проверены на Linux amd64; ARM и прочие ОС
  отдельно не проверялись, хотя использованы multi-platform manifest digests.
- Staging и опциональный metrics-auth overrides прошли только `docker compose
  config`; в этой задаче они фактически не поднимались.
- GitHub Actions workflows проверены статически, но не запускались на
  `main`; production и Render не затрагивались.
- Смоук-тесты короче полноценного нагрузочного прогона и не меняют ранее
  сохранённые результаты Lab 5.
