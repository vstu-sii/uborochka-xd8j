# uborochka-xd8j

Уборочка — проект курса «Системы искусственного интеллекта».

## Качество и безопасность (Лабораторная 4)

- **Quality gates в CI:** `.github/workflows/quality-gates.yml` (полные evals
  на 30 кейсах, пороги, критические тесты, offline-replay атак, финальный
  вердикт). Дополнительно — `.github/workflows/evals.yml`.
- **Отчёты безопасности:** `docs/quality/security-report-1.md` (v1, ASR 15.0%)
  и `docs/quality/security-report-2.md` (v2, ASR 0.0%).
- **Тесты критических путей:** `tests/` — офлайн, без вызова модели и без
  чтения `.env`; покрывают пайплайн, лимиты, деградацию и контур безопасности.
- **Сохранение и анализ результатов:** `tests/results/`,
  `tests/analyze_results.py` (JUnit + JSON + история + сводка).
- **Langfuse:** `observability/langfuse_reporter.py` (опционально; без ключей —
  no-op, `LANGFUSE_DRY_RUN=1` — локальный outbox).

Итоговый отчёт роли: `docs/quality/lab4-report.md`.  
Инструкции по тестам и ручным evals: `tests/README.md`,
`docs/quality/test-plan.md`.
