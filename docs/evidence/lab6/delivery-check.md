# Lab 6 Delivery — evidence и статус DoD

Дата обновления: **2026-12-10 UTC**. Release commit: `9a18d638749d7bcd7a621bdf20ab373fa677738b`;
annotated tag `lab6-delivery-release` указывает на него. Изменения этого отчёта
документационные: production не деплоился, production DB не изменялась, Telegram
бот не запускался.

## Telegram

- По всем доступным `origin/*` refs не найдено готовой реализации участника,
  пригодной для переиспользования.
- `POST /webhook/telegram` теперь проверяет secret header; `/start` возвращает
  инструкцию; фото передаётся существующему `inspect_photo`. Webhook сохраняет
  существующие guards, лимиты, анализ и PostgreSQL write path.
- `tests/test_telegram.py` использует `httpx.MockTransport`: проверены `/start`,
  фото/результат с `degraded=true`, ответ дневного лимита, неверный secret и
  отсутствие bot token. HTTPX request logs не содержат тестовый bot token.
- Дополнительно выполнен synthetic webhook update с полностью mock Bot API,
  но настоящим локальным demo PostgreSQL: handler вернул Pillow score 8 и
  recommendations; проверен один сохранённый assessment для тестового Telegram
  user ID. Это не live Telegram вызов.
- В production OpenAPI присутствует `/webhook/telegram`, но бот не запускался,
  webhook не регистрировался, а доступ к Render/GitHub secrets не подтверждён.
  Проверки наличия значений в локальном shell и `.env` не раскрывали их;
  инвентарь GitHub secrets вернул HTTP 403. Не считать Telegram активированным.
- Инструкция и список нужных secrets: [`docs/demo/telegram.md`](../../demo/telegram.md).

## Локальный demo runtime и мониторинг

Ранее на изолированной БД уже были подтверждены seed/reset, повторное
заполнение, UI → `/inspection` → Pillow → PostgreSQL и сохранение результата;
reset не удаляет данные вне namespace `demo-lab6:`. Здесь seed/reset повторно
не запускались, существующие demo данные не удалялись.

В предыдущей локальной проверке на release commit добавлен совместимый
Codespaces port mapping для готового Prometheus host-gateway scrape. Запускались
существующие Compose конфигурации Grafana, Prometheus, Loki, Tempo и Alloy
совместно с demo app/DB. Два
synthetic photo POST сохранены только в `uborochka_demo`; модель вернула
`baseline-heuristic-v1`, score 8, `degraded=false`.

| Проверка | Фактический результат |
|---|---|
| Demo app `/health` | HTTP 200, healthy |
| PostgreSQL | healthy; demo результат сохранён |
| Prometheus | target `host.docker.internal:8000` = `up`; `model_calls_total` содержит `provider=baseline`, `model=baseline-heuristic-v1`, `degraded=false`, count 2 |
| Grafana | `/api/health` HTTP 200; provisioned dashboard «Уборочка — Production overview», 9 панелей |
| Loki/Alloy | Loki ready; после нового POST app event найден через Loki query |
| Tempo | найден `POST /inspection` trace `3a717c43090e9b15e75873dd61967491`, включая `llm.call` |
| Реальная деградация модели | Оригинальные [production logs](./production-fallback.log) из Render подтверждают GigaChat connect failure → baseline, `degraded=true`, score 4, tokens 0; см. production evidence |

Мониторинг этой таблицы показывает **только локальные demo данные**, а не
production telemetry. Локально baseline — штатный provider (`degraded=false`);
production failover подтверждён отдельно пользовательскими Render logs, см.
[`production-release.md`](./production-release.md). Raw log export не приложен.

## Локальные quality gates и CI

- На release commit до этого документационного обновления: Python **3.14.2**;
  `python -m ruff check .` — pass; `python -m black --check .`
  — pass; `python -m pytest -q` — **61 passed**, 39 upstream deprecation
  warnings от Starlette/FastAPI; `python -m pip check` — конфликтов нет.
- `docker build .` — pass.
- `docker compose config -q` — pass для base, staging, monitoring,
  metrics-auth, mock-provider, Codespaces monitoring и комбинированного Lab 6
  demo monitoring stack.
- Проверка Markdown-ссылок и `git diff --check` для текущих doc changes
  фиксируются после их выполнения.
- Текущий GitHub Actions status нужно смотреть в PR #12; локальные тесты не
  считаются результатом GitHub Actions.

## Production status

Read-only проверки подтвердили рабочую UI-разметку, `/health`, `/live`,
`/prototype/app.js`, путь `/inspection` в OpenAPI и SHA в `/health`. Он совпадает
с `lab6-delivery-release` и HEAD релизного commit. Время/длительность и статус
Auto-Deploy взяты из сообщения пользователя о Render dashboard; подтверждение
по dashboard не доступно. Реальная деградация приведена из пользовательских
Render logs, не из raw export.

Подробные источники, точные probes, model failure/fallback и ограничения
freeze/video собраны в [`production-release.md`](./production-release.md).
Старые наблюдения JSON/404 относились к состоянию до деплоя; они больше не
описывают текущий production.

## Официальный Definition of Done — Delivery

