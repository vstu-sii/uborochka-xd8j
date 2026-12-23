# Deployment review: Недельный дайджест мобильного гейминга

## Проверяемая версия

- Репозиторий: `vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe`
- Основная ветка ревью: `lab6-delivery`
- Проверенный SHA: `2808a8ee0b564026d6f953b3f89d83dcb6431278`
- PR: [#20](https://github.com/vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/pull/20)
- PR head совпадает с проверенным SHA.
- Релизный тег на этот SHA не найден: ни один тег не указывает на
  `2808a8ee0b564026d6f953b3f89d83dcb6431278`.
- Теги ветки lab6 отсутствуют; доступны теги quality/AI и общий demo tag,
  ни один из них не привязан к проверенному Delivery SHA.

## Метод

Клон выполнен в отдельную `/tmp/nedelnyy-daydzhest-review`, не в репозиторий
«Уборочка». Использован изолированный Compose project
`nedelnyy-lab7-review` с новым volume и тестовым `.env.review-test`.
Production/paid API и production БД не использовались намеренно.

## Первоначальная попытка

1. `docker compose ... config --quiet` — успешно.
2. `docker compose ... up -d --build` — не удалось на build API:

```text
COPY requirements.txt .
failed to prepare ... parent snapshot ... does not exist
```

Повтор с `--no-cache` дал тот же BuildKit snapshot error. Это зафиксировано как
ограничение текущего Docker daemon, а не как доказанный дефект Dockerfile:
legacy builder собрал API образ и установил зависимости успешно.

Legacy Compose запуск поднял DB и API контейнеры, но API остался
`unhealthy`, а базовый Compose не публикует API на host-порту. Web container не
появился из-за зависимости от healthy API. PostgreSQL выполнил migrations
`002_postgresql_schema.sql` и `003_seed_demo_data.sql`, создал таблицы и seed
данные.

Точное время от начала clone/deploy до фактической попытки:

- Compose config: сразу;
- первая build attempt завершилась примерно за 4 секунды;
- legacy builder успешно собрал API;
- рабочая HTTP-система не была получена.

Фактический elapsed для доработанного clean deployment не заявляем как время
успешного развёртывания: оно не достигло работающего state.

## Детектированные проблемы

### Блокирующее: миграция лимитов отсутствует в базовом запуске

- Файл: `docker-compose.yml:67-70`
- Реальность: смонтированы только `002_postgresql_schema.sql` и
  `003_seed_demo_data.sql`.
- `004_model_usage.sql:1-18` создаёт `model_usage`.
- API использует `model_usage` в
  `backend/app/main.py:260-412` и `/api/generate`.
- Проверка чистой БД после base init дала `model_usage` отсутствует.
- Последствия: ограничение запросов/токенов/бюджета не работает без ручной
  миграции.
- Исправление: добавить `004_model_usage.sql` и последующие usage migrations в
  init mounts или использовать единый мигратор при старте.
- Повторная проверка: после ручного применения миграции 004 таблица появилась,
  но HTTP API всё равно не был готов; прямой `/api/generate` no output within
  test timeout и 0 новых `model_results`.

### Блокирующее для локального UI: Nginx проксирует на production

- Файл: `nginx/default.conf:11-21`
- Конфигурация `/api/` указывает на
  `https://gaming-digest-api.onrender.com/api/`, а не на service `api`.
- Последствия: локальная копия UI может работать со сторонним production API,
  а не с изолированной тестовой БД.
- Исправление: проксировать в локальном окружении на `http://api:8000/api/`;
  production proxy задавать отдельным compose override.
- Повторная проверка: статический nginx container не стартовал из-за DNS:

```text
host not found in upstream "gaming-digest-api.onrender.com"
```

Причина этого запуска могла быть DNS окружения; в любом случае hardcoded
production endpoint создаёт непредсказуемую локальную конфигурацию.

### Существенное: README не включает обязательный `.env.dev`

- Файл README: `README.md:57-68`
- `docker-compose.dev.yml:7-8` требует `.env.dev`.
- `.env.example` содержит базовые переменные, но нет полного набора для dev
  и не описывает формирование `.env.dev`.
- Повторная проверка: `docker compose config` dev завершился ошибкой
  `env file /tmp/.../.env.dev not found`.
- Исправление: добавить `.env.dev.example` или заменить инструкцию готовым
  набором переменных.

### Существенное: зависимости не закреплены

- Файлы: `backend/requirements.txt`,
  `backend/requirements-dev.txt`.
- В requirements нет точных версий для большинства пакетов.
- `requirements-dev.txt` содержит `httpx2`, что выглядит опечаткой пакета и
  не является известной закреплённой production-зависимостью.
- Последствия: воспроизводимость через год и повторная сборка не гарантированы.
- Исправление: lockfile с хешами либо exact pins и отдельная dev-команда.

### Существенное: образное и Compose окружение не заморожено

- `docker-compose.yml:4-5` использует `nginx:alpine`;
- worker: `alpine:3.20`;
- staging/prod используют tag `lab4-test/latest`.
- monitoring: все Grafana/Prometheus/Loki/Tempo/Promtail используют `latest`.
- Исправление: pin + digest; prod/staging/tag по immutable SHA.

### Мелочь: Makefile не поддерживает все миграции

- `Makefile:migrate` применяет только 002 и 003.
- Исправление: применять все SQL миграции в порядке либо явно перечислить 004.

## Что удалось запустить

- Base Compose config — успешно.
- PostgreSQL — healthy, migrations 002/003 — применены.
- Legacy Docker build API — успешно.
- Таблицы seed/data: `games`, `categories`, `sources`, `articles`,
  `article_categories`, `events`, `model_results`.
- Таблица `model_usage` появилась только после ручного apply 004.

## Что не удалось проверить

- Не получено работающего HTTP API через обычный Compose build.
- Не получена работающая генерация и сохранённый digest в изолированной БД.
- Не проверены реальный UI browser flow и production Digest API.
- Не проверялся production/paid API, чтобы не затронуть чужие данные.
- Не подтверждена длительность до рабочего state.

Evidence: [`evidence/refs.txt`](evidence/refs.txt),
[`evidence/deploy-summary.txt`](evidence/deploy-summary.txt),
[`evidence/compose-up-buildkit.log`](evidence/compose-up-buildkit.log),
[`evidence/compose-up-legacy.log`](evidence/compose-up-legacy.log),
[`evidence/db-logs.log`](evidence/db-logs.log),
[`evidence/api-health-final.log`](evidence/api-health-final.log),
[`evidence/migration-004.log`](evidence/migration-004.log).
