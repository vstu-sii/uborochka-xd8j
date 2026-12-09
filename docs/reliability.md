# Reliability и доступность

## Область и версия

Проверены публичные read-only GET endpoints Render и изолированное Compose
окружение текущей ветки. Production `POST`, production PostgreSQL и платные
вызовы GigaChat не использовались.

- Проверенный commit приложения и тестового образа:
  `591093eaba8224519f02f996799da6b7c986683f`.
- Ветка: `lab5-delivery-testing`.
- Дата наблюдений: **2026-12-09 UTC**.
- Codespaces: Python 3.14.2, Linux amd64, 2 логических CPU, Docker Engine
  29.8.0-1.

Предыдущие результаты относятся к другим версиям и не подменяют проверку
текущего commit:

| Артефакт | Commit приложения | Что доказывает |
|---|---|---|
| [Load test](./load-testing.md) | `75455b0cd84a7986659b787ae99b2a977fc6c650` | Полная матрица: Pillow соблюдал p95 SLO до 25 пользователей; 50 пользователей превысили его. Mock 50 мс соблюдал SLO до 10; 25 превысили. Это не capacity текущего commit. |
| [Failure scenarios](./failure-scenarios.md) | `9727563b1d5d80e84688ef0ffcf9a64fa60acf9d` | Изолированный PostgreSQL outage/recovery и контролируемые ошибки провайдера. |
| [Release check](./evidence/lab5/release-check.md) | `948d491ef6d2c99687641592496e81b21c4b0ac1` | Lock install, 48 тестов, Docker build и короткие load smokes. |
| Эта проверка | `591093eaba8224519f02f996799da6b7c986683f` | 10-минутная выборка Render и повторный локальный smoke API/БД/мониторинга. |

## Render: безопасные GET и uptime-выборка

Первоначально запрошены только `/`, `/health`, `/live` и `/openapi.json`.
Production `/health` вернул HTTP 200, но не раскрыл deployed commit; `/live`
вернул HTTP 404, хотя текущая Lab 5 версия реализует этот endpoint. OpenAPI
показал версию `0.1.0`, что также не идентифицирует Git SHA. Поэтому нельзя
утверждать, что Render обслуживал проверенный commit.

Первый запрос к `/` занял 13.33 с; следующие GET в той же серии заняли
193–206 мс. Это может быть задержка пробуждения Render, но по одной серии
нельзя доказать cold start. Эти четыре начальных запроса не включены в uptime
выборку.

Для наблюдения использован стандартнобиблиотечный
[`scripts/check_uptime.py`](../scripts/check_uptime.py): `GET /health` каждые
30 секунд, timeout каждого запроса 10 секунд, запрошенная длительность
10 минут. Проверка считалась доступной только при HTTP 2xx. Не выполнялись
POST, `/metrics`, запросы к модели или нагрузочное воздействие.

| Длительность | Проверки | HTTP 2xx | Ошибки | Выборочная доступность | Средняя latency | p50 | p95 | p99 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 600.215 с | 21 | 21 | 0 | 100% | 255.781 мс | 218.235 мс | 512.770 мс | 534.697 мс |

Это доля успешных ответов в **21 выборочном запросе за 10 минут**, а не 100%
uptime за длительный период и не SLA. Не найден исторический production uptime ряд или доступный
production Prometheus источник. Переносить эти цифры на сутки/месяц нельзя.
Сырые измерения и параметры сохранены в
[uptime.csv](./evidence/lab5/reliability/uptime.csv) и
[uptime.summary.json](./evidence/lab5/reliability/uptime.summary.json);
первоначальные GET — в
[production-endpoints.json](./evidence/lab5/reliability/production-endpoints.json).

## Текущая версия в изолированном Compose

Использован новый Compose project `lab5reliability` с собственными
PostgreSQL/monitoring volumes. `.env` не читался (`--env-file /dev/null`),
production DB не подключалась. Из-за известного ограничения TCP bridge в
Codespaces применён только тестовый
[`tests/load/compose.codespaces.yml`](../tests/load/compose.codespaces.yml)
с host-gateway; production Compose и сеть не изменялись.

Миграции `0001_init.sql`, `0002_prototype_inspections.sql`,
`0003_usage_limits.sql` завершились с кодом 0. Повторный запуск мигратора
повторно выполнил идемпотентные SQL с `already exists, skipping`; PostgreSQL
оставалась ready. FastAPI стал healthy. Для теста лимита задано
`LOAD_DAILY_REQUEST_LIMIT=5`.

| Проверка | Результат на текущем commit |
|---|---|
| `GET /health` | HTTP 200, БД healthy |
| `GET /live` | HTTP 200 |
| `GET /metrics` | HTTP 200; доступны HTTP, model, token, limit и guard metric families |
| Pillow fallback | Синтетический PNG, 5 HTTP 200 через `baseline-heuristic-v1`, затем ожидаемый HTTP 429 на шестом запросе |
| PostgreSQL | `pg_isready` принимает соединения; сохранена 21 запись assessment, 5 рядов daily usage |
| Mock primary | 16 HTTP 200 через тестовый `gigachat / GigaChat-2-Max`, 2 ожидаемых HTTP 429; unexpected errors — 0 |

Mock использовал искусственную блокирующую задержку **50 мс** и возвращал
**37 синтетических tokens** на вызов. Это проверяет код instrumentation и
путь primary provider, а не производительность GigaChat-2-Max. Секреты и
реальный GigaChat API не использовались.

