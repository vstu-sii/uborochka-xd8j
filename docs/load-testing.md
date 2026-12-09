# Нагрузочное тестирование

## Цель и тестируемая версия

Проверен основной пользовательский сценарий `POST /inspection`: загрузка
изображения, guards и лимиты, анализ фото, учёт токенов и запись результата в
PostgreSQL. Тестировались и реальная Pillow-эвристика, и локальный mock primary
provider. `/health` использовался только для проверки готовности.

- Дата испытаний: **09.12.2026 UTC**.
- Commit приложения: `75455b0cd84a7986659b787ae99b2a977fc6c650`.
- Ветка: `lab5-delivery-testing`.
- Генератор нагрузки: собственный ограниченный async runner на `asyncio` и
  `httpx==0.28.1`; отдельный Locust/k6 не устанавливался.
- Хост Codespaces: Python 3.14.2, 2 логических CPU, 7.8 GiB RAM; свободно около
  4.3 GiB перед запуском. Docker 29.8.0, Compose v5.5.1.
- Образ приложения собирается из существующего Dockerfile (`python:3.12-slim`,
  фактический CPython 3.12.16); генератор нагрузки работал на Python 3.14.2.
- Тестовое изображение: синтетический шум Pillow, PNG 320×320, 147 006 байт,
  без персональных данных.

При первом запуске тестовый mock launcher завершился с
`ModuleNotFoundError: No module named 'src'`: запуск файла из bind mount менял
`sys.path`. Команда override была исправлена на `PYTHONPATH=/app`, после чего
mock-проект был пересоздан с чистой БД и recorded-профиль выполнен повторно.
В итоговых данных только успешный повторный запуск.

Для тестов использовались отдельные Compose-проекты
`lab5load-fallback`, `lab5load-mock` и `lab5load-limits`, каждый со своим
PostgreSQL volume. Production URL и production PostgreSQL не использовались.
Ключ GigaChat отсутствовал; внешний вызов модели не выполнялся. Все созданные
тестовые Compose-проекты и volumes остановлены и удалены после испытаний.

Известное ограничение Codespaces воспроизвелось: app и migrate обращались к
опубликованному порту PostgreSQL через `host.docker.internal:host-gateway`.
Изменения production Compose не вносились; override для этого обхода находится
в [compose.codespaces.yml](../tests/load/compose.codespaces.yml). Host-gateway и
публикация портов могут добавлять сетевую латентность, поэтому измерения не
переносятся напрямую на обычную Docker bridge-сеть или Render.

## Инструмент, сценарии и критерии

Runner отправляет multipart `POST /inspection` с `room_id`, отдельным
`maid_id` для каждого виртуального пользователя и PNG-фото. Это измеряет полный
путь через API и PostgreSQL, а не только readiness endpoint. Каждый уровень
основного профиля работал 60 секунд, с паузой 0.5 секунды между запросами одного
пользователя; уровни запускались последовательно. Максимум — 2 500 запросов на
уровень. Runner записывает статусы, latency, RPS, provider/model, degraded,
Docker CPU/RAM и дельты `pg_stat_database`; 5-секундные buckets сохранены в CSV.

До испытаний приняты следующие критерии:

- p95 latency не выше 2 секунд;
- неожиданные ошибки менее 1%; HTTP 429 учитываются отдельно как ожидаемые
  отказы лимита;
- на ступени не должно быть HTTP 5xx или таймаутов;
- остановить повышение нагрузки при CPU контейнера 150% или RAM 1 536 MiB.

### Pillow fallback

Использовался production Pillow fallback `baseline-heuristic-v1`, без ключа
GigaChat. Дневные лимиты в этом изолированном проекте были подняты, чтобы они не
искажали throughput; отдельный тест штатного лимита приведён ниже.

