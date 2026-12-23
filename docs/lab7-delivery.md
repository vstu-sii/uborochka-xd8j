# Lab 7 Delivery — рецензирование и финальная готовность

## Назначение

Этот документ закрывает Delivery-часть Lab 7: независимое развёртывание чужого
проекта, infra review, README PR-подготовка и проверка собственного релиза
«Уборочка».

## Проверка чужого проекта

- Репозиторий: `vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe`
- Кандидат: `lab6-delivery`
- SHA: `2808a8ee0b564026d6f953b3f89d83dcb6431278`
- PR: [#20](https://github.com/vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/pull/20)
- PR head совпадает с проверенным SHA.
- Релизный тег на проверенный SHA не найден.
- PR external status: `test-and-build` и `publish` успешно; external
  `Автопроверка` в `ACTION_REQUIRED`. Это не классифицировано как ошибка
  приложения без application log/задачи external check.

Полные протоколы:

- [Deploy check](../reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/deploy-check.md)
- [Infrastructure review](../reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/infra-review.md)
- [README PR status](../reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/readme-pr.md)

## Результат развёртывания

Чужой проект клонирован в `/tmp`, отдельный Compose project и volume.
`docker compose config` успешно, PostgreSQL healthy и применил 002/003 миграции.
Обычный BuildKit build остановился на:

```text
failed to prepare ... parent snapshot ... does not exist
```

Повтор с `--no-cache` дал тот же результат. Legacy Docker builder собрал API,
но HTTP Compose stack не стал рабочим: API healthcheck timeout, web не поднялся
через зависимость, а migration 004 отсутствовала в base init.

Не удалось получить рабочий generate/DB flow. Это связано и с ограничением
текущего Docker daemon, и с отдельно установленной несогласованностью базовой
миграции. Не заявляется, что все findings являются дефектами приложения.
Production/paid API чужой команды не использовались.

## Сильные стороны чужого проекта

- Разделение API, web, DB, worker и окружений Compose.
- Наличие Prometheus, OTLP, Loki, Tempo и Grafana конфигураций.
- Лимиты request/token/budget и HTTP 429 в application code.
- Именованные SHA-теги publish job.
- CI build/test/Compose validation.

Основные проблемы: отсутствующая в base init migration 004, Nginx production
proxy для локального UI, dev `.env.dev.example` отсутствует, dependencies не
закреплены, monitoring/prod образные tags не immutable.

## README PR

Пользователь вручную создал и открыл README PR:
[Недельный дайджест мобильного гейминга #21](https://github.com/vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/pull/21).

- Base: `lab6-delivery`
- Head: `rish4ka:lab7-delivery-readme-fix`
- State: open
- Changed files: только `README.md`
- Merge: не выполнялся

Подробности подготовки и ручного способа:
[`readme-pr.md`](../reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/readme-pr.md).

## Свой production

Read-only проверка выполнена 2026-12-23:

| Endpoint | Факт |
|---|---|
| `/` | HTTP 200, `text/html` |
| `/health` | HTTP 200, `commit=9a18d638749d7bcd7a621bdf20ab373fa677738b` |
| `/live` | HTTP 200, `status=alive` |
| `/openapi.json` | HTTP 200, routes `/`, `/health`, `/live`, `/inspection`, `/webhook/telegram` |

Production SHA совпадает с существующим тегом
`lab6-delivery-release`.

## Чистая проверка своего проекта

Собран архив `git archive HEAD` в отдельную папку `/tmp/uborochka-lab7-clean`
с `.env.example` и изолированным Compose project/volume.

Фактический результат:

- Compose config — успешно.
- Base BuildKit build — остановился на snapshot parent error текущего daemon.
- Legacy build собрал image с hash-lock requirements и digest Postgres.
- PostgreSQL поднялся и был healthy.
- Migration service в повторном запуске не получил TCP ответ от DNS `db`
  в отведённом Docker network timeout.
- Полный app/DB UI smoke после clean deploy не подтверждён из-за
  инфраструктурного Docker network timeout.
- Извлечённое из tag `final` дерево прошло `docker compose config --quiet`
  отдельно от production.
- Полный isolated final-tag photo flow зафиксирован в
  [`final-tag-fullcheck.md`](evidence/lab7/final-tag-fullcheck.md).
- Полный isolated check с тега `final` выполнен 2026-12-23:
  PostgreSQL был healthy, все migrations `0001_init.sql`,
  `0002_prototype_inspections.sql`, `0003_usage_limits.sql` применены
  непосредственно к изолированной БД.
- API final image запущен отдельно на host network после диагностического
  compose migration timeout; startup completed.
- `/health` — HTTP 200 `{"status":"healthy","commit":null}`;
  `/live` — HTTP 200 `{"status":"alive"}`.
- Синтетическое фото `room-needs-attention.png` отправлено один раз в
  `/inspection` с бесплатным Pillow baseline:
  HTTP 200, `status=scored`, `score=8`,
  `model_used=baseline-heuristic-v1`, `provider=baseline`,
  `degraded=false`, `tokens_used=0`.
- В изолированной PostgreSQL сохранена строка assessment:
  `room_id=lab7-final-room`, `maid_id=lab7-final-user`,
  `status=scored`, `score=8`, `model_used=baseline-heuristic-v1`,
  `is_demo=false`.

Это ограничение окружения сохранено отдельно от ошибок кода. Production и БД не
изменялись.

## Воспроизводимость релиза

- Python/production dependencies устанавливаются из hash-lock
  `requirements.txt`.
- Dockerfile base image закреплён SHA, PostgreSQL pinned digest.
- Compose миграции применяются в app/migrate service.
- `.env.example` содержит только имена placeholder значений.
- README содержит localhost endpoints, Docker Compose и миграции.
- Выпускной source archive находится в `dist/uborochka-final-source.tar.gz`;
  SHA-256 фиксируется вместе с evidence.
- Аннотированный tag `final` опубликован и указывает на
  `85c7d5575295fa08ce605662c2a8b84a8aaf22a1`.
- Production `/health` остаётся на
  `9a18d638749d7bcd7a621bdf20ab373fa677738b`; tag и production не совпадают.
- Официальное Lab7 задания требует финальный релизный tag, живой production,
  и проверенную инструкцию поднятия через год. В предоставленном тексте DoD
  нет явного обязательства, что SHA production должен совпадать с tag `final`.
  Поэтому mismatch фиксируется как фактическая ограниченная расхождение версий,
  но не классифицируется как нарушение документа explicit requirement.

## Карта артефактов

```text
reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/
  deploy-check.md
  infra-review.md
  readme-pr.md
  evidence/
docs/lab7-delivery.md
README.md
```

## Delivery DoD

| Критерий | Статус |
|---|---|
| Чужой проект развёрнут по README с протоколом затыков | Выполнено с ограничением: isolated attempt, production not reached |
| Infra-review с значимостью, примером и исправлением | Выполнено |
| PR с README fix отправлен рецензируемой команде | Выполнено: [PR #21](https://github.com/vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/pull/21), base `lab6-delivery`, head `rish4ka:lab7-delivery-readme-fix`, один README |
| Финальный release/tag и archive собственного проекта | Выполнено с ограничением: tag `final` опубликован на `85c7d5575295fa08ce605662c2a8b84a8aaf22a1`, production остаётся на другом Lab6 SHA |
| PostgreSQL, миграции, API и baseline-photo проверены на final tag | Выполнено с ограничением сети Compose: migrations и app/DB/photo flow фактически проверены через изолированный container DB и host-network app |