Короткий профиль из пяти последовательных запросов mock: 5/5 успешны, RPS
2.36, p50 109.4 мс, p95/p99 204.1 мс. Дополнительно выполнен один успешный
mock request и два сценария лимита (каждый: 5 HTTP 200, затем HTTP 429). Эти
малые smoke-выборки не являются повтором capacity-матрицы из
[`docs/load-testing.md`](./load-testing.md).

## Метрики, логи, трейсы, дашборд и alert rules

Поднялись app, PostgreSQL, Prometheus, Grafana, Loki, Tempo и Alloy; мигратор
завершился с кодом 0. Проверены реальные данные, а не только синтаксис
`docker compose config`:

- Prometheus health — HTTP 200, target `uborochka` — `up`; фактические серии
  включали 16 вызовов `gigachat / GigaChat-2-Max`, 592 mock tokens, 2 limit
  triggers и 2 HTTP 429. p95 `POST /inspection` из короткого смешанного smoke
  был около 242 мс; это не нагрузочная оценка.
- Loki вернул 21 структурированное `inspection_completed` событие: 5 baseline
  и 16 mock provider. Сырые строки с тестовыми идентификаторами в evidence не
  сохранялись.
- Tempo принял spans по OTLP gRPC. TraceQL поиск `llm.call` и точный запрос
  панели `{ resource.service.name="uborochka-api" }` вернули результаты через
  Tempo datasource proxy Grafana. Всего в счётчике Tempo на момент снимка было
  1 160 принятых spans; это счётчик всего тестового запуска, не только этих
  inspection запросов.
- Grafana health — HTTP 200, версия 11.3.1; автоматически загружен dashboard
  `uborochka-production` с 9 панелями. Prometheus и Loki datasource health
  проверки — HTTP 200.
- Alert rules `Аномальный расход токенов` и `Сработали лимиты пользователя`
  наблюдались в состоянии **Firing/Alerting** после mock traffic и повторных
  событий лимита. Это проверка состояния правил; доставка внешних уведомлений
  не заявляется.

У Tempo datasource общий Grafana `CheckHealth` endpoint отвечает 404
`Method not implemented`; это не означает недоступность Tempo: его buildinfo
и поиск через фактический datasource proxy Grafana вернули HTTP 200. Ручной
вызов generic Grafana `/api/ds/query` с `queryType=traceql` вернул 500
`unsupported query type`; дашборд использует frontend Tempo search через
`/api/search`, и именно этот маршрут проверен успешно. Ошибка generic API
вызвана неиспользуемым для этой панели интерфейсом; конфигурация dashboard не
менялась.

При запуске был один `DEADLINE_EXCEEDED` при первоначальной отправке OTLP
batch. Затем Tempo принял spans, Grafana proxy вернул traces, и повторных
ошибок экспорта в проверенных логах не обнаружено. Это отмечено как transient
startup warning, а не скрыто; в этой задаче compose startup ordering не
менялся.

Детали ответов, версий сервисов, Prometheus queries, datasource и alert state
сохранены в
[observability-smoke.json](./evidence/lab5/reliability/observability-smoke.json)
и [alert-evaluation.json](./evidence/lab5/reliability/alert-evaluation.json).
Результаты mock runner — в [mock-gigachat/](./evidence/lab5/reliability/mock-gigachat/)
и [mock-token-increase/](./evidence/lab5/reliability/mock-token-increase/).

## Воспроизведение

Production GET-only выборка:

```bash
python scripts/check_uptime.py \
  --url https://uborochka-xd8j.onrender.com/health \
  --duration-seconds 600 \
  --interval-seconds 30 \
  --timeout-seconds 10 \
  --output docs/evidence/lab5/reliability/uptime.csv
```

Локальный smoke (собственные project-scoped volumes; команда не обращается к
production):

```bash
LOAD_DAILY_REQUEST_LIMIT=5 docker compose --env-file /dev/null \
  -p lab5reliability \
  -f compose.yml \
  -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml \
  up -d --build

API_BASE_URL=http://127.0.0.1:8000 \
MAID_ID=reliability-baseline-user \
python scripts/simulate_anomaly.py
```

Mock-вариант добавляет `-f tests/load/compose.mock-gigachat.yml` к тем же
Compose параметрам. Он не должен запускаться с `GIGACHAT_AUTH_KEY`; mock
launcher завершится ошибкой, если credential передан. После проверки удалены
только ресурсы проекта `lab5reliability`:

```bash
docker compose --env-file /dev/null -p lab5reliability \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml \
  -f tests/load/compose.mock-gigachat.yml down -v
```

## Итоги и ограничения

- За короткое production-наблюдение отказов `/health` не было, но текущая
  версия production не идентифицирована и `/live` там отсутствовал. Это
  требует проверки фактической конфигурации Render перед релизом; production
  не изменялся.
- Текущий test commit прошёл короткий функциональный и observability smoke.
  Полную нагрузочную или отказоустойчивую матрицу на `591093e...` эта задача
  не повторяла. Старые измерения относятся к явно указанным SHA.
- Результаты локальной latency зависят от Codespaces host-gateway маршрута,
  shared host и тестового mock; они не переносятся автоматически на Docker
  bridge, Render или реальный GigaChat.
- Короткая выборка не устанавливает длительный uptime/SLA; production alerts,
  production logs/traces, реальные уведомления и реальное поведение
  GigaChat-2-Max не проверялись.
- Скриншоты Grafana не создавались.
