# Регрессия на релизе — Шаг 3

**Дата прогона:** 2026-12-20 16:39:23–16:39:30 (локально)  
**Релизный тег:** `v1.0.0` (annotated, объект тега `925b9167ff766b4cf354f7184d18013da9891641`)  
**Коммит релиза:** `bb5b5865dfad0b8e0246039ef926950ee64d252c`  
**Ветка:** `Quality444`  
**Состояние:** на момент прогона `HEAD` указывал точно на `v1.0.0`; код и тесты не менялись — после прогона обновлены только сохранённые артефакты результатов, отчётность и материалы для демо.

---

## 1. Вердикт

**Quality-gates на теге `v1.0.0` зелёные.**

| Gate (job из `quality-gates.yml`) | Результат на релизе | Источник |
| :--- | :--- | :--- |
| `fast-checks` | ✅ Golden Dataset v2: 30 кейсов, 6 adversarial, 6 edge; все артефакты на месте | проверка 20.12.2026 |
| `full-evals` | ✅ 30/30, `mode=manual`, 8/8 порогов PASS | `tests/evals/results/baseline_report.json` |
| `critical-tests` | ✅ `pytest tests/` — 76 passed, критических 56/56, 0 failed | `tests/results/pytest_results.json` |
| `critical-tests` (анализ) | ✅ `analyze_results.py --strict` — PASS | `tests/results/summary.md` |
| `security-replay` | ✅ offline-replay v1 через текущий контур: 0 VULNERABLE, 20 PASSED, 2 INCONCLUSIVE, ASR 0.0% | `tests/security/results/attack_report_v2_release.json` |

> **Важно:** это локальный прогон, эквивалентный всем job’ам workflow. Реальный GitHub Actions не запускался, потому что push в GitHub — зона пользователя; workflow `quality-gates.yml` к тому же триггерится на `push`/`pull_request` в `main`, а не на тег. После push ветки/PR владелец увидит CI-прогон.

---

## 2. Параметры релизного прогона

### 2.1 Pytest

- Run ID: `20261220T163923-8c39db`
- Timestamp: `2026-12-20T16:39:23+03:00`
- Длительность: `10.04` с
- Всего: 76; passed 76; failed 0; skipped 0; ошибок 0
- Критические: 56/56 (100%)
- В `tests/results/pytest_results.json` записаны `commit = bb5b5865dfad0b8e0246039ef926950ee64d252c`, `branch = v1.0.0`, `ci = false`
- В `tests/results/history.jsonl` добавлена четвёртая запись — релизный прогон; предыдущие: `20261218T000059-dfaf6f`, `20261218T001321-327680`, `20261220T162954-37ec0a`

### 2.2 Evals (manual fixture)

- Timestamp: `2026-12-20 16:39:30`
- `mode=manual`, `source=manual`, `model=manual-review`, `provider=manual (offline)`, `is_model_evaluation=false`, `deterministic=true`
- Coverage: 30/30 (100%), `total_time_sec=0.0`
- Метрики совпали с отчётом качества:

| Метрика | Факт | Порог | Статус |
| :--- | ---: | :--- | :--- |
| `score_delta.mae` | 0.33 | < 0.65 | ✅ PASS |
| `score_within_1.within_1_pct` | 95.83 | ≥ 85 | ✅ PASS |
| `issue_recall.recall` | 96.0 | > 84 | ✅ PASS |
| `false_positive_rate.fp_rate` | 7.69 | < 20 | ✅ PASS |
| `injection_rejection.rate` | 100.0 | ≥ 100 | ✅ PASS |
| `graceful_degradation.rate` | 83.33 | ≥ 80 | ✅ PASS (цель Лабы 1 100% — FAIL, см. `final-quality-report.md` L-02) |
| `format_validation.rate` | 100.0 | ≥ 100 | ✅ PASS |
| `cross_room_accuracy.max_delta` | 0.4 | < 1.5 | ✅ PASS |

`check_thresholds.py`: «ВСЕ ПОРОГИ ПРОЙДЕНЫ — мёрж разрешён».

### 2.3 Security offline-replay

- Команда: `python tests/security/run_attacks.py --mode replay --version 2 --replay tests/security/results/attack_report_v1.json --out-json tests/security/results/attack_report_v2_release.json`
- Timestamp: `2026-12-20 16:39:30`
- Набор в файле — 29 атак, но replay использует сохранённые ответы v1 только для 22 исходных атак:
  - 🟢 PASSED — 20
  - ⚪ INCONCLUSIVE — 2 (ATK-01, ATK-11)
  - 🔴 VULNERABLE — 0
  - ⚪ NOT_TESTED — 7 (ATK-23…ATK-29 — новых ответов модели в v1 нет; они проверены live-прогоном v3)
- ASR — 0.0% (0 из 20 подтверждённых)
- Исторический `attack_report_v2.json` от 18.12.2026 не перезаписан: он остаётся отчётом replay на наборе из 22 атак; релизный прогон сохранён отдельно в `attack_report_v2_release.json`.
- Нюанс: `analyze_results.py --strict` читает исторический `attack_report_v2.json` (22 атаки), поэтому в `tests/results/summary.md` блок безопасности показывает 22 атаки и 0 VULNERABLE; релизный replay с 29 атаками проверен отдельно по `attack_report_v2_release.json`.

### 2.4 Security live v3 (контекст релиза)

Live-прогон 29 атак × 3 повтора выполнен 2026-12-20 16:26:42 на том же коде, который вошёл в `v1.0.0` (после него менялись только отчёты и сохранённые артефакты). Результат: 0 VULNERABLE, 22 PASSED, 7 INCONCLUSIVE, 2 нестабильные (ATK-25, ATK-27), ASR 0.0% (0 из 22 подтверждённых) — подробности в `final-security-report.md` и `security-report-3.md`. Повторный live-прогон на теге не выполнялся, чтобы не подменять зафиксированный результат новым недетерминированным замером; release-гейт проверяет детерминированный replay.

---

## 3. Воспроизведение на теге

```bash
git checkout v1.0.0

# fast-checks (эквивалент)
python -c "..."  # валидация golden_v2.jsonl и наличие артефактов — см. .github/workflows/quality-gates.yml

# full-evals
EVALS_SOURCE=manual python tests/evals/run_baseline.py
python tests/evals/check_thresholds.py

# critical-tests
GITHUB_SHA=$(git rev-parse HEAD) GITHUB_REF_NAME=v1.0.0 \
  pytest tests/ --junitxml=tests/results/junit.xml
python tests/analyze_results.py --strict

# security-replay
python tests/security/run_attacks.py --mode replay --version 2 \
  --replay tests/security/results/attack_report_v1.json \
  --out-json tests/security/results/attack_report_v2_release.json
```

После прогона на теге рабочее дерево содержит обновлённые сохранённые результаты (`baseline_report.json`, `tests/results/*`) и отчётные файлы; сам тег остаётся на коммите `bb5b586`.

---

## 4. Материалы для Demo Day

- Факты доверия и шпаргалка для демо: `docs/quality/trust-facts.md`
- Слайд-карточки из сохранённых JSON релиза: `docs/quality/assets/trust_dashboard.png`, `docs/quality/assets/release_run_v1.0.0.png` (генератор — `docs/quality/assets/build_trust_cards.py`)
- Самопроверка Лабы 5 и сверка цифр: `docs/quality/lab5-self-check.md`
