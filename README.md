# Оценка качества уборки по фото (AI-бот)

Telegram-бот: пользователь присылает фото убранного помещения,
AI-модель анализирует чистоту/порядок и выставляет оценку от 1 до 10
с конкретными рекомендациями («протереть пыль на полке»,
«пропылесосить под кроватью»).

Целевая аудитория: клининговые службы, управляющие компании (приёмка
работы после смены)

## Статус CI

![CI](https://github.com/vstu-sii/uborochka-xd8j/actions/workflows/ci.yml/badge.svg)

## Прод

Публичный URL Render: **`https://uborochka-xd8j.onrender.com`**.
Настройки деплоя описаны в [docs/deploy.md](docs/deploy.md). При read-only
проверке 2026-12-10 `/` ответил HTTP 200 с JSON placeholder (не веб-UI),
`/health` — HTTP 200, `/live` — HTTP 404. Публичный OpenAPI не предоставил
commit SHA; связь production с релизным тегом `lab5-delivery-release-v2` не
подтверждена. Проверяйте `/health` после каждого деплоя; Render после простоя
может отвечать медленнее.

## Как поднять проект локально (dev)

Требования: Docker + Docker Compose.

```bash
cp .env.example .env
# локально секреты не нужны для baseline-эвристики; GigaChat включается отдельно
docker compose up --build
```

Для разработки и запуска тестов используется Python 3.14.2 и dev-lock:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.txt
python -m pytest -q
```

Для production-образа Docker устанавливает только зависимости из
`requirements.txt` с проверкой хешей. Исходные ограничения прямых зависимостей
находятся в `requirements.in`; генерация lock-файлов описана в
[`docs/release.md`](docs/release.md).

Миграции БД применяются при старте. Интерфейс: `http://localhost:8000`,
API документация: `http://localhost:8000/docs`, health-check —
`http://localhost:8000/health`; liveness без проверки БД —
`http://localhost:8000/live`. Фото отправляются в `POST /inspection`
и сведения о проверке сохраняются в PostgreSQL. Загруженные изображения
не сохраняются.

По умолчанию анализ выполняет baseline-эвристика (Pillow); это ограниченная
эвристическая оценка, а не профессиональная приёмка качества. Чтобы включить
primary-модель GigaChat-2-Max, задайте `GIGACHAT_AUTH_KEY`; при достижении 80%
дневного токенного лимита или ошибке провайдера применяется baseline-fallback.
Имя модели можно переопределить через `GIGACHAT_MODEL`.

Время подъёма окружения должно быть < 10 минут. Если дольше — это баг,
заводи issue.

## Структура репозитория

```
.
├── src/                    # код приложения
│   ├── main.py              # FastAPI-приложение и API оценки
│   ├── bot/                  # совместимый package; webhook — в backend/telegram.py
│   └── vision/                # обёртка над AI-моделью для анализа фото
├── compose.yml              # API, PostgreSQL и миграции
├── compose.staging.yml      # изолированный staging поверх локального Compose
├── backend/                 # лимиты, guards, модельные провайдеры, метрики
├── monitoring/              # Prometheus, Loki, Tempo, Alloy, Grafana
├── docs/
│   ├── deploy.md            # CI/CD, Render и откат
│   ├── environments.md      # local/staging/prod
│   ├── lab4-delivery.md     # DoD и команды проверки Lab 4
│   ├── release.md           # lockfiles и подготовка релиза
│   └── agent-workflow.md    # отчёт DELIVERY
├── .github/
│   ├── workflows/ci.yml     # CI на PR и push
│   ├── workflows/deploy.yml # проверки, сборка и автодеплой
│   └── workflows/rollback.yml
│   └── PULL_REQUEST_TEMPLATE.md
├── Dockerfile                # прод-образ
├── requirements.in           # прямые production-зависимости
├── requirements.txt
├── requirements-dev.in       # прямые dev/CI-зависимости
├── requirements-dev.txt
├── .env.example
└── README.md
```

## Команда

| Роль | Имя | Зона ответственности |
|---|---|---|
| Product / VO |Малеев Егор | Область и границы, требования, чек-лист приёмки |
| AI Engineer |Лукьянова Екатерина | Логика оценки поверх модели, промпты, качество ответа |
| Delivery |Лопушкова Арина | Репозиторий, CI/CD, деплой, прод с первой недели |
| Quality & Safety |Земляная Мария | Критерии успеха, проверяемость, защита от инъекций через фото |

## Как контрибьютить

1. Ветка от `main`: `feature/<короткое-описание>` или `fix/<короткое-описание>`
2. PR по шаблону из `.github/PULL_REQUEST_TEMPLATE.md`
3. CI (lint, format, build) обязателен для мёржа
4. Секреты — только в игнорируемом `.env`, GitHub Secrets или Render env vars,
   никогда не коммитить в код

## Lab 4: staging и мониторинг

Staging поднимается теми же сервисами Compose, но с отдельными БД, томом и
портами:

```bash
cp .env.staging.example .env.staging
docker compose -f compose.yml -f compose.staging.yml up --build
```

Для локального мониторинга:

```bash
docker compose -f compose.yml -f monitoring/compose.monitoring.yml up --build
```

Grafana: <http://localhost:3000> (`admin` / `change-me` только для локального
стека). Описание dashboard, лимитов, CI/CD и того, что ещё требует ручной
проверки: [docs/lab4-delivery.md](docs/lab4-delivery.md).

## Lab 5: Delivery — Testing Deliverables

Сводный статус артефактов Delivery, результаты проверок и ограничения:
[docs/lab5-delivery.md](docs/lab5-delivery.md). Документ отдельно отмечает
незакрытые требования других ролей и не объявляет всю Lab 5 завершённой.

## Lab 6: локальное демо

Изолированный demo stack использует свои database, volume и host ports; он не
подключается к Render. Для демонстрации интерфейса используйте его локальный UI
на `http://localhost:18000`. Запуск, тестовые фото, demo IDs и безопасное
заполнение или сброс описаны в
[scripts/demo-seed/README.md](scripts/demo-seed/README.md). Команда `seed`/`reset`
принимает только loopback URL к базе `uborochka_demo` пользователем
`uborochka_demo` и удаляет только записи `demo-lab6:*`.

План отказов, резервный сценарий на 2–3 минуты и инструкция записи видео:
[план Б](docs/demo/plan-b.md),
[резервный сценарий](docs/demo/fallback-demo.md),
[инструкция видео](docs/demo/video-recording.md).
Telegram webhook, `/start`, приём фото и безопасная регистрация:
[инструкция Telegram](docs/demo/telegram.md). Webhook вызывает существующий
inspection flow, поэтому сохраняет guards, лимиты, выбор модели и PostgreSQL.
Live Telegram credentials в проверочном окружении отсутствуют; webhook нельзя
регистрировать до разрешённого деплоя версии с этой реализацией.
Результаты проверки и текущий статус production:
[evidence Lab 6](docs/evidence/lab6/delivery-check.md).
