# Отказоустойчивость: сценарии и результаты

Дата интеграционной проверки: **09.12.2026 UTC**  
Проверяемый commit приложения: `9727563b1d5d80e84688ef0ffcf9a64fa60acf9d`  
Рабочая ветка: `lab5-delivery-testing`

## Границы и окружение

Проверка выполнена локально в Docker Compose-проекте `lab5failures` с новой
PostgreSQL 16 и отдельными volumes. Production URL, PostgreSQL и GigaChat API
не использовались. Для приложения явно передавался пустой
`GIGACHAT_AUTH_KEY`; реальный ключ не нужен для этих сценариев.

В Codespaces уже подтверждена недоступность TCP между контейнерами bridge
сети. Поэтому для этого тестового проекта повторно применён только тестовый
override [`tests/load/compose.codespaces.yml`](../tests/load/compose.codespaces.yml),
направляющий подключения через `host.docker.internal:host-gateway`. Production
конфигурация не менялась.

Команда запуска:

```bash
DOCKER_BUILDKIT=0 docker compose --env-file /dev/null \
  -p lab5failures \
  -f compose.yml \
  -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml up -d --build
```

Миграции `0001_init.sql`, `0002_prototype_inspections.sql` и
`0003_usage_limits.sql` завершились успешно; контейнер `migrate` завершился с
кодом 0. FastAPI стал `healthy`, PostgreSQL — `healthy`. Prometheus, Grafana,
Loki, Tempo и Alloy запустились. Loki сначала вернул HTTP 503 на readiness при
старте, затем перешёл в ready без изменений конфигурации.

## Результаты PostgreSQL outage/recovery

Для запроса использовалось синтетическое PNG 32×32. До отказа и после
восстановления приложение выполняло реальный Pillow fallback.

| Этап | Результат |
|---|---|
| Проверочный `POST /inspection` до outage | HTTP 200, Pillow `baseline-heuristic-v1`, `tokens_used=0`, около 77.5 мс |
| `docker compose ... stop db` | Остановлена только PostgreSQL отдельного проекта |
| `GET /health` во время outage | HTTP 503, около 7.6 мс; сообщение о недоступности БД |
| `GET /live` во время outage | HTTP 200, около 2.6 мс |
| `POST /inspection` во время outage | HTTP 503, около 8.8 мс; отказ на чтении лимитов, модель не запускалась |
| До повтора после восстановления | Для тестового `maid_id`/`room_id` в `assessments` было 0 строк |
| `docker compose ... start db` | PostgreSQL приняла соединения при первой проверке `pg_isready` |
| `GET /health` после восстановления | HTTP 200 |
| Повтор того же сценария после восстановления | HTTP 200, Pillow `baseline-heuristic-v1`, около 127 мс |
| После успешного повтора | В `assessments` ровно 1 запись для тестового `maid_id`/`room_id` |

Код ответа и текст ошибки были получены из API, а не смоделированы. Prometheus
после scrape показал `up{job="uborochka"}=1`,
`database_errors_total{operation="usage"}=1` и
`http_errors_total{endpoint="/inspection",status="503"}=1`. Метрики Pillow
показали 2 успешных вызова и 0 токенов. Loki получил событие отказа:

```json
{"event":"database_unavailable","operation":"usage","error_type":"OperationalError"}
```

Grafana `/api/health` вернул HTTP 200. В Tempo найден реальный trace
`POST /inspection`; дочерний `llm.call` содержал
`provider=baseline`, `model=baseline-heuristic-v1`, `tokens=0`,
`degraded=false`. Это успешный запрос через fallback по умолчанию, а не вызов
GigaChat.

Этот конкретный outage произошёл на чтении квоты до вызова модели и записи
результата. Проверка подтвердила явный 503 и последующее сохранение ровно одной
записи при повторе. Она **не доказывает общую идемпотентность**: API не
принимает idempotency key, а неоднозначный обрыв после успешной обработки
модели или после COMMIT отдельно не тестировался.

### Воспроизведение outage

После запуска Compose из предыдущего раздела используйте тот же набор файлов и
проектное имя:

```bash
docker compose --env-file /dev/null -p lab5failures \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml stop db
curl -i http://localhost:8000/health
curl -i http://localhost:8000/live
```

Для запроса в outage используйте синтетическое изображение, созданное в памяти:

```bash
python - <<'PY'
import io
import httpx
from PIL import Image

image = io.BytesIO()
Image.new("RGB", (32, 32), (120, 130, 140)).save(image, format="PNG")
response = httpx.post(
    "http://localhost:8000/inspection",
    data={"room_id": "failure-outage-room", "maid_id": "failure-outage-user"},
    files={"photo": ("synthetic.png", image.getvalue(), "image/png")},
    timeout=15,
)
print(response.status_code, response.json())
PY
```

