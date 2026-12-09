# Подготовка релиза Lab 5

## Зафиксированная версия приложения

- Python: **3.14.2** локально, в CI и в Docker runtime.
- Primary: провайдер `gigachat`, модель `GigaChat-2-Max`, SDK
  `gigachat==0.2.4`.
- Fallback: Pillow `baseline-heuristic-v1`.
- Direct production dependencies заданы в [`requirements.in`](../requirements.in),
  их разрешённый runtime-граф закреплён в
  [`requirements.txt`](../requirements.txt).
- Dev/CI direct dependencies заданы в
  [`requirements-dev.in`](../requirements-dev.in), полный dev-граф —
  [`requirements-dev.txt`](../requirements-dev.txt).
- В обоих lock-файлах закреплены точные версии транзитивных зависимостей и
  хеши артефактов. Docker/CI устанавливают пакеты с `--require-hashes`.

Проект использует только **pip-tools** для подготовки lock-файлов; второго
менеджера пакетов или конкурирующего lockfile нет. `requirements.txt` —
production lock, `requirements-dev.txt` — самостоятельный dev/CI lock,
содержащий тот же production-граф и дополнительные инструменты. Сценарии
`tests/load/` не требуют отдельного lock: их runner использует `httpx` и
Pillow из production-зависимостей; контейнер mock-провайдера строится тем же
Dockerfile.

Прямые production-версии сохранены без обновления, кроме Pillow: ранее
допустимый диапазон `>=12,<13` сужен до проверенного `12.3.0`. Прямые
dev-версии также сохранены: Ruff `0.6.9`, Black `24.8.0`, pytest `8.3.3`.
Остальные версии, не закреплённые раньше, разрешены pip-tools и записаны с
хешами в lock-файлах. Для `gigachat==0.2.4` проверена установка и работа
моков на Python 3.14.2; реальный сетевой вызов не выполнялся.

## Обновление lock-файлов

Используйте Python 3.14.2 и версию генератора **pip-tools 7.7.0**:

```bash
python -m pip install pip-tools==7.7.0
pip-compile --generate-hashes --resolver=backtracking \
  --output-file=requirements.txt requirements.in
pip-compile --generate-hashes --resolver=backtracking \
  --output-file=requirements-dev.txt requirements-dev.in
```

Сначала обновляйте production lock, затем dev lock. Изменения разрешённых
версий в сгенерированных файлах проверяйте review и полным тестовым прогоном.
Для намеренного обновления всего графа используйте `--upgrade`, отдельно
проверьте совместимость SDK GigaChat и не меняйте `gigachat==0.2.4` без
необходимости и регрессионной проверки. Не создавайте lock через `pip freeze`.

## Чистая установка и запуск

Локальная разработка и тесты:

```bash
python --version  # ожидается Python 3.14.2
python -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.txt
python -m pip check
python -m ruff check .
python -m black --check .
python -m pytest -q
```

Production-зависимости в Docker устанавливаются из hash-locked
`requirements.txt`:

```bash
docker build --pull --no-cache .
docker compose up --build
```

Staging и локальный monitoring сохраняют существующие Compose overrides:

```bash
docker compose -f compose.yml -f compose.staging.yml config
docker compose -f compose.yml -f monitoring/compose.monitoring.yml config
```

Для API с GigaChat требуется секрет `GIGACHAT_AUTH_KEY`; без него используется
Pillow fallback. Настраиваемые переменные: `GIGACHAT_MODEL` (по умолчанию
`GigaChat-2-Max`), `GIGACHAT_CA_BUNDLE_FILE` (необязательный CA bundle),
`GIGACHAT_TIMEOUT_SECONDS` (2 секунды), `GIGACHAT_MAX_RETRIES` (1; допустимо
0–2), `GIGACHAT_RETRY_BACKOFF_SECONDS` (0.1) и
`GIGACHAT_RETRY_MAX_WAIT_SECONDS` (0.5). В запросе модели используются
`max_tokens=500` и `temperature=0.1`; TLS-проверка включена. Конкретную
неизменяемую ревизию весов GigaChat провайдер/API не предоставляет: фиксируется
идентификатор `GigaChat-2-Max`, но поставщик может обновить его модельную
ревизию. Fallback идентификатор —
`baseline-heuristic-v1` ([реализация](../backend/providers.py)).