| Требование Lab 6 | Реализация | Файл или доказательство | Статус |
|---|---|---|---|
| Демо идёт по публичному production URL | GET подтвердил UI, `/health`, `/live` и `/inspection`; пользователь сообщает об успешной обработке фото. Production POST повторно не отправлялся | [`production-release.md`](./production-release.md) | выполнено с ограничениями |
| Релизный тег deployed | Annotated `lab6-delivery-release` в origin и production `/health` указывают на один SHA | [`production-release.md`](./production-release.md) | выполнено |
| Релиз заморожен за сутки; нет деплоя в день демо | Auto-Deploy отключён по сообщению пользователя. Freeze объявлен 10.12.2026 в 18:36:56 UTC и опубликован в GitHub. Дата Demo Day пока не установлена; минимальный срок в 24 часа выдержан. См. [freeze-announcement.md](./freeze-announcement.md). В рамках этой задачи deploy не запускался | [`production-release.md`](./production-release.md) | выполнено с ограничениями |
| Демо-данные наполнены | Ранее выполнены seed и UI/API сценарий на отдельной demo PostgreSQL | [`scripts/demo-seed/README.md`](../../../scripts/demo-seed/README.md), предыдущие локальные записи этого evidence | выполнено |
| Сброс demo-состояния — одной командой | Команда reset ограничена loopback demo DB и namespace `demo-lab6:` | [`scripts/demo-seed/README.md`](../../../scripts/demo-seed/README.md) | выполнено |
| Тестовые аккаунты готовы | Synthetic demo IDs подготовлены; ранее проверены в изолированном demo flow | [`scripts/demo-seed/README.md`](../../../scripts/demo-seed/README.md) | выполнено |
| Деградация проверена на демо-сценарии | Оригинальные [production logs](./production-fallback.log) подтверждают полный цикл отказа GigaChat, автоматического переключения на baseline и успешного завершения inspection с `degraded=true`, score 4, tokens 0. Все события имеют один trace_id. Прогон выполнен 10.12.2026 в 17:42 UTC до последнего деплоя; локальный baseline dashboard отдельно показывает `degraded=false` | [`production-release.md`](./production-release.md), [`docs/demo/plan-b.md`](../../demo/plan-b.md) | выполнено с ограничениями |
| Видео-бэкап под рукой и открывается мгновенно | Пользователь предоставил Google Drive ссылку; страница предпросмотра загрузилась, но воспроизведение, длительность, открытие на площадке и время запуска не проверены | [`docs/demo/video-link.md`](../../demo/video-link.md) | выполнено с ограничениями |
| Мобильный интернет — запасной канал | Plan B содержит переход на заранее подготовленный hotspot, но hotspot фактически не проверялся | [`docs/demo/plan-b.md`](../../demo/plan-b.md) | выполнено с ограничениями |
| Prompt-injection red-team сценария | Относится к Quality & Safety; Delivery его не выполнял, общий DoD не подтверждён | Результаты роли Quality | не применимо |

## Видео, freeze и ограничения

Ссылка на video backup предоставлена; страница предпросмотра доступна при GET
проверке, но длительность, воспроизведение, production URL и открытие за три
секунды не подтверждены. См. [`docs/demo/video-link.md`](../../demo/video-link.md).
Freeze объявлен и опубликован в GitHub 10.12.2026. До завершения Demo Day нельзя
заявлять, что прошло 24 часа. Основной GigaChat provider в production сейчас не
работает (`connect_error` и `Invalid credentials format`); fallback работает,
credentials не исправлялись.


## Подтверждение production freeze

- Объявление freeze: 10.12.2026, 18:36:56 UTC.
- Коммит объявления: `0925d93`.
- Дата повторной проверки: 2026-12-12 18:00:29 UTC.
- С момента создания объявления прошло 47.4 часов.
- Минимальный срок в 24 часа выдержан.
- По результатам проверки Delivery новых деплоев не было.
- Production доступен.
- Последний деплой: 10.12.2026, 17:49:59 UTC.
- Production SHA: `9a18d638749d7bcd7a621bdf20ab373fa677738b`.
- Релизный тег: `lab6-delivery-release`.
- Auto-Deploy отключён.
- Freeze сохраняется до завершения Demo Day.

Дата Demo Day пока не указана.
Отсутствие деплоев в день демонстрации подлежит
окончательной проверке на приёмке.


## Актуализация после аварийного восстановления — 12.12.2026

Этот раздел уточняет предыдущие сведения о production
и freeze.

- PostgreSQL восстановлена из резервной копии.
- Production повторно развёрнут на релизном коммите
  `9a18d638749d7bcd7a621bdf20ab373fa677738b`.
- Release tag: `lab6-delivery-release`.
- GET `/`, `/health`, `/live`: HTTP 200.
- Проверка выполнена 12.12.2026 в 19:11:38 UTC.
- Первоначальный freeze был прерван аварийным
  восстановлением инфраструктуры.
- Объявлен новый freeze.
- Новый минимальный 24-часовой срок выдержан.

Доказательства:

- [Production recovery](./production-recovery.md)
- [Freeze renewal](./freeze-renewal.md)


## Final production verification — 14.12.2026

- Verification time: 2026-12-14 17:20:55 UTC.
- Freeze renewal: 2026-12-12 19:12:53 UTC.
- Freeze announcement commit: `735150d`.
- Elapsed time since announcement creation: 46.13 hours.
- Minimum 24-hour period has elapsed.
- No new production deployments or configuration
  changes since freeze renewal, as verified by Delivery.
- Auto-Deploy remains disabled.
- Production URL: https://uborochka-xd8j.onrender.com
- Release tag: `lab6-delivery-release`.
- Production SHA: `9a18d638749d7bcd7a621bdf20ab373fa677738b`.
- Production SHA matches the release tag.

External HTTP verification from GitHub Codespaces:
2026-12-14 17:20:17 UTC.

- GET /: HTTP 200.
- GET /health: HTTP 200, healthy.
- GET /live: HTTP 200, alive.
- Homepage response time: 0.291361 seconds.

Production remains available after emergency
PostgreSQL recovery.

The minimum freeze period has elapsed.
Freeze remains active until Demo Day.
The actual Demo Day date is not yet established.
