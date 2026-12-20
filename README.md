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

Публичный URL: **`https://uborochka-xd8j.onrender.com`**
Что это за URL: health-check эндпоинт FastAPI-обвязки бота
(см. `docs/deploy.md`) — подтверждает, что сервис живой и задеплоен.

## Как поднять проект локально (dev)

Требования: Docker + Docker Compose.

```bash
cp .env.example .env
# заполнить .env реальными значениями (токен бота, ключ AI-модели)
docker compose -f docker-compose.dev.yml up --build
```

Сервис поднимется на `http://localhost:8000`, health-check —
`http://localhost:8000/health`.

Время подъёма окружения должно быть < 10 минут. Если дольше — это баг,
заводи issue.

## Структура репозитория

```
.
├── src/                    # код приложения
│   ├── main.py              # FastAPI-приложение (health-check, webhook)
│   ├── bot/                  # логика Telegram-бота
│   └── vision/                # обёртка над AI-моделью для анализа фото
├── docs/
│   └── deploy.md            # как задеплоить прод
├── .github/
│   ├── workflows/ci.yml     # lint + format + build на каждый PR
│   └── PULL_REQUEST_TEMPLATE.md
├── docker-compose.dev.yml   # dev-окружение одной командой
├── Dockerfile                # прод-образ
├── requirements.txt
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
4. Секреты — только в `.env` (в `.gitignore`), никогда не коммитить в код

## Качество и безопасность (Лабораторная 5)

- **Финальный вердикт:** `docs/quality/final-quality-report.md` (качество) и
  `docs/quality/final-security-report.md` (безопасность).
- **Релиз:** финальный тег `v1.0.1` (annotated, объект `1177bc72e5af649ee4a188d4c10098843bf16a32`)
  → merge-коммит `7cd06ed288cbc19b82ddfe0dde5b90661468bc54` (PR #17 влит в `main`);
  `Quality Gates` на теге — run
  [`50640112285`](https://github.com/vstu-sii/uborochka-xd8j/actions/runs/50640112285),
  **5/5 job'ов success**. Исходный тег `v1.0.0` → `bb5b5865…` (локальный прогон на теге).
  Регрессия — `docs/quality/release-regression.md`, доказательства —
  `docs/quality/assets/release_v1.0.1_run.json`,
  `docs/quality/assets/quality_gates_run.json`, результаты —
  `tests/evals/results/baseline_report.json`, `tests/results/`,
  `tests/security/results/attack_report_v2_release.json`.
- **Ветка сдачи:** `Quality55555` (указывает на `0aa66ff`, совпадает с `main` после merge PR #17 и docs-only PR #19); новая PR-ветка — `Quality5555555555` (от `0aa66ff`).
- **Quality gates в CI:** `.github/workflows/quality-gates.yml` (5 job'ов:
  `fast-checks`, `full-evals`, `critical-tests`, `security-replay`,
  `quality-verdict`). Workflow запускается на `pull_request`/`push` в `main`,
  на теги `v*` и вручную (`workflow_dispatch`). Реальный прогон на PR #17
  (коммит `8610d2c`): run
  [`50638754681`](https://github.com/vstu-sii/uborochka-xd8j/actions/runs/50638754681)
  — **5/5 job'ов success**; доказательство —
  `docs/quality/assets/quality_gates_run.json`. Дополнительно —
  `.github/workflows/evals.yml`.
- **Безопасность:** `docs/quality/security-report-1.md` (v1 live, ASR 15.0%),
  `docs/quality/security-report-2.md` (v2 replay, ASR 0.0%),
  `docs/quality/security-report-3.md` (v3 live, 29 атак, ASR 0.0% на 22
  подтверждённых, 7 INCONCLUSIVE).
- **Факты доверия для Demo Day:** `docs/quality/trust-facts.md` + материалы для
  слайдов `docs/quality/assets/trust_dashboard.png`,
  `release_run_v1.0.0.png`, `semester_evals_dynamics.png`,
  `security_asr_dynamics.png`.
- **Самопроверка Лабы 5:** `docs/quality/lab5-self-check.md`.
- **Тесты критических путей:** `tests/` — офлайн, без вызова модели и без
  чтения `.env`; покрывают пайплайн, лимиты, деградацию и контур безопасности.
- **Сохранение и анализ результатов:** `tests/results/`,
  `tests/analyze_results.py` (JUnit + JSON + история + сводка).
- **Langfuse:** `observability/langfuse_reporter.py` (опционально; без ключей —
  no-op, `LANGFUSE_DRY_RUN=1` — локальный outbox). Три трейса подтверждены
  18.12.2026; v3-trace 20.12.2026 не подтверждён из-за `403 Forbidden`.

Отчёт Лабы 4: `docs/quality/lab4-report.md`.  
Инструкции по тестам и ручным evals: `tests/README.md`,
`docs/quality/test-plan.md`.
