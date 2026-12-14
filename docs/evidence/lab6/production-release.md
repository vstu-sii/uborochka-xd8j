# Production deployment and fallback evidence

Дата фиксации: **2026-12-10 UTC**. Проверка только GET-запросами; production
не деплоился и production PostgreSQL не изменялась.

## Deployment

| Факт | Результат и источник |
|---|---|
| Public URL | [uborochka-xd8j.onrender.com](https://uborochka-xd8j.onrender.com) |
| Render status / deployed time / duration | `Live`, 2026-12-10 17:49:59 UTC, 28.3 sec — сообщил пользователь со страницы Render; снимок dashboard в репозитории отсутствует |
| Deployed SHA | `9a18d638749d7bcd7a621bdf20ab373fa677738b` — SHA сообщён пользователем и независимо совпал с production `/health` и commit, на который указывает release tag; документационная ветка после релиза содержит дополнительные commits |
| Release tag | `lab6-delivery-release` — annotated tag существует в origin и указывает на SHA выше |
| Auto-Deploy | Пользователь сообщает, что отключён; настройки Render из этой сессии не доступны для независимой проверки |

## Read-only production probes

GET-проверки выполнены при обновлении документации, **без POST и без записи в
production БД**:

| Endpoint | Фактический результат |
|---|---|
| `/` | HTTP 200, `text/html`, 4222 bytes; UI-маркеры присутствуют |
| `/health` | HTTP 200, `status=healthy`, `commit=9a18d638749d7bcd7a621bdf20ab373fa677738b` |
| `/live` | HTTP 200 |
| `/prototype/app.js` | HTTP 200, JavaScript |
| `/openapi.json` | HTTP 200; paths включают `/inspection`, `/live`, `/webhook/telegram` |

UI, публичный health/liveness и deployed SHA подтверждены GET-проверкой. Успешная
обработка фото и рекомендации в production сообщены пользователем; повторно
отправлять фото из этой сессии не стали, чтобы не создавать production-запись.

## Production model failure and fallback

Следующие события и значения **переданы пользователем из логов Render**; raw
export/log attachment в `docs/evidence/lab6/` не предоставлен:

- primary: `provider=gigachat`, `model=GigaChat-2-Max`;
- `primary_provider_unavailable`, `failure_reason=connect_error`;
- `model_degraded_to_fallback`, `degraded=true`;
- завершённый `inspection_completed`: `provider=baseline`, `score=4`, `tokens=0`;
- в более поздних SDK логах: `Invalid credentials format`.

Это пользовательское свидетельство реального production failover, а не mock.
Основной провайдер в данный момент не работает. По инструкции пользователя
credentials и модель не исправлялись; fallback не изменялся. Секреты и значения
ключей не записывались.

## Video and freeze

Пользователь предоставил [ссылку на резервное видео в Google Drive](https://drive.google.com/file/d/1IydGhdV8umo-XAb2yEpqrlQZsNs66ZY3/view?usp=sharing).
2026-12-10 в 18:23 UTC страница предпросмотра вернула HTML с данными файла.
Само видео не воспроизводилось и не скачивалось; длительность, содержание,
доступность с устройства презентации и соответствие требованию 2–5 минут с
production URL не проверены. См. [`docs/demo/video-link.md`](../../demo/video-link.md).

Freeze объявлен 10.12.2026 в 18:36:56 UTC и опубликован в репозитории. См. [freeze-announcement.md](./freeze-announcement.md).
Auto-Deploy, по сообщению пользователя, выключен, но дату/время freeze нельзя
подставлять по времени deploy. **Минимальный срок в 24 часа выдержан.**

## Production fallback evidence

Original Render production log records copied by the
Delivery engineer are available in
[production-fallback.log](./production-fallback.log).

Observed: 2026-12-10 17:42:52–17:42:53 UTC.

Trace ID: 411b0a292ded8c126876f97445febbd6.

The primary GigaChat provider failed due to an
authentication credentials format error. The application
automatically switched to baseline-heuristic-v1 and
successfully completed the inspection with:

- degraded: true
- provider: baseline
- score: 4
- tokens: 0

This is evidence from a real production request,
not a mock test. The primary provider remains unavailable.
The records precede the final production redeployment
at 17:49:59 UTC on the same day.


## Production freeze announcement

- Announcement created: 2026-12-10 18:36:56 UTC.
- Announcement commit: `0925d93`.
- Evidence: [freeze-announcement.md](./freeze-announcement.md).
- Demo Day has not yet taken place.
- The minimum 24-hour freeze period has elapsed.
- No new production deployments are permitted until
  Demo Day is completed.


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