Для рабочего окружения также задаются `DATABASE_URL`, `APP_ENV`,
`INSPECTION_API_KEY`, `DAILY_REQUEST_LIMIT`, `DAILY_TOKEN_LIMIT` и
`MONTHLY_BUDGET_USD`. Для мониторинга при необходимости задаются
`METRICS_TOKEN` и `OTEL_EXPORTER_OTLP_ENDPOINT`. Секреты передаются через
локальный `.env`, GitHub Secrets или Render settings, не через Git.

## Версии контейнеров

Все используемые Docker images закреплены за версионным тегом и digest
multi-platform manifest index; `latest` не используется.

| Компонент | Версия | Digest |
|---|---|---|
| Python runtime | `3.14.2-slim-bookworm` | `sha256:e87711ef5c86aaeaa7031718a69db79d334d94c545c709583f651b8185870941` |
| PostgreSQL | `16.15-alpine` | `sha256:aa6cb33cf4c19c765cefcf48d96176258800870a9a1e930ad126200f9d825139` |
| Prometheus | `v2.55.1` | `sha256:2659f4c2ebb718e7695cb9b25ffa7d6be64db013daba13e05c875451cf51b0d3` |
| Grafana | `11.3.1` | `sha256:fa801ab6e1ae035135309580891e09f7eb94d1abdbd2106bdc288030b028158c` |
| Loki | `3.2.1` | `sha256:09a53b4a4ff81ffcd8f13886df19d33fac7a8d3aaf952e3c7e66cbade5b2fc31` |
| Tempo | `2.6.1` | `sha256:ef4384fce6e8ad22b95b243d8fc165628cda655376fd50e7850536ad89d71d50` |
| Alloy | `v1.5.1` | `sha256:01a63f4e032ce54ee94b22049bc27f597e74f85566478c377f4b5c7f020c1eb3` |

Теги и digest проверены через Docker registry. PostgreSQL закреплён за patch
версией `16.15` — той же, что была доступна в предыдущем тестовом окружении;
версии Prometheus/Grafana/Loki/Tempo/Alloy не обновлялись. Digest index
позволяет Docker выбрать соответствующий manifest платформы; фактические
чистые build/load проверки выполнены на Linux amd64.

## Релизный тег

Официальная роль Lab 5 требует Git tag и lock-файлы, но не задаёт точный
формат имени тега. Первый тег `lab5-delivery-release` опубликован на commit
`715704c0ba575d9fc99596fcdd4e179586553622`. Его CI остановился на setup-python:
`ubuntu-latest` выбрал Ubuntu 26.04, где `actions/setup-python@v5` не нашёл
Python 3.14.2. Тег сохранён неизменным. После фикса runner на Ubuntu 24.04
проверенная версия будет помечена новым тегом `lab5-delivery-release-v2`.

После успешных PR checks создать и опубликовать аннотированный тег:

```bash
git rev-parse HEAD
git tag -a lab5-delivery-release-v2 -m "Lab 5 Delivery: testing, reliability and reproducible release"
git push origin lab5-delivery-release-v2
```

CI проверяет теги `lab5-*`, включая новый release tag. Production deployment
workflow запускается только при push в `main`; Git tag не запускает deployment.
Изменение runner в deploy verification не запускает deployment. Merge и
production deployment этим шагом не выполняются.

## Ограничения воспроизводимости

- Внешняя ревизия весов по модели-алиасу `GigaChat-2-Max` не фиксируется
  приложением; воспроизводимы SDK, идентификатор и параметры запроса, но не
  изменения на стороне поставщика.
- Время провайдера и сетевой маршрут до GigaChat не воспроизводятся; здесь
  проверялись только моки, без API key.
- Успешная hash-установка проверена на Python 3.14.2/Linux amd64. Другие
  платформы имеют хеши артефактов, но отдельно не прогонялись.
- GitHub-hosted runner и версии используемых GitHub Actions остаются под
  управлением GitHub; приложение, Python runtime и внешние container images
  закреплены отдельно.
- В Codespaces межконтейнерный TCP ограничен. Интеграционный smoke использовал
  тестовый host-gateway override; production-сеть и её безопасность не
  менялись.
