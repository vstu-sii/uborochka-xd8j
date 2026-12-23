# Infrastructure review: Недельный дайджест мобильного гейминга

## Проверенная версия

Ветка `lab6-delivery`, SHA `2808a8ee0b564026d6f953b3f89d83dcb6431278`,
PR `#20`. PR head и ветка совпадают с SHA.

Тестовый status check GitHub:

- `test-and-build` и `publish` успешно завершились на двух PR runs.
- Отдельный external check `Автопроверка` имеет `ACTION_REQUIRED`.
- Значение external status не считается автоматическим доказательством ошибки
  приложения. Причина находится во внешней dispute.ru проверке и не извлекалась
  как application build/test log.

## Сильные стороны

- Разделение API, web, PostgreSQL и worker в Compose.
- Healthcheck для web, API и PostgreSQL.
- Изолированные dev/staging/production volumes и networks.
- Реализованы Prometheus metrics и OTLP traces.
- Есть Loki/Promtail/T​​empo/Prometheus/Grafana compose stack.
- Добавлены лимиты запросов, токенов и бюджета с 429 responses.
- CI валидирует Compose и собирает API/web.
- Publish job создаёт SHA-тег и environment-readable тег.
- Миграции идемпотентно создают базовые таблицы и seed demo data.

## Замечания

| Значимость | Файл и строка | Доказательство | Последствия | Исправление |
|---|---|---|---|---|
| Блокирующее | `docker-compose.yml:67-70`, `database/migrations/004_model_usage.sql:1-18` | В base init смонтированы 002/003; чистая БД не получила `model_usage` | `/api/generate` обращается к отсутствующей таблице и лимиты не работают | Смонтировать и применять 004 вместе с остальными миграциями либо миграторами при старте |
| Блокирующее | `nginx/default.conf:11-21` | `/api/` проксируется на Render URL вместо локального `api` | Локальный UI не проверяет локальную БД и зависит от external production | Локальный proxy на `api:8000`; production proxy вынести в prod override |
| Существенное | `backend/app/main.py:228-245`, `backend/requirements.txt:1-10` | Лимиты env-based реализованы, но версии зависимости не pinned | Повторная сборка может дать другой стек | Exact pins/lock с хешами |
| Существенное | `docker-compose.monitoring.yml:4,21,38,51,64` | Monitoring images имеют `latest` | Нельзя воспроизвести dashboard stack по immutable release | Pin image digest и конфиги provisioning |
| Существенное | `docker-compose.yml:4,52,61`; `docker-compose.prod.yml:4,11` | Базовые и prod images не имеют immutable digest | Staging/production не зафиксированы по содержимому образа | Publish SHA/digest и pin в production override |
| Существенное | `backend/app/main.py:56-65` | OTLP endpoint и BatchSpanProcessor включены без readiness/fallback конфигурации | При недоступном Tempo часть запуска/health может деградировать без явного режимa | Сделать exporter optional; добавить timeout и отключение non-production |
| Существенное | `backend/app/main.py:454-468` | `/api/health` зависит от PostgreSQL, отдельный liveness отсутствует | Непонятно отделить alive от DB outage | Добавить `/live` и оставить `/api/health` readiness |
| Существенное | `backend/app/main.py:417-447` | `release_daily_usage` делает update; нет транзакционного rollback всего запроса | Сбой модели может оставить частичные/неконсистентные данные | Реализация compensation или transaction/outbox |
| Мелочь | `Makefile:1-17` | `make migrate` применяет только 002/003 и повторно может конфликтовать | Базовая миграция не покрывает usage | Единая команда migrate для всех SQL и отслеживания schema |
| Мелочь | `docker-compose.dev.yml:7-8`, `.env.example:1-9`, `README.md:57-68` | Dev override требует `.env.dev`, которого нет в env example | Dev first run падает env-file missing | `.env.dev.example` и ссылка из README |
| Мелочь | `docker-compose.staging.yml:16,21`; `docker-compose.prod.yml:16,21` | Config допускает пустой `STAGING_DB_PASSWORD`/`PROD_DB_PASSWORD` | Слабая конфигурация в staging/prod | Fail-fast validation и required env files |

## Мониторинг и наблюдаемость

- Prometheus: `/metrics` и counters/histogram/gauge в `backend/app/main.py`.
- Loki/Promtail: log shipping configuration есть.
- Tempo/OTLP: SDK и spans есть в API.
- Grafana: контейнер и volumes есть, provisioning dashboard/alert правил в
  просмотренной ветке не найдено.
- Алерты: в коде есть counters и warning logger, готового Grafana alert rule
  для бюджета не найдено.
- Деградация модели: текущая модель local/demo. fallback/primary provider
  не реализован; это не воспроизводится как live incident.
- Таймаутов и retry у внешнего model provider нет, потому что реального
  provider нет.
- Лимиты реализованы в БД и 429; фактический live test blocked by API startup
  и миграцией.

## Альтернативные решения

1. **Immutable images by digest и managed DB**
   - Плюсы: воспроизводимость staging/prod, rollback по SHA.
   - Минусы: необходимость registry/Rend​​er configuration.
   - Стоимость: низкая-средняя.
2. **Flyway/Liquibase migration runner вместо entrypoint/Makefile**
   - Плюсы: ordered/trackable migrations, повторный запуск безопасен.
   - Минусы: новая зависимость и schema-history поддержка.
   - Стоимость: средняя.
3. **Centralized observability + alert rules as code**
   - Плюсы: Grafana provisioning, Loki/Tempo, fast incident response.
   - Минусы: больше кода, retention и storage.
   - Стоимость: средняя; локальный стек дешевле managed SaaS.

## Что перенять в «Уборочку»

- SHA/digest tags в CI уже близкий архитектурный паттерн.
- Отдельный `/live` и `/health` стоит сохранить как есть.
- Миграционный service лучше использовать с ordered migrations и schema table.
- Grafana provisioning стоит хранить рядом с compose.
- Сделать локальный proxy override, чтобы не обращаться к production API.
- Сохранить env-specific example файлы и fail-fast validation.

## Ограничения ревью

- Не удалось запустить рабочий HTTP flow на чистой машине.
- Не проверялись production secrets, production БД и paid API.
- Непройденный external checker не классифицирован как application failure.
