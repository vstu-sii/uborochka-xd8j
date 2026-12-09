# Lab 5 Delivery — финальная проверка

Дата фиксации результатов: **2026-12-09 UTC**
Ветка: `lab5-delivery-testing`
Базовый commit исходного дерева: `34eba4fca23203d87e107f874d46a6a7c2131019`

Финальные docs/README/CI изменения проверялись в рабочем дереве поверх
указанного commit. Runtime-код и lockfiles этой задачей не менялись. Указанный
SHA — версия приложения для финальных локальных тестов, а не SHA будущего
финального documentation commit. Проверки GitHub Actions на PR и release tag
нужно оценивать отдельно после публикации.

## Локальные проверки

| Команда | Результат |
|---|---|
| `python --version` | `Python 3.14.2` |
| `python -m ruff check .` | Успешно |
| `python -m black --check .` | Успешно; 24 файла без изменений |
| `python -m pytest -q` | **52 passed**, 34 deprecation warnings от Starlette/FastAPI |
| `python -m pip check` | `No broken requirements found` |
| `docker build .` | Успешно |
| `docker build --no-cache --tag uborochka-lab5-final-check .` | Успешно; hash-locked production dependencies установлены заново на Python 3.14.2 |
| Docker image `python -m pip check` и app/provider imports | Успешно; `No broken requirements found`, imports OK |
| `git diff --check` | Успешно |
| Markdown relative-path links | 0 отсутствующих файлов (сканированы README и Markdown в `docs/`) |
| Tracked-file credential scan | Не найдено непустых GigaChat assignments или известных token patterns; `.env` не tracked |

Предыдущая независимая проверка чистого venv и установки hash-locked
requirements выполнена на commit `948d491ef6d2c99687641592496e81b21c4b0ac1`;
она записана в [release-check.md](./release-check.md). В финальном прогоне
использованы существующие lockfiles без их изменения.

## Docker Compose

Для исключения чтения локального `.env` конфигурации проверялись с
`--env-file /dev/null`. Каждая строка — успешный `docker compose config --quiet`:

| Конфигурация | Результат |
|---|---|
| `-f compose.yml` | OK |
| `-f compose.yml -f compose.staging.yml` | OK |
| `-f compose.yml -f monitoring/compose.monitoring.yml` | OK |
| `-f compose.yml -f monitoring/compose.monitoring.yml -f monitoring/compose.metrics-auth.yml` | OK |
| Monitoring + `tests/load/compose.codespaces.yml` | OK |
| Monitoring + `tests/load/compose.mock-gigachat.yml` | OK |
| Monitoring + оба test-only overrides | OK |

Это проверки конфигурации, не запуск всех этих стеков. Для metrics-auth файл
`monitoring/metrics_token` отсутствует (есть только example); поэтому этот
вариант проверен синтаксически и не запускался. Предыдущие интеграционные
запуски и их границы описаны в
[reliability.md](../../reliability.md) и
[release-check.md](./release-check.md).

## Релиз, ветки и секреты

- На момент проверки refs: `main` — `a04ff36ee4b60470a7df748bc7e554f993be7c43`,
  `lab4-delivery-infrastructure` — `15c886d932fb7f1ec7f065d2cce2d460f5b77beb`,
  `lab5-delivery-testing` — `34eba4fca23203d87e107f874d46a6a7c2131019`.
- Lab 4 ещё не в `main`; его PR #8 в `main` открыт и имеет состояние
  `MERGEABLE`. Lab 5 поэтому оформляется как stacked PR с base
  `lab4-delivery-infrastructure`.
- Тег `lab5-delivery-release` отсутствовал на локальных и origin refs перед
  публикацией. CI настроен на PR в `main` и `lab4-delivery-infrastructure`, а
  также на `lab5-*` tags. Production deploy workflow запускается только push в
  `main`; Git tag не запускает deployment.
- `GIGACHAT_AUTH_KEY` отсутствует в process environment и локальном `.env`.
  Реальный API smoke-test не запускался; моки не выдаются за реальные
  измерения. В `infrastructure-check.md` scanner находил только пустую строку
  `GIGACHAT_AUTH_KEY=`, не credential.
- Настоящий GitHub Actions status на PR и release tag не был доступен до их
  публикации. Он не выводится из локальных тестов; проверяется отдельно и
  сообщается как success, failure или pending по фактическому результату.

Предыдущие load, DB failure/recovery и Render результаты имеют отдельные SHA и
пределы применения; они не объединяются в один прогон. Сводка и общий DoD
приведены в [docs/lab5-delivery.md](../../lab5-delivery.md).
