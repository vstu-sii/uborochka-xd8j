# Lab 5 Delivery — infrastructure check

Дата проверки: 2026-12-09
Проверяемый commit приложения: `f3bdc93364e367610eb5f9187ecd40032bb114c0`
Ветка: `lab5-delivery-testing`

## Окружение и границы проверки

- Python: 3.14.2; Docker Engine: 29.8.0-1; Docker Compose: v5.5.1.
- Созданы отдельные Compose-проекты `lab5monitor` и `lab5staging`; их
  контейнеры, сети и тестовые volumes удалены после проверки.
- Production PostgreSQL не использовался. Базы и данные создавались только
  в новых локальных тестовых volumes.
- Локальный `.env` не читался. Для тестовых контейнеров
  `GIGACHAT_AUTH_KEY` был явно переопределён пустым значением; это проверено
  без вывода значения переменной. Платных запросов к GigaChat не было.
- Временные Compose overrides и тестовые конфиги host-gateway удалены; в Git
  они не добавлены.

## Конфигурация и сборка

Успешно проверены синтаксис Compose (вывод перенаправлялся, чтобы не раскрыть
локальные значения env) и сборка образа:

```text
docker compose -p lab5check-local -f compose.yml config                 OK
docker compose -p lab5check-staging -f compose.yml -f compose.staging.yml config  OK
docker compose -p lab5check-monitoring -f compose.yml -f monitoring/compose.monitoring.yml config  OK
docker build .                                                          exit 0
```

Проверены файлы CI, deploy и rollback workflows, `scripts/rollback.sh`,
Dockerfile, основные и staging Compose-файлы, миграции, Prometheus, Grafana,
Loki, Tempo, Alloy, dashboard, datasources, alerts, limits, guards и
документация Lab 4. Статическая проверка не заменяет выполнение GitHub
Actions, реальный Render deploy или rollback.

## Фактический запуск

### Обычная Docker bridge-сеть

Первый запуск monitoring Compose с обычным межсервисным DNS завершился ошибкой
миграции:

```text
psql: error: connection to server at "db" (172.18.0.5), port 5432 failed:
Operation timed out
Is the server running on that host and accepting TCP/IP connections?
```

`getent hosts db` разрешил имя в `172.18.0.5`, но `pg_isready` из соседнего
контейнера к `db:5432` не получил ответа. В тот же момент `pg_isready` к
опубликованному `host.docker.internal:5432` сообщил `accepting connections`.
Таким образом, в этом Codespaces Docker Engine TCP между контейнерами bridge
сети блокируется/не проходит, хотя PostgreSQL здоров и опубликованный host
port доступен. Исправление firewall или переход на host network не выполнялись:
это меняло бы архитектуру либо ослабляло изоляцию.

### Изолированный запуск с временным host-gateway override

Для проверки приложения и мониторинга временные, некоммитившиеся overrides
направляли связи через опубликованные host ports. Это обход ограничения
тестового Docker Engine, а не изменение штатной конфигурации Compose.

Monitoring Compose фактически поднял PostgreSQL, миграции, FastAPI,
Prometheus, Loki, Tempo, Grafana и Alloy. Мигратор завершился с кодом 0;
в тестовой БД появились таблицы `assessments`, `daily_usage`,
`monthly_usage`, `recommendations`, `users`. Контейнер приложения перешёл в
`healthy`.

Отдельно staging Compose с собственным проектом и volume поднял PostgreSQL,
успешно применил миграции, запустил приложение (`healthy`) и опубликовал
API на `localhost:8001`. На staging отправлено тестовое изображение:
HTTP 200, `provider=baseline`, `model_used=baseline-heuristic-v1`,
`degraded=false`, `tokens_used=0`.

## API, метрики, логи и трейсы

На временно поднятом monitoring стеке получены:

| Проверка | Результат |
|---|---|
| App `GET /health`, `GET /metrics` | HTTP 200 |
| Prometheus `/-/healthy` | HTTP 200 |
| Prometheus target `uborochka` | `up` |
| Loki `/ready` | HTTP 200 после завершения старта |
| Tempo `/ready`, `/api/search` | HTTP 200; trace search вернул traces |
| Grafana `/api/health` | HTTP 200 |
| Grafana provisioning | 3 datasources, dashboard `Уборочка — Production overview` (9 panels), 2 alert rules |
| Grafana datasource checks | Prometheus и Loki — `OK`; Tempo datasource health endpoint сообщает `Method not implemented` (404), но Tempo API и trace search работали |
| Alloy | контейнер запущен, Docker logs поступали в Loki после host-gateway reroute |

