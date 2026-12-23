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

Публичный URL Render: **[uborochka-xd8j.onrender.com](https://uborochka-xd8j.onrender.com)**.
Read-only проверки 2026-12-23 подтвердили UI, `/health` и `/live`; health
сообщает SHA `9a18d638749d7bcd7a621bdf20ab373fa677738b`, совпадающий с
аннотированным тегом [`lab6-delivery-release`](docs/evidence/lab6/production-release.md).
Render deployment остаётся `Live`; production `/live` доступен. Production
logs могут показывать GigaChat fallback с `degraded=true`; подробности,
provenance и ограничения приведены в
[production evidence](docs/evidence/lab6/production-release.md). GigaChat
primary сейчас не работает; его credentials не исправлялись.

## Как поднять проект локально (dev)

Требования: Docker + Docker Compose.

```bash
cp .env.example .env
# локально секреты не нужны для baseline-эвристики; GigaChat включается отдельно
docker compose up --build
```

Для чистой машины без кеша используйте отдельный project/volume и проверяйте
Compose перед запуском:

```bash
docker compose -p uborochka-local -f compose.yml config --quiet
docker compose -p uborochka-local -f compose.yml up -d --build
docker compose -p uborochka-local -f compose.yml ps
curl --fail --max-time 10 http://localhost:8000/health
curl --fail --max-time 10 http://localhost:8000/live
```

Если Docker daemon падает BuildKit шагом
`failed to prepare ... parent snapshot`, можно временно использовать legacy
builder на локальной машине:

```bash
DOCKER_BUILDKIT=0 docker compose -p uborochka-local -f compose.yml up -d --build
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

## Lab 6: Demo Day — Delivery

Production URL и deployed release описаны выше; read-only evidence, DoD и
ограничения собраны в [docs/evidence/lab6/delivery-check.md](docs/evidence/lab6/delivery-check.md).
План Б и сценарий выступления: [docs/demo/plan-b.md](docs/demo/plan-b.md).
Ссылка на видео-бэкап в Google Drive добавлена в
[docs/demo/video-link.md](docs/demo/video-link.md); страница предпросмотра
ответила, но воспроизведение и длительность не проверены. Время объявления
freeze в доступном контексте отсутствует, поэтому истечение 24 часов не
заявляется.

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
inspection flow, поэтому сохраняет guards,
лимиты, выбор модели и PostgreSQL. Реализация webhook включена в production
версию, но Telegram bot не запускался, live secrets и регистрация webhook не
проверялись.
Результаты проверки и текущий статус production:
[evidence Lab 6](docs/evidence/lab6/delivery-check.md).

## Lab 7: рецензирование Delivery

Итоги рецензирования чужого проекта и проверка собственного релиза:
[docs/lab7-delivery.md](docs/lab7-delivery.md).

Проверенный внешний проект:
[Недельный дайджест мобильного гейминга](https://github.com/vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe),
ветка `lab6-delivery`, SHA `2808a8ee0b564026d6f953b3f89d83dcb6431278`.
Рецензия и доказательства находятся в
[reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/](reviews/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/).
README fix отправлен пользователем вручную:
[PR #21 рецензируемого репозитория](https://github.com/vstu-sii/nedelnyy-daydzhest-mobilnogo-geyminga-wthe/pull/21),
изменён только README.md.

Для воспроизводимого запуска без production секретов используйте
`.env.example`, фиксированный PostgreSQL digest и hash-lock
`requirements.txt`. README-команды запуска и проверки образуют единую точку
старта; production URL не подменяет изолированный локальный Compose.

Выпускной source archive собирается из Git tree без `.env`, `.venv`,
пользовательских данных и временных review-клонов:

```bash
mkdir -p dist
git archive --format=tar HEAD | gzip -n > dist/uborochka-final-source.tar.gz
sha256sum dist/uborochka-final-source.tar.gz
```

Фактический isolated full-check с tag `final` и Pillow baseline сохранён в
[docs/evidence/lab7/final-tag-fullcheck.md](docs/evidence/lab7/final-tag-fullcheck.md).
