# Тесты критических путей

Evals меряют модель — эти тесты держат систему. Все тесты **офлайн**:
без API-ключа и без фото (autouse-фикстура `offline` снимает ключ).

## Запуск
```bash
pytest tests/ -v
pytest tests/ -m critical -v      # только критические пути

# Полный прогон evals на сохранённых ручных результатах (без вызова API)
EVALS_SOURCE=manual python tests/evals/run_baseline.py
python tests/evals/check_thresholds.py

# Smoke-проверка пайплайна на mock (НЕ является проверкой модели)
EVALS_MODE=mock python tests/evals/run_baseline.py

# Сохранённые результаты и анализ (JUnit + JSON + история)
pytest tests/ --junitxml=tests/results/junit.xml
python tests/analyze_results.py            # пишет tests/results/summary.md
python tests/analyze_results.py --strict   # exit 1 при провале любого гейта
```

## Сохранение и анализ результатов

После каждого прогона `pytest` плагин в `tests/conftest.py` пишет:

- `tests/results/pytest_results.json` — последний прогон: исходы, длительности,
  критичность тестов, ошибки;
- `tests/results/history.jsonl` — история прогонов (сводка + исходы по тестам
  для сравнения регрессий между запусками).

`python tests/analyze_results.py` строит `tests/results/summary.md`:
сводку pytest, сравнение с предыдущим прогоном (регрессии/исправления),
самые медленные тесты, статусы порогов evals и итог security-replay.
Отключить сохранение можно переменной `PYTEST_RESULTS_ENABLED=0`,
изменить каталог — `PYTEST_RESULTS_DIR=...`. В CI файлы загружаются
артефактом `test-results`.

## Вывод в Langfuse

`observability/langfuse_reporter.py` отправляет результаты в Langfuse, если
заданы `LANGFUSE_PUBLIC_KEY` и `LANGFUSE_SECRET_KEY` (опционально
`LANGFUSE_HOST`, по умолчанию `https://cloud.langfuse.com`). Без ключей —
молчаливый no-op, поэтому тесты и CI остаются офлайн.

Что отправляется:

- **evals** — один trace `evals.baseline`: span на каждый кейс датасета,
  metadata прогона и scores по метрикам (`eval.score_mae`, `eval.issue_recall`,
  `eval.injection_rejection`, …, `eval.gate_pass`);
- **security** — один trace `security.attacks.v2`: span на каждую атаку,
  scores `security.asr`, `security.vulnerable_count`, `security.gate_pass`;
- **pytest** — **один агрегированный trace** `pytest.run` на весь прогон
  (summary, failed_tests, slowest, scores `pytest.pass_rate`,
  `pytest.critical_pass_rate`, `pytest.gate_pass`), без отдельного trace/span
  на каждый unit-тест.

Проверка без отправки в облако:

```bash
LANGFUSE_DRY_RUN=1 python tests/evals/run_baseline.py   # EVALS_SOURCE=manual
LANGFUSE_DRY_RUN=1 python tests/security/run_attacks.py --mode replay --version 2
LANGFUSE_DRY_RUN=1 pytest tests/
# события складываются в tests/results/langfuse_outbox.jsonl
```

Для реальной отправки достаточно задать ключи в окружении (или в `.env`,
который подхватывают скрипты); в CI ключи пробрасываются из GitHub Secrets
как `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` и переменной
`LANGFUSE_HOST` (если секреты не заданы — экспорт отключён).

## Ручные результаты

`tests/evals/manual_predictions.jsonl` — ручные предсказания по всем 30 кейсам
`golden_v2.jsonl`. Формат строки: `id`, `score`, `status`, `issues`,
`recommendations`, `confidence` и `meta` (дата, исполнитель, сценарий/версия
промпта, заметка). Допустимые `status`: `ok`, `needs_better_photo`.
Режим `EVALS_SOURCE=manual` проверяет полноту покрытия ID и падает, если
какого-то кейса не хватает. Mock-режим оставлен только как дымовой тест
пайплайна и в отчёте помечается `is_model_evaluation: false`.