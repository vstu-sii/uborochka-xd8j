# Lab 6 Delivery — финальная проверка

Дата: **2026-12-10 UTC**. Ветка: `lab6-delivery-demo`; исходное состояние до
этого аудита — `8c1355be4f50ac2822f2a0607c6de8eac0d1efa8`. Код и это evidence
обновлены в том же рабочем наборе; итоговый commit приведён в отчёте задачи.

Production Render, его БД и внешние Telegram/GigaChat API не изменялись.
Измерения приложения и мониторинга ниже выполнены только на локальном изолированном
Compose project `uborochka-lab6-demo`.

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
- Переменные `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` и
  `GIGACHAT_AUTH_KEY` в доступном окружении отсутствуют или не заданы. Значения
  не читались и не выводились; live Bot API/GigaChat smoke-test и регистрация
  webhook не выполнялись. Также проверены process env и локальные `.env`-файлы
  без вывода значений. Инвентарь GitHub Actions secrets недоступен: запрос
  `gh secret list` получил HTTP 403; Render environment из этой сессии проверить
  нельзя.
- Инструкция: [`docs/demo/telegram.md`](../../demo/telegram.md). Не
  регистрировать webhook до разрешённого деплоя версии с handler.

## Локальный demo runtime и мониторинг

Ранее на изолированной БД уже были подтверждены seed/reset, повторное
заполнение, UI → `/inspection` → Pillow → PostgreSQL и сохранение результата;
reset не удаляет данные вне namespace `demo-lab6:`. Здесь seed/reset повторно
не запускались, существующие demo данные не удалялись.

В этом аудите добавлен совместимый Codespaces port mapping для готового
Prometheus host-gateway scrape. Запущены существующие Compose конфигурации
Grafana, Prometheus, Loki, Tempo и Alloy совместно с demo app/DB. Два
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
| Реальная деградация модели | не выполнялась: GigaChat key отсутствует; `degraded=true` подтвержден mock-тестами, не live GigaChat |

Мониторинг показывает **только локальные demo данные**, а не production
telemetry. В этой среде baseline — штатный provider, поэтому live-лейбл
`degraded=false`.

## Локальные quality gates и CI

- Python **3.14.2**; `python -m ruff check .` — pass; `python -m black --check .`
  — pass; `python -m pytest -q` — **61 passed**, 39 upstream deprecation
  warnings от Starlette/FastAPI; `python -m pip check` — конфликтов нет.
- `docker build .` — pass.
- `docker compose config -q` — pass для base, staging, monitoring,
  metrics-auth, mock-provider, Codespaces monitoring и комбинированного Lab 6
  demo monitoring stack.
- `git diff --check` — pass; локальные ссылки в изменённых Markdown — 0
  отсутствующих.
- GitHub Actions run отсутствует: CI workflow не запускает push на
  `lab6-delivery-demo`; он запускается для PR в `main`/`lab4-delivery-infrastructure`,
  push в `main` и тегов `lab5-*`. PR Lab 6 не создавался, поэтому GitHub CI не
  заявляется как прошедший.

## Production и причина JSON/404

Повторные read-only проверки:

- `/`: HTTP 200, JSON `cleaning-quality-bot` placeholder, не UI;
- `/health`: HTTP 200, без SHA;
- `/live`: HTTP 404;
- `/openapi.json`: version `0.1.0`, routes только `/`, `/health`,
  `/webhook/telegram`; `/inspection` отсутствует.

Состояние GitHub: `origin/main` = `a04ff36ee4b60470a7df748bc7e554f993be7c43`;
PR #7 (Lab 3), #8 (Lab 4), #11 (Lab 5) остаются открытыми. Код `origin/main`
содержит тот же JSON placeholder и Telegram stub, что согласуется с публичным
поведением. Render commit SHA не опубликован, поэтому точный развернутый SHA
не подтверждён. Deploy workflow срабатывает только при push в `main`; никакого
merge, deploy hook, production DB запроса или production deployment не было.

**Вывод:** production не готов для Lab 6 public-URL Demo Day. Release tag и
PR Lab 6 не создавались; это не объявляется завершённым релизом.

## Официальный Definition of Done — Delivery

| Требование Lab 6 | Реализация | Файл или доказательство | Статус |
|---|---|---|---|
| Демо идёт по публичному production URL | Публичный root — JSON; UI/API inspection отсутствуют | Read-only Render probes выше | не выполнено |
| Релизный тег deployed и production заморожен | Не деплоили; версия и deployed SHA неизвестны | `docs/deploy.md`; Render probe | не выполнено |
| Не деплоить в день демо | В этой задаче deploy не запускался; freeze за сутки человеком не подтверждён | GitHub deploy workflow запускается только на `main` | выполнено с ограничениями |
| Demo data наполнены, сброс одной командой, тестовые аккаунты готовы | Изолированный seed/reset и ранее повторённый UI/API flow | [`scripts/demo-seed/README.md`](../../../scripts/demo-seed/README.md), предыдущие записи этого evidence | выполнено |
| План Б: деградация, видео-бэкап, запасной интернет | Degradation проверена mocks; реального GigaChat failover и записанного видео нет; mobile hotspot остаётся ручным резервом | [`docs/demo/plan-b.md`](../../demo/plan-b.md), [`docs/demo/video-recording.md`](../../demo/video-recording.md) | не выполнено |
| Prompt-injection red-team сценария | Относится к Quality & Safety, не проверялся в Delivery изменениях; общий DoD не подтверждён | Результаты роли Quality | не применимо |

## Запись видео и следующие действия

Видео не создано: нет browser recording tool в этой сессии, а production UI
не работает. Пользователю нужно после разрешённого деплоя записать 2–5 минут
с публичного Render URL, показать реальную загрузку фото/результат и открыть
видео-бэкап мгновенно; не выдавать localhost или mock API за production.
Инструкция: [`docs/demo/video-recording.md`](../../demo/video-recording.md).
