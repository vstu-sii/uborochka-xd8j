# План Б Demo Day — Delivery

## Границы и текущее состояние

Production не изменяется и не деплоится во время этого плана. На 2026-12-10
read-only GET-проверки подтвердили UI, `/health`, `/live` и SHA
`9a18d638749d7bcd7a621bdf20ab373fa677738b`, совпадающий с тегом
`lab6-delivery-release`. Пользователь также сообщил, что production принимает
фото и возвращает оценку с рекомендациями.

Фактические production logs, переданные пользователем, показывают отказ
GigaChat primary и переход на Pillow baseline с `degraded=true`. GigaChat сейчас
неисправен; логи также содержали `Invalid credentials format`. Не исправлять
ключ или провайдера во время Demo Day. Для Render outage резервом остаётся
изолированный локальный demo Compose с отдельной PostgreSQL и baseline.
Точные источники и ограничения доказательств: [`production-release.md`](../evidence/lab6/production-release.md).
Ссылка на video backup предоставлена; проверка предпросмотра и её ограничения
описаны в [`video-link.md`](./video-link.md).

В Codespaces bridge-сеть контейнеров требует уже созданного
`scripts/demo-seed/compose.codespaces.yml`; на обычной машине этот override не
подключайте. Из корня репозитория в shell можно определить команду:

```bash
dc() {
  docker compose --env-file /dev/null -p uborochka-lab6-demo \
    -f compose.yml \
    -f scripts/demo-seed/compose.demo.yml \
    -f scripts/demo-seed/compose.codespaces.yml "$@"
}
```

Для штатного запуска и подготовки состояния:

```bash
dc up -d --build
DATABASE_URL=postgresql://uborochka_demo:demo_only@127.0.0.1:55432/uborochka_demo \
  python scripts/demo-seed/seed.py seed
curl --fail --max-time 10 http://127.0.0.1:18000/health
```

Не добавляйте `down -v`: отдельный volume содержит подготовленную demo-БД.
Seed/reset защищены проверкой loopback, порта, имени БД, пользователя, локального
пароля и `APP_ENV`; reset удаляет только namespace `demo-lab6:`.

## Сценарии отказа

| Ситуация и обнаружение | Резервный вариант | Восстановление |
|---|---|---|
| **Render недоступен.** `curl --fail --max-time 10 https://uborochka-xd8j.onrender.com/health` завершился ошибкой/не 2xx либо `/` не показывает UI. Текущие GET-проверки были успешны, но не гарантируют будущую доступность. | Перейти на локальный `http://localhost:18000` и явно назвать его локальным резервом, не production. | Не запускать deploy. Проверить Render dashboard и логи вместе с владельцем сервиса; вернуться к публичному сценарию только после разрешённого восстановления и отдельной проверки URL/версии. |
| **Нет интернета.** Публичный GET или доступ к Render недоступен. | Использовать локальный Compose и синтетические фото, если код и Docker images были загружены/собраны заранее. Мониторинг доступен только если его сервисы уже запущены локально. Drive-ссылка требует сети: для offline-показа заранее подготовить локальную копию и проверить её воспроизведение; наличие такой копии сейчас не подтверждено. Если Docker image или локального видео нет, перейти к устному объяснению; не скачивать зависимости на сцене. | Восстановить сеть или включить заранее подготовленный мобильный hotspot. Проверить локальный `/health`; после события повторно проверить Render. Видео и статус его проверки: [`video-link.md`](./video-link.md). |
| **GigaChat недоступен.** В оригинальных [production logs](../evidence/lab6/production-fallback.log) из Render зафиксированы `provider=gigachat`, `model=GigaChat-2-Max`, `failure_reason=connect_error`, затем `degraded=true` и `provider=baseline`. SDK logs также сообщили `Invalid credentials format`. | Если production inspection возвращает валидный baseline результат, продолжить и честно назвать его fallback; в логах указаны score 4 и tokens 0. Не выдавать результат за ответ GigaChat. Если fallback не сработал, перейти на проверенный локальный UI или видео. | Не менять credentials и не исправлять provider во время демо. Позже владелец может исследовать безопасные Render logs/config. Не отправлять серию production-запросов; retry только после отдельного согласования. |
| **Нет GigaChat API key или Telegram token/secret.** В локальном demo ключ модели намеренно пустой, поэтому Pillow там штатный provider (`degraded=false`). По production логам GigaChat credentials настроены некорректно; это не подтверждает, что ключ отсутствует. Telegram credentials и регистрация webhook не проверены. | Продемонстрировать production fallback только если доступен валидный результат и явно указать `degraded=true`; иначе локальный Pillow через web UI. Если Telegram не настроен, использовать веб-интерфейс. Не обходить `INSPECTION_API_KEY` guards. | Не вставлять ключ в форму, shell history, видео или Git и не менять его во время демо. Webhook не регистрировать без разрешения владельца; код маршрута присутствует в production, но live bot не проверен. |
| **PostgreSQL недоступна.** `/health` возвращает 503 или `POST /inspection` не сохраняет результат. | Не утверждать, что DB-запрос сохранён. Если UI/API продолжает работать, можно показать только видеозапись ранее проверенного успешного сценария; иначе остановить живой запрос. | Только для локального demo выполнить команды ниже. Сохранить volume, не удалять БД. Если восстановление не удалось быстро — перейти к записи. |
| **UI недоступен.** `/` или `/prototype/app.js` возвращает ошибку, blank page или browser cache мешает загрузке. | Использовать API напрямую с тем же синтетическим изображением и показать JSON-ответ; это резерв, а не утверждение о рабочем UI. Затем перейти к видео. | Перезагрузить `http://localhost:18000`; проверить `curl --fail http://127.0.0.1:18000/` и статические файлы. Если локальный app stopped: `dc up -d app`, затем снова проверить `/health`. |
| **Приложение отвечает медленно.** `/health` или один запрос превышает 10 секунд; не отправлять повторные multipart запросы сразу. | Дождаться одного запроса до лимита, затем переключиться на локальный baseline или видео. При выключенном GigaChat demo baseline не должен ожидать сеть модели. | Проверить `dc ps` и `dc logs --tail 50 app`; если app остановлен, `dc restart app`. Повторить один `/health` и один запрос только после стабилизации. |

### Локальное восстановление PostgreSQL

Эти команды относятся только к отдельному проекту `uborochka-lab6-demo`:

```bash
dc start db
dc run --rm migrate
dc restart app
curl --fail --max-time 10 http://127.0.0.1:18000/health
```

Если база не поднимается — не удалять volume, не подключаться к Render и
перейти на резервную запись. `seed` восстанавливает только демонстрационные
строки и не ремонтирует повреждённую базу.

## GigaChat и `degraded`

В текущем demo Compose `GIGACHAT_AUTH_KEY` пуст. Поэтому успешный запрос
показывает `provider=baseline`, `model_used=baseline-heuristic-v1`,
`degraded=false`: fallback в этой конфигурации является обычным доступным
провайдером, а не деградацией с GigaChat. В отличие от локального Compose,
пользовательские production logs подтверждают реальное переключение с GigaChat
на baseline с `degraded=true`; это не mock. Основной провайдер пока не работает,
и его credentials не исправлялись. Существующий mock-тест дополнительно
проверяет метрику/span и безопасный лог, но не является отдельным production
измерением. Сводка фактов и их provenance:
[`production-release.md`](../evidence/lab6/production-release.md).

## Telegram

В production OpenAPI присутствует `/webhook/telegram`, но бот не запускался,
регистрация webhook и наличие Telegram credentials в Render не подтверждены.
Ранее в доступном локальном окружении token и secret отсутствовали. Mock-тесты
не заменяют live Telegram smoke-test. При недоступности Telegram используйте
веб-интерфейс. Настройка описана в [`telegram.md`](./telegram.md); не запускайте
бота и не регистрируйте webhook без разрешения.

## Мониторинг

Готовый стек запущен на том же изолированном Compose project, что и demo app и
demo PostgreSQL. В Codespaces применяются существующие demo и load network
overrides, без основного `.env`:

```bash
docker compose --env-file /dev/null -p uborochka-lab6-demo \
  -f compose.yml \
  -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml \
  -f scripts/demo-seed/compose.demo.yml \
  -f scripts/demo-seed/compose.codespaces.yml up -d --build
```

Откройте Grafana на <http://localhost:3000> и dashboard **Уборочка —
Production overview**. В локальной Grafana используется только локальная
учётная запись `admin` / `change-me`; не используйте этот пароль в production.
В фактическом smoke-check Grafana API ответил HTTP 200 и dashboard содержал 9
панелей; Prometheus target был `up`, `model_calls_total` показал две локальные
baseline оценки. Alloy передал app logs в Loki, а Tempo показал трассу
`POST /inspection` с вложенным `llm.call`. Это изолированные локальные данные,
не production telemetry.

Обе оценки в локальном dashboard использовали Pillow, поэтому лейбл
`degraded=false`. Это не production telemetry. Реальный production fallback
зафиксирован в логах, переданных пользователем, но production Grafana,
Prometheus, Loki и Tempo в этой проверке не запрашивались. Если локальные панели
не отвечают, используйте UI/API и локальный `/metrics`, не представляя их как
production dashboard.


## Доказательство реальной деградации на production

- Источник: [оригинальные логи Render](../evidence/lab6/production-fallback.log).
- Дата: 10.12.2026, 17:42:52–17:42:53 UTC.
- Trace ID: `411b0a292ded8c126876f97445febbd6`.
- Отказ основного провайдера: `primary_provider_unavailable`.
- Автоматическое переключение: `model_degraded_to_fallback`.
- Успешное завершение: `inspection_completed`.
- Резервный провайдер: `baseline`.
- Модель: `baseline-heuristic-v1`.
- Деградация: `degraded=true`.
- Результат: score 4, tokens 0.

Все четыре записи относятся к одному production-запросу.
Это реальный production-прогон, а не mock-тест.
Прогон предшествует последнему деплою в 17:49:59 UTC.
Отдельный прогон после последнего деплоя не подтверждён.
