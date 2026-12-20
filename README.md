# uborochka-xd8j

Уборочка — проект курса «Системы искусственного интеллекта».

## Качество и безопасность (Лабораторная 5)

- **Финальный вердикт:** `docs/quality/final-quality-report.md` (качество) и
  `docs/quality/final-security-report.md` (безопасность).
- **Релиз:** тег `v1.0.0` → коммит `bb5b5865dfad0b8e0246039ef926950ee64d252c`;
  регрессия на теге — `docs/quality/release-regression.md`, результаты —
  `tests/evals/results/baseline_report.json`, `tests/results/`,
  `tests/security/results/attack_report_v2_release.json`.
- **Quality gates в CI:** `.github/workflows/quality-gates.yml` (5 job'ов:
  `fast-checks`, `full-evals`, `critical-tests`, `security-replay`,
  `quality-verdict`). На теге проверены локально: 76/76 тестов, критических
  56/56, evals — 8/8 порогов, replay — 0 VULNERABLE. Дополнительно —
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
