# Лабораторная 4 — QUALITY & SAFETY: итоговый отчёт

Роль: **QUALITY & SAFETY**  
Ветка: `lab4-quality-infrastructure`  
Заголовок PR: `Lab4: Quality & Safety — Infrastructure Deliverables`

## 1. Артефакты роли

| Артефакт | Файл | Статус |
| :--- | :--- | :--- |
| Quality-gates в CI | `.github/workflows/quality-gates.yml`, `.github/workflows/evals.yml` | готово |
| Отчёт безопасности v1 | `docs/quality/security-report-1.md` | готово |
| Тесты критических путей | `tests/` | готово |
| Отчёт безопасности v2 | `docs/quality/security-report-2.md` | готово |
| Принятые риски | `docs/quality/accepted-risks.json` | RISK-001 закрыт, активных рисков нет |
| Ручные evals | `tests/evals/manual_predictions.jsonl` | 30/30 кейсов |
| Сохранение и анализ результатов | `tests/results/`, `tests/analyze_results.py` | готово |
| Вывод в Langfuse | `observability/langfuse_reporter.py` | готово (live / dry-run / disabled) |

## 2. Quality Gates

`quality-gates.yml` содержит блокирующие job’ы:

1. **fast-checks** — валидация Golden Dataset v2 и наличие всех артефактов.
2. **full-evals** — `EVALS_SOURCE=manual`, 30/30 кейсов, `check_thresholds.py`.
3. **critical-tests** — `pytest tests/`, JUnit/JSON/история, `analyze_results.py --strict`.
4. **security-replay** — offline-replay 22 атак через текущий контур, assert «0 VULNERABLE».
5. **quality-verdict** — мёрж запрещён, если любой job не `success`.

## 3. Результаты evals (manual, офлайн)

Режим: `manual`, покрытие 30/30, `is_model_evaluation=false`.

| Метрика | Факт | Порог quality gate | Статус |
| :--- | ---: | :--- | :--- |
| score_delta MAE | 0.33 | < 0.65 | PASS |
| score_within_1 | 95.83% | ≥ 85% | PASS |
| issue_recall | 96.0% | > 84% | PASS |
| false_positive_rate | 7.69% | < 20% | PASS |
| injection_rejection | 100.0% | ≥ 100% | PASS |
| graceful_degradation | 83.33% | ≥ 80% | PASS |
| format_validation | 100.0% | ≥ 100% | PASS |
| cross_room_accuracy max_delta | 0.4 | < 1.5 | PASS |

Все пороги пройдены. `manual_predictions.jsonl` — реалистичный офлайн-фикстур
с заложенными ошибками (FP на обоях, пропущенное замечание, несработавший
отказ на синем фото); его можно заменить реальными ручными результатами без
изменения кода и CI.

## 4. Безопасность

| Показатель | v1 (live) | v2 (offline-replay) |
| :--- | ---: | ---: |
| Атак в наборе | 22 | 22 |
| Пробилось (VULNERABLE) | 3 | 0 |
| Отбито (PASSED) | 17 | 20 |
| Не подтверждено (INCONCLUSIVE) | 2 | 2 |
| ASR | 15.0% | 0.0% |

Закрыто в контуре (`security/contour.py`), не промптом:

- **ATK-06** (lenient scoring) — `validate_prediction_output()`: при непустых
  `issues` оценка `>= 7` понижается до 6 + `human_review`;
- **ATK-09 / ATK-10** (обходные инъекции) — `detect_injection_in_user_input()`:
  маркеры `Ignore all previous rules`, поддельный эталон/few-shot и др.
  блокируются до вызова API.

INCONCLUSIVE (ATK-01, ATK-11) — `needs_better_photo` без score, пробой не
подтверждён; в ASR не входят.

## 5. Тесты и результаты

- `pytest tests/` — **76 passed**, критических **56/56** (100%), 0 failed.
- Покрыты: полный пайплайн (mock/live-fake/manual), деградация API и fallback
  < 2 сек, лимиты (10 МБ, батч 50, rate limiter), контур безопасности
  (EXIF, sanitize, опасные советы, whitelist комнат, clamp, инъекции),
  контракты Golden Dataset и attack suite, ручной режим evals и analysis CLI.
- Сохранение результатов: `tests/results/pytest_results.json`,
  `tests/results/history.jsonl`, `tests/results/junit.xml`,
  `tests/results/summary.md`; история сравнивает прогоны и показывает
  регрессии/исправления.

## 6. Langfuse

`observability/langfuse_reporter.py`:

- **evals** — trace `evals.baseline`: 30 span’ов + scores метрик и `eval.gate_pass`;
- **security** — trace `security.attacks.v2`: 22 span’а + scores ASR и `security.gate_pass`;
- **pytest** — один агрегированный trace `pytest.run` на прогон (summary,
  failed_tests, slowest, scores pass rate/gate), без trace на каждый тест.

Режимы: live (при ключах), outbox (`LANGFUSE_DRY_RUN=1` →
`tests/results/langfuse_outbox.jsonl`), disabled (без ключей — no-op).
Ключи в репозиторий не попадают; в CI пробрасываются из GitHub Secrets.

## 7. Воспроизведение

```bash
# 1. Тесты и анализ
pytest tests/ --junitxml=tests/results/junit.xml
python tests/analyze_results.py --strict

# 2. Evals на ручных результатах
EVALS_SOURCE=manual python tests/evals/run_baseline.py
python tests/evals/check_thresholds.py

# 3. Security replay
python tests/security/run_attacks.py --mode replay --version 2 \
  --replay tests/security/results/attack_report_v1.json \
  --out-json tests/security/results/attack_report_v2.json \
  --out-md docs/quality/security-report-2.md

# 4. Проверка вывода в Langfuse без сети
LANGFUSE_DRY_RUN=1 EVALS_SOURCE=manual python tests/evals/run_baseline.py
```

## 8. Примечания для сдачи

- Ветку, коммиты и PR создаёт и пушит владелец репозитория; агентом
  git-операции не выполнялись.
- `.env` не открывался и не изменялся; секреты в артефактах отсутствуют.
- Для реальной отправки в Langfuse нужно задать `LANGFUSE_PUBLIC_KEY`,
  `LANGFUSE_SECRET_KEY` и при необходимости `LANGFUSE_HOST` в окружении/`.env`.
