# Final tag isolated full check

Дата: 2026-12-23.

## Тег и окружение

- Tag: `final`
- Commit: `85c7d5575295fa08ce605662c2a8b84a8aaf22a1`
- Compose project: `uborochka-final-fullcheck`
- Database volume: `uborochka-final-fullcheck_pgdata`
- GigaChat key: не задавался; использован baseline.

## PostgreSQL и миграции

PostgreSQL 16.15 был `healthy`.

`docker compose up` через legacy builder остановился на migration service:
`psql` не получил TCP-ответ к `db` в изолированной Docker network. Это
текущий Docker network timeout, отделённый от кода migrations.

Дополнительная проверка применяла migrations непосредственно в изолированный
PostgreSQL container:

- `0001_init.sql` — applied
- `0002_prototype_inspections.sql` — applied
- `0003_usage_limits.sql` — applied

Итоговые public tables:
`assessments`, `daily_usage`, `monthly_usage`, `recommendations`, `users`.

## API

Для отделения Docker network timeout от application startup использовался
собранный final tag image с `--network host` на localhost port `18080`.
Uvicorn сообщил `Application startup complete`.

| Проверка | Результат |
|---|---|
| `/health` | HTTP 200, `{"status":"healthy","commit":null}` |
| `/live` | HTTP 200, `{"status":"alive"}` |
| `/inspection` | HTTP 200, baseline score 8, `degraded=false`, 0 tokens |

Тестовое фото:
`room-needs-attention.png`.

Сохранённая БД строка:

```text
id=1 room_id=lab7-final-room maid_id=lab7-final-user
status=scored score=8 model_used=baseline-heuristic-v1 is_demo=false
```

## Ограничения

- Обычный Compose start не получил рабочий network DNS/TCP маршрут к DB.
- Он был заменён отдельно применёнными migrations и `host` network API run.
- Этот результат доказывает финальный app image, migrations и photo→DB flow,
  но не доказывает штатный Compose network для этой конкретной Docker daemon
  конфигурации.
- Production не изменялся.