`scripts/simulate_anomaly.py` на тестовой БД без GigaChat: первые пять
запросов вернули HTTP 200, шестой — HTTP 429. Затем в тестовой БД только
тестовому пользователю был задан `token_count=4,000,000` из лимита
5,000,000; повторный прогон снова дал пять 200 и шестой 429 и проверил
деградацию при пороге 80%.

Prometheus после прогонов содержал:

- `model_calls_total`: baseline, `baseline-heuristic-v1`, `degraded=false` —
  5; `degraded=true` — 5;
- `model_tokens_total` для baseline — 0 (ожидаемо для Pillow);
- `limit_triggers_total{limit="daily_requests"}` — 2;
- `guard_denied_total{action="inspection.call"}` — 1;
- HTTP error counters для тестовых 429 и 401; RPS и p95 PromQL возвращали
  значения.

Grafana dashboard группирует вызовы по `provider`, `model`, `degraded`,
токены — по `provider`, `model`; другие панели используют RPS, ошибки, p95,
limits, guards, Docker logs и Tempo. В Grafana rule state после шестого
запроса **«Сработали лимиты пользователя» был `active`**. Alert
**«Аномальный расход токенов» не сработал**, так как без GigaChat у baseline
нет оплачиваемых model tokens и сумма равна нулю.

Loki вернул structured-события проверки, лимитов и guards. От одного
события `inspection_completed` trace ID прослежен до Tempo; в trace найден
`llm.call` с атрибутами `provider=baseline`,
`model=baseline-heuristic-v1`, `tokens=0`, `degraded=true`.

Провайдерные метрики проверены также unit-тестами с моками: GigaChat provider
и `GigaChat-2-Max` labels, tokens, запрос SDK, image upload, response parsing
и деградация тестируются без сети. Тестовый SDK response `usage.total_tokens`
равнялся 37. Реального GigaChat вызова не выполнялось.

## GigaChat и секреты

- В `backend/providers.py` проверена явная настройка
  `verify_ssl_certs=True`; по tracked Python-файлам не найдено
  `verify_ssl_certs=False`.
- Отсутствие `GIGACHAT_AUTH_KEY` покрыто тестом и выбирает baseline; в обоих
  тестовых контейнерах ключ был пустым.
- В tracked-файлах не найдено непустых присваиваний
  `GIGACHAT_AUTH_KEY=...`; `.env` игнорируется Git. Значения локального
  `.env` не проверялись и не выводились.
- `gigachat==0.2.4` устанавливался на Python 3.14.2; проверка dependency
  consistency выполнена. Docker image также собирается на проектном
  `python:3.12-slim`.
- Переменная `GIGACHAT_MODEL` и разбор `usage.total_tokens` покрыты тестами.
  Custom `GIGACHAT_CA_BUNDLE_FILE` и реальная TLS-сессия с поставщиком не
  проверялись; секреты/API-доступ не предоставлялись.

## Проблемы и ограничения

1. Штатный service-to-service bridge traffic в этом Codespaces не проходил:
   миграция и Prometheus/Alloy внутренние targets сначала получили timeout.
   Через опубликованные host ports и временный тестовый override сервисы
   удалось реально запустить и проверить. Штатную архитектуру не меняли;
   обычный запуск на другом Docker Engine требует повторной проверки.
2. Grafana логировала неудачные попытки обновить плагины/версии с
   `grafana.com` из-за недоступного внешнего DNS/сети. Локальные provisioning,
   datasource checks Prometheus/Loki, dashboard и alert rules при этом
   работали.
3. Grafana Tempo plugin не реализует свой datasource health method (404);
   сам Tempo был ready, принимал/искал traces, включая `llm.call`.
4. Не проверены реальный вызов GigaChat, token-spike alert на primary usage,
   полноценный load/failure test, Render settings/deploy/rollback и внешняя
   доставка уведомлений. Эти проверки не утверждаются выполненными.

Все созданные тестовые Compose-проекты остановлены; их тестовые volumes
удалены. Production данные не затрагивались.
