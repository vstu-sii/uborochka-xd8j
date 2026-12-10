# Lab 6 Delivery — проверка резервного демо

Дата: **2026-12-10 UTC**
Ветка и проверяемый commit приложения: `lab6-delivery-demo`,
`f0b830d7db830b757fd465be6e8381334bf7e36a`.

Проверки выполнены только на отдельном локальном Compose проекте
`uborochka-lab6-demo`. Production Render, его БД и GigaChat API не менялись и
не использовались для POST.

## Local demo runtime

| Проверка | Фактический результат |
|---|---|
| Compose startup с существующим demo Codespaces override | app и PostgreSQL healthy; миграция завершилась успешно |
| `GET /health` на `localhost:18000` | HTTP 200, `status=healthy`, `commit=null` |
| UI и `/prototype/app.js` | оба GET успешны; HTML содержит inspection form, JavaScript отправляет `POST /inspection` |
| `seed` | создал 2 namespace demo users и 2 seed assessments; 4 recommendations |
| Повторный `seed` | повторное заполнение дало те же 2 users и 2 seed assessments (не дублировал состояние) |
| Multipart `POST /inspection` с `room-needs-attention.png`, user `demo-lab6:igor` | HTTP 200; `provider=baseline`, `model_used=baseline-heuristic-v1`, score 8, 1 recommendation, `degraded=false` |
| DB сразу после API запроса | 2 demo users, 3 demo assessments, 5 recommendations, 1 demo daily usage row; успешная оценка сохранена |
| Повторный `reset` | первый удалил 2 demo users и связанные данные; второй удалил 0; demo users/assessments/daily usage стали 0 |
| Состояние после проверки | `seed` выполнен ещё раз: 2 users и 2 assessments готовы к повторному запуску; app и DB оставлены running и healthy |

`degraded=false` — ожидаемое поведение без GigaChat key: baseline является
доступным обычным provider, а не failover. Существующий
`test_primary_failure_degrades_and_emits_safe_logs_metrics_and_spans` прошёл
(1 passed): замоканный отказ primary проверяет `degraded=true`, baseline model,
безопасные логи, метрики и spans. Этот test не является реальным обращением
к GigaChat и не создаёт live dashboard data.

## Monitoring

Перед проверкой мониторинг не был запущен: `docker compose ls --all` не
показывал monitoring project; локальные health URLs Grafana `:3000`,
Prometheus `:9090`, Loki `:3100`, Tempo `:3200` ответили HTTP `000` (нет
слушателя). Сервисы мониторинга не стартовались и не пересоздавались по
ограничению задачи.

Существующий Grafana dashboard содержит panel query
`sum by (provider, model, degraded) (rate(model_calls_total[5m]))`. Существующие
Lab 5 evidence датированы 2026-12-09 и подтверждают прошлую проверку стека, но
не доказывают live availability сегодня. На текущем demo app доступен
`/metrics`; фактическая series после одного POST была
`model_calls_total{provider="baseline",model="baseline-heuristic-v1",degraded="false"} 1`.

## Production probe

Read-only GET на публичный Render URL:

- `/`: HTTP 200, JSON placeholder, не веб-интерфейс;
- `/health`: HTTP 200;
- `/live`: HTTP 404;
- `/openapi.json`: HTTP 200, версия `0.1.0`, список путей не включает
  `/inspection`; deployed commit SHA не опубликован.

Вывод: нельзя подтвердить, что production обслуживает релизный тег
`lab5-delivery-release-v2`, и production не готов для подтверждённого UI demo.
Deploy не выполнялся.

## Telegram implementation and environment check

- `python-telegram-bot==22.5` закреплён в `requirements.in` и lockfile, но
  активной реализации бота/команд/фотообработчика в `src/` не найдено.
- `src/bot/__init__.py` пустой; `src/main.py` содержит только
  `POST /webhook/telegram`, который читает JSON и отвечает
  `{"status":"received"}`. Он не валидирует Telegram secret, не маршрутизирует
  команды или фото и не возвращает результаты оценки.
- `.env.example` объявляет `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` и
  `PUBLIC_BASE_URL`. Проверка текущего окружения выводила только presence /
  placeholder classification, не значения. Пригодность token и webhook secret
  подтвердить не удалось; публичный URL и DATABASE_URL присутствуют, но их
  содержимое не выводилось. Реальные Telegram API вызовы не выполнялись.

## Recording

Реальное видео не записывалось: доступного Playwright/Integrated Browser page
нет в этой сессии, а production URL не показывает UI. Ручные шаги и
ограничение официального production-video требования описаны в
[`docs/demo/video-recording.md`](../../demo/video-recording.md).