Затем восстановите только тестовую БД, дождитесь готовности и повторите тот же
`POST /inspection`:

```bash
docker compose --env-file /dev/null -p lab5failures \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml start db
docker compose --env-file /dev/null -p lab5failures \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml exec -T db \
  pg_isready -U uborochka -d uborochka
```

Проверка количества сохранённых строк:

```bash
docker compose --env-file /dev/null -p lab5failures \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml exec -T db \
  psql -U uborochka -d uborochka -Atc \
  "SELECT count(*) FROM assessments WHERE maid_id='failure-outage-user' AND room_id='failure-outage-room';"
```

По завершении удалите только ресурсы этого отдельного проекта:

```bash
docker compose --env-file /dev/null -p lab5failures \
  -f compose.yml -f monitoring/compose.monitoring.yml \
  -f tests/load/compose.codespaces.yml down -v
```

## GigaChat: контролируемые тесты без сети

Провайдер проверен unit-тестами с моками SDK. Реальных запросов, авторизации и
платных вызовов не выполнялось.

Настройки по умолчанию: `GIGACHAT_TIMEOUT_SECONDS=2`,
`GIGACHAT_MAX_RETRIES=1`, `GIGACHAT_RETRY_BACKOFF_SECONDS=0.1`,
`GIGACHAT_RETRY_MAX_WAIT_SECONDS=0.5`. Число повторов ограничено диапазоном
0–2; SDK generic retries отключены (`max_retries=0`), чтобы не удваивать
повторы приложения. Каждый HTTP-запрос SDK имеет timeout; общий бюджет
ограничивает время ожидания между повторными запросами. Жёсткий общий
wall-clock deadline на последовательность upload/chat/delete не задавался.

| Ошибка / исход | Проверенное поведение |
|---|---|
| Connect error / connect timeout | Ограниченный повтор; затем успех в мок-сценарии |
| HTTP 503 | Повтор в пределах числа попыток, затем успех в мок-сценарии |
| 2 повтора в детерминированном тесте | Backoff 0.12 и 0.22 с фиксированным тестовым jitter; суммарно меньше 0.5 с |
| HTTP 429 с `Retry-After` в бюджете | Повтор после указанной задержки |
| HTTP 429 с `Retry-After` выше бюджета | Не ждать сверх бюджета и не повторять |
| HTTP 500, ошибка авторизации, read timeout | Код приложения не повторяет; запрос деградирует на Pillow |
| Пустой/невалидный ответ или неверная схема | Без повтора; контролируемая ошибка провайдера и Pillow fallback |
| Primary недоступен, fallback работает | Ответ HTTP 200 с `degraded=true`, fallback-метрики и span |
| Primary и fallback недоступны | HTTP 503 вместо успешного фиктивного результата |
| Primary восстановился в следующем запросе | Повторно выбирается primary; circuit breaker не вводился |

В `gigachat==0.2.4` отдельно существует SDK-механизм обновления access token и
одного повторного authenticated request после HTTP 401. Он не покрыт моками
текущих тестов; `max_retries=0` отключает общий retry SDK, но не гарантирует
отключение этого token-refresh поведения. Некорректные credentials и реальные
ошибки авторизации с провайдером не проверялись.

Проверка тестов:

```text
python -m ruff check .                  — успешно
python -m black --check .               — успешно
python -m pytest -q                     — 48 passed
python -m pip check                     — No broken requirements found
git diff --check                        — успешно
DOCKER_BUILDKIT=0 docker build .        — успешно
```

## Пределы доказательств

- Остановка контейнера создала быстрый отказ соединения (`OperationalError`);
  зависший TCP peer / длительный connect timeout не воспроизводился. Значения
  connect, statement и lock timeout покрыты тестами конфигурации connector.
- Реальный отказ/восстановление проверен для PostgreSQL; отказ GigaChat
  проверен только через моки.
- Не проверялись production Render, production PostgreSQL, реальные
  credentials, реальные TLS-соединения с GigaChat и сетевые сбои между
  моделью и приложением.
- Host-gateway workaround меняет сетевой маршрут тестового окружения и
  влияет на latency. Результаты не являются SLO или оценкой production.
- Повтор после неудачи на preflight квоты был проверен; повтор после
  неоднозначного результата сохранения отдельно не проверялся.

Сырые компактные сведения о запуске, метриках и проверке БД сохранены в
[evidence JSON](evidence/lab5/failure-scenarios/postgres-outage.json).

После сбора результатов выполнено `docker compose ... down -v` только для
проекта `lab5failures`; его контейнеры, сеть и тестовые volumes удалены.