| Пользователи | Факт. длительность, с | Запросы / 200 | 429 | RPS | Средняя, мс | p50, мс | p95, мс | p99, мс | Неожид. ошибки | CPU max app/db, % | RAM max app/db, MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 60.73 | 105 / 105 | 0 | 1.73 | 72.9 | 69.1 | 98.5 | 125.7 | 0% | 17.10 / 10.71 | 76.1 / 38.9 |
| 5 | 60.44 | 512 / 512 | 0 | 8.47 | 86.6 | 70.4 | 175.9 | 313.0 | 0% | 36.24 / 35.78 | 78.1 / 39.7 |
| 10 | 61.16 | 813 / 813 | 0 | 13.29 | 240.4 | 216.6 | 515.0 | 786.0 | 0% | 49.49 / 55.57 | 85.9 / 42.1 |
| 25 | 61.84 | 888 / 888 | 0 | 14.36 | 1 208.7 | 1 199.3 | 1 684.2 | 1 705.1 | 0% | 53.85 / 56.21 | 94.5 / 40.0 |
| 50 | 63.27 | 888 / 888 | 0 | 14.04 | 3 005.2 | 2 954.9 | 3 805.9 | 4 231.6 | 0% | 54.50 / 58.45 | 100.6 / 41.5 |

Профиль прошёл SLO до 25 пользователей. На 50 пользователях p95 превысил 2
секунды, поэтому runner остановил эскалацию и уровень 100 не запускался.
Пропускная способность уже почти не росла: 14.36 RPS на 25 против 14.04 RPS на
50. HTTP 5xx, таймаутов и deadlock PostgreSQL не было. На пятиминутном soak при
10 пользователях обработано 4 124 запроса: 13.72 RPS, p95 402.3 мс, p99
530.2 мс, неожиданных ошибок 0%; `pg_stat_database` показал 33 174 commits,
0 rollbacks и 0 deadlocks.

### Mock primary provider GigaChat

Тестовый ASGI launcher подменяет только primary provider и вызывает существующий
instrumentation wrapper приложения, поэтому проверяются labels метрик и span
`llm.call`; никакой сетевой вызов SDK не выполняется. Каждый mock-вызов
синхронно задерживается ровно на **50 мс**. Это фиксированная искусственная
задержка для проверки поведения sync provider-пути, а не замер и не прогноз
latency GigaChat.

| Пользователи | Факт. длительность, с | Запросы / 200 | 429 | RPS | Средняя, мс | p50, мс | p95, мс | p99, мс | Неожид. ошибки | CPU max app/db, % | RAM max app/db, MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 60.79 | 97 / 97 | 0 | 1.60 | 120.1 | 115.4 | 142.1 | 197.5 | 0% | 18.58 / 11.27 | 59.5 / 26.7 |
| 5 | 62.58 | 468 / 468 | 0 | 7.48 | 143.2 | 122.8 | 228.0 | 503.9 | 0% | 33.80 / 33.40 | 61.4 / 28.6 |
| 10 | 61.69 | 527 / 527 | 0 | 8.54 | 648.3 | 633.6 | 794.1 | 949.4 | 0% | 26.05 / 37.83 | 72.4 / 28.9 |
| 25 | 61.76 | 530 / 530 | 0 | 8.58 | 2 381.2 | 2 340.0 | 2 957.0 | 3 090.7 | 0% | 30.18 / 37.36 | 78.2 / 29.1 |

При 10 пользователях SLO соблюдён, при 25 — нарушен по p95, после чего
повышение остановлено. Метрики приложения и Prometheus содержали
`provider="gigachat", model="GigaChat-2-Max"`: 1 645 вызовов и 60 865 mock
tokens, включая короткий metrics-smoke перед матрицей. Эти числа подтверждают
instrumentation, а не использование или throughput реальной модели.

### Ограничение запросов, резкий рост и восстановление

Отдельный проект запускался с `LOAD_DAILY_REQUEST_LIMIT=5`, одним общим тестовым
пользователем, 12 конкурентными клиентами и максимумом 20 запросов. Получено
**5 HTTP 200 и 15 ожидаемых HTTP 429**, неожиданных ошибок, 5xx и таймаутов —
0. Prometheus вернул `sum(limit_triggers_total) = 15`, а также 5 успешных и
15 ограниченных запросов. Измерения сохранены в
[результатах лимита](./evidence/lab5/load-testing/limits/summary.json) и
[Prometheus sample](./evidence/lab5/load-testing/limits/prometheus-sample.json).

Переход с 25 прямо на 50 пользователей в fallback-профиле служил резким
увеличением нагрузки; при снижении до 5 пользователей latency вернулась ниже
SLO: 236 успешных запросов за 30 секунд, 7.73 RPS, p95 329.2 мс, ошибок 0%.
Это восстановление укладывается в критерий, но p95 был выше исходной ступени
5 пользователей (175.9 мс), поэтому полного возврата к исходному latency не
утверждаем.

