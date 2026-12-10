# План Б Demo Day — Delivery

## Границы и текущее состояние

Production не изменяется и не деплоится во время этого плана. Последняя
публичная проверка Render показала `/` = HTTP 200 с JSON-заглушкой, `/health` =
HTTP 200, `/live` = HTTP 404; deployed SHA не был установлен. Поэтому публичный
Render URL сейчас нельзя считать готовым UI для живой презентации. Резерв —
изолированный локальный demo Compose с отдельной PostgreSQL и Pillow fallback.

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
| **Render недоступен.** `curl --fail --max-time 10 https://uborochka-xd8j.onrender.com/health` завершился ошибкой/не 2xx либо публичный `/` не показывает приложение. | Перейти на локальный `http://localhost:18000` и явно назвать его локальным резервом, не production. Текущее публичное состояние уже не подтверждает работоспособность UI на Render. | Не запускать deploy. Проверить Render dashboard и логи вместе с владельцем сервиса; вернуться к публичному сценарию только после разрешённого восстановления и отдельной проверки URL/версии. |
| **Нет интернета.** Публичный GET или доступ к Render недоступен. | Использовать локальный Compose и синтетические фото, если код и Docker images были загружены/собраны заранее. Мониторинг доступен только если его сервисы уже запущены локально. Если Docker image отсутствует, переключиться на заранее записанное видео/устное объяснение; не скачивать зависимости на сцене. | Восстановить сеть или включить заранее подготовленный мобильный hotspot. Проверить локальный `/health`; после события повторно проверить Render. |
| **GigaChat недоступен.** В ответе запроса primary провайдер неуспешен, но Pillow fallback возвращает результат; ожидаемы `model_used=baseline-heuristic-v1` и `degraded=true`. | Продолжить только если получен валидный fallback-результат. Показать существующую панель модели с лейблом `degraded=true`, если monitoring stack уже доступен; иначе показать ответ и `/metrics`. Мок-тест отказа подтверждает логику, но не реальный отказ провайдера. | Не менять ключ и не повторять много запросов. Проверить состояние GigaChat и безопасные логи; повторить один раз только после восстановления. Если оба провайдера недоступны, перейти к видео/локальному подготовленному сценарию. |
| **Нет GigaChat API key или Telegram token/secret.** В локальном demo ключ модели намеренно пустой, а Pillow становится обычным primary (`degraded=false`). Без `TELEGRAM_BOT_TOKEN` или `TELEGRAM_WEBHOOK_SECRET` webhook не обслуживает updates. | Продемонстрировать Pillow через веб-интерфейс; не выдавать его за переключение с отказавшего GigaChat. Если bot secrets отсутствуют, Telegram не использовать, веб-интерфейс остаётся резервом. Если отсутствует `INSPECTION_API_KEY` в production, не обходить проверку. | Владелец добавляет необходимые secrets в разрешённое окружение до freeze и отдельно проверяет deploy. Webhook регистрировать только после разрешённого деплоя правильной версии. В день демо не вставлять ключ в форму, shell history, видео или Git. |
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
провайдером, а не деградацией с GigaChat. `degraded=true` предусмотрен для
переключения с включённого primary или порога дневного бюджета. Существующий
тест с замоканным HTTP 503 подтверждает `degraded=true`, fallback-метрику/span и
безопасный лог; это не является реальным запросом к GigaChat.

## Telegram

В текущей проверке `TELEGRAM_BOT_TOKEN` и `TELEGRAM_WEBHOOK_SECRET` отсутствуют,
поэтому бот не может получать реальные updates; в этом случае переходите на
веб-интерфейс. Mock-тесты проверяют обработчик, но не заменяют реальный
Telegram smoke-test. Порядок подготовки и регистрации webhook описан в
[`docs/demo/telegram.md`](./telegram.md). Не регистрируйте endpoint, пока
production не обслуживает commit с обработчиком.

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

Обе оценки использовали Pillow, поэтому лейбл `degraded=false`. Настоящее
переключение с GigaChat в live dashboard не было показано: GigaChat key
отсутствует. Существующий mock-тест проверяет `degraded=true`; не называйте
его реальным вызовом GigaChat. Если Grafana/Prometheus/Loki/Tempo не отвечают,
используйте UI/API и локальный `/metrics`, но не представляйте их как live
dashboard.