## Графики и исходные данные

![RPS по concurrency](./evidence/lab5/load-testing/rps.svg)

![p95 latency по concurrency](./evidence/lab5/load-testing/latency-p95.svg)

- [Все исходные JSON/CSV и графики](./evidence/lab5/load-testing/)
- [Pillow matrix](./evidence/lab5/load-testing/pillow/summary.json),
  [5-секундные buckets](./evidence/lab5/load-testing/pillow/timeseries.csv),
  [Prometheus sample](./evidence/lab5/load-testing/pillow/metrics-sample.json)
- [Pillow recovery](./evidence/lab5/load-testing/pillow/recovery/summary.json)
- [Pillow 5-minute soak](./evidence/lab5/load-testing/pillow/soak/summary.json)
- [GigaChat mock matrix](./evidence/lab5/load-testing/mock-gigachat/summary.json),
  [Prometheus sample](./evidence/lab5/load-testing/mock-gigachat/metrics-sample.json)
- [Limit matrix](./evidence/lab5/load-testing/limits/summary.json)

Prometheus и Grafana health endpoints проверены; scrape target `uborochka` был
`up`. У Prometheus прочитаны model counters и counter лимитов. Во время
испытаний сервисы Loki, Tempo и Alloy запускались, но их API, содержимое
дашборда, отдельные trace spans и доставка каждой записи лога этим нагрузочным
прогоном не проверялись.

## Воспроизведение

Команды выполняются из корня репозитория. `/dev/null` не позволяет Compose
загрузить локальный `.env`; `GIGACHAT_AUTH_KEY` внутри тестового app задан
пустым. Проектные имена дают отдельные volumes. Codespaces override подключать
только для тестов:

```bash
DOCKER_BUILDKIT=0 docker compose --env-file /dev/null \
  -p lab5load-fallback \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml up -d --build

python tests/load/run_load.py \
  --scenario pillow-fallback \
  --output-dir docs/evidence/lab5/load-testing/pillow \
  --project lab5load-fallback \
  --levels 1,5,10,25,50,100 --duration 60 --think-time 0.5 \
  --timeout 15 --user-prefix pillow --max-requests 2500
```

Для mock добавить `-f tests/load/compose.mock-gigachat.yml`; задержка по
умолчанию — 0.05 секунды. Для теста лимита перед `docker compose` задать
`LOAD_DAILY_REQUEST_LIMIT=5`, затем запустить runner с
`--levels 12 --duration 10 --think-time 0 --shared-user lab5-limit-user
--max-requests 20`. По окончании каждого проекта:

```bash
docker compose --env-file /dev/null -p lab5load-fallback \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml down -v
```

Подставляйте имя проекта, использованное при запуске. Скрипты находятся в
[tests/load/](../tests/load/).

## Выводы и ограничения

- Подтверждённая максимальная SLO-соответствующая ступень в этом окружении:
  **25 concurrent users для Pillow fallback** и **10 для 50 ms mock**.
  Проверены соответственно 50 и 25 пользователей, на этих уровнях p95 нарушил
  SLO. Это не доказательство hard capacity системы и не рекомендация по
  production concurrency.
- В fallback пропускная способность вышла на плато около 14 RPS между 25 и 50
  пользователями, при этом CPU контейнеров не превысил 58.45%, а их RAM —
  100.6 MiB. Это указывает на последовательную работу/ожидание внутри
  обработчика, а не на исчерпание всей RAM или CPU Codespaces. В `async` route
  вызываются синхронные image, provider и PostgreSQL функции; подтверждение
  конкретного bottleneck требует отдельного профилирования. Практичные
  направления оптимизации — вынести блокирующие операции из event loop,
  измерить connection/transaction time PostgreSQL и отдельно проверить
  многопроцессный deployment.
- Mock profile медленнее из-за фиксированного блокирующего 50 ms mock-вызова.
  Нельзя экстраполировать его на GigaChat-2-Max.
- Не запускались 100 пользователей: ступени 50 (fallback) и 25 (mock) уже
  нарушили p95 критерий. Реальный GigaChat, production Render и внешний
  пользовательский трафик не испытывались.
- Host-gateway workaround, Codespaces shared host и отличие Python runtime
  контейнера (3.12) от runner (3.14) ограничивают переносимость цифр. Настройки,
  маршруты и latency production Render могут отличаться.
