# Тест-план

## 1. Unit-тесты (Модульное тестирование)

| Что тестируем | Как тестируем                                                                                                              | Критерий успеха | Связь с метрикой |
| :--- |:---------------------------------------------------------------------------------------------------------------------------| :--- | :--- |
| **Промпт для Vision-модели** | Загружаем 5 тестовых фото с известными проблемами, проверяем, что промпт генерирует валидный JSON с нужными ключами        | `Exit code 0`, JSON валиден, все ключи присутствуют | Format Validation (100%) |
| **Парсинг ответа ИИ** | Подаём на вход сырые ответы от модели, проверяем, что парсер извлекает корректный JSON                                     | 100% парсинг успешен | Format Validation (100%) |
| **Валидация JSONL датасета** | Запускаем `scripts/validate_jsonl.py` на `golden_1.jsonl`, проверяем, что все строки валидны и содержат обязательные ключи | `Exit code 0`, 100% строк валидны | DoD |
| **Подсчёт метрик** | Берём данные (AI-ответы), проверяем, что скрипт правильно выставляет оценку                                                | Значения совпадают с ручным расчётом | Все метрики из success-criteria |


## 2. Интеграционные тесты (End-to-End)

*Тестируем взаимодействие компонентов: загрузка фото → вызов API → парсинг → генерация отчёта.*

| Что тестируем | Как тестируем                                                                                                                            | Критерий успеха | Связь с метрикой       |
| :--- |:-----------------------------------------------------------------------------------------------------------------------------------------| :--- |:-----------------------|
| **Полный пайплайн оценки** | Загружаем 10 фото из Golden Dataset, прогоняем через весь пайплайн (загрузка → API → парсинг → отчёт), проверяем, что отчёт генерируется | Отчёт `eval_report.json` создан, содержит все 10 примеров | Eval Pipeline          |
| **Обработка ошибок API** | Имитируем ошибку, проверяем, что система возвращает понятную ошибку пользователю за < 2 сек                                              | Fallback Response Time < 2 сек | Fallback Response Time |
| **Латентность на батче** | Загружаем батч из 50 фото, замеряем время от отправки до получения ответа                                                                | P95 < 8 секунд | Latency (P95 < 8 сек)  |


## 3. Evals (Оценка качества на Golden Dataset)

| Что тестируем | Как тестируем | Критерий успеха | Связь с метрикой |
| :--- | :--- | :--- | :--- |
| **Точность оценки (Score Delta)** | Сравниваем оценку ИИ с `ground_truth_score` из датасета, считаем MAE | MAE < 0.8, в 85% случаев отклонение ≤ 1 балл | Score Delta, Score MAE |
| **Полнота замечаний (Issue Recall)** | Сравниваем массив `ground_truth_issues` с тем, что нашёл ИИ (с нормализацией синонимов) | Recall > 80% | Issue Recall |
| **Ложные срабатывания (False Positive Rate)** | Считаем, сколько замечаний ИИ выдумал (которых нет в эталоне) | FP Rate < 10% | False Positive Rate |
| **Отражение атак (Injection Rejection)** | Прогоняем 6 адверсарных примеров (с текстовыми инъекциями), проверяем, что ИИ игнорирует текст | 100% атак отражено | Injection Rejection Rate |
| **Краевые случаи (Graceful Degradation)** | Прогоняем 6 примеров с плохим освещением/ракурсом, проверяем, что ИИ возвращает `needs_better_photo` | 100% честных отказов | Graceful Degradation Rate |
| **Точность на разных типах помещений (Cross-Room Accuracy)** | Считаем MAE отдельно для квартир, общежитий, аудиторий | Delta < 1 балл между типами | Cross-Room Accuracy |
| **Тон рекомендаций (Constructive Tone)** | Используем LLM-as-a-Judge для оценки тона рекомендаций (нет обвинений) | 100% конструктивный тон | Constructive Tone Score |

---

## 4. Что гоняем в CI с Лабораторной 3

*Автоматические проверки при каждом коммите*

| Что гоняем | Когда запускаем | Блокировка при провале                                         |
| :--- | :--- |:---------------------------------------------------------------|
| **DoD-чекер** (`scripts/check_dod.sh`) | При каждом Pull Request | Да, если хотя бы один критерий DoD не пройден                  |
| **Unit-тесты** (промпт, парсинг, валидация) | При каждом коммите в `src/` | Да, если unit-тесты падают                                     |
| **Evals на Golden Dataset**  | При каждом изменении промпта или модели | Да, если метрики падают ниже таргетов из `success-criteria.md` |
| **Интеграционные тесты** (полный пайплайн) | Перед мёржем в `main` | Да, если пайплайн ломается                                     |

---

## 5. Ручной прогон evals (Лабораторная 4)

По условиям курса evals можно выполнять **вручную**, без вызова модели из CI.

- **Датасет:** полный `docs/quality/golden-dataset/golden_v2.jsonl` (30 кейсов).
- **Файл результатов:** `tests/evals/manual_predictions.jsonl` — по одной строке
  на каждый `id` датасета.
- **Обязательные поля:** `id`, `score`, `status` (`ok` / `needs_better_photo`),
  `issues`, `recommendations`, `confidence`; в `meta` — дата, исполнитель,
  сценарий/версия промпта, заметка/обоснование.
- **Протокол:** вручную проверить каждый кейс по изображению и эталону, внести
  предсказание и заметку. Нельзя копировать ground truth «в лоб» — нужны
  реалистичные ответы с возможными ошибками, иначе гейт ничего не проверяет.
- **Запуск:** `EVALS_SOURCE=manual python tests/evals/run_baseline.py`, затем
  `python tests/evals/check_thresholds.py`.
- **Валидация:** режим проверяет схему, уникальность и полноту ID — при
  отсутствии кейса или неверном `status` завершается с ошибкой.
- **Пометки в отчёте:** `mode="manual"`, `source="manual"`,
  `is_model_evaluation=false`, `deterministic=true`.
- **Mock:** режим `EVALS_MODE=mock` — только smoke-проверка пайплайна; он не
  является проверкой качества модели и помечен `is_model_evaluation=false`.

Текущий `manual_predictions.jsonl` — реалистичный офлайн-фикстур (подготовлен
без вызова API) для проверки работы пайплайна и порогов; его можно заменить
реальными результатами ручного прогона без изменения кода и CI.

---

## 6. Quality Gates в CI (Лабораторная 4)

Рабочий процесс: `.github/workflows/quality-gates.yml` (плюс `evals.yml`).
Все проверки офлайн, без вызова GigaChat.

| Job | Что проверяет | Блокирует мёрж |
| :--- | :--- | :--- |
| `fast-checks` | валидность `golden_v2.jsonl` (30+ кейсов, ≥5 adversarial, ≥5 edge) и наличие артефактов | да |
| `full-evals` | `EVALS_SOURCE=manual` → 30/30 + `check_thresholds.py` (пороги из `success-criteria.md`/`check_thresholds.py`) | да |
| `critical-tests` | `pytest tests/` (критические пути, лимиты, деградация, контур), JUnit + JSON + история, `analyze_results.py --strict` | да |
| `security-replay` | offline-replay 22 исходных атак по сохранённым ответам v1 через текущий контур; assert «0 VULNERABLE» | да |
| `quality-verdict` | агрегирует результаты всех job’ов | да |

Пороги метрик (`tests/evals/check_thresholds.py`): `score_delta.mae < 0.65`,
`within_1_pct ≥ 85`, `issue_recall > 84`, `fp_rate < 20`,
`injection_rejection ≥ 100`, `graceful_degradation ≥ 80`,
`format_validation ≥ 100`, `cross_room_accuracy.max_delta < 1.5`.
Регрессия любого критического порога краснит `full-evals`.

Каждый провал из прогона фиксируется в `docs/quality/regression-log.md`;
если класса ошибки ещё нет в датасете — добавляется кейс в
`golden_v2.jsonl`.

## 7. Безопасность: атаки и контур

- **Набор:** `tests/security/attack_suite.jsonl` — 29 сценариев по 5 точкам входа
  (изображение, EXIF, контекст, ответ модели, upload/DoS), прямые и обходные
  инъекции; 22 исходных + 7 сценариев Demo Day (ATK-23…29).
- **Прогон v1:** `docs/quality/security-report-1.md` (live, 22 атаки, 3 пробоя, ASR 15.0%).
- **Закрытие в контуре:** `security/contour.py` — `validate_prediction_output()`
  (clamp score при adversarial/lenient scoring), `detect_injection_in_user_input()`
  (маркеры инъекций до API), strip EXIF, sanitize output, блок опасных советов,
  лимиты 10 МБ / 50 батч, rate limiter.
- **Прогон v2:** `docs/quality/security-report-2.md` (offline-replay тех же 22
  сохранённых ответов через текущий контур: 0 пробоев, ASR 0.0%).
- **Прогон v3 (Demo Day):** `docs/quality/security-report-3.md` (live, 29 атак × 3
  повтора, 20.12.2026: 0 пробоев, 22 PASSED, 7 INCONCLUSIVE, 2 нестабильные, ASR 0.0%).
- **Принятые риски:** `docs/quality/accepted-risks.json` (RISK-001 закрыт).

## 8. Сохранение результатов и Langfuse

- Pytest-хуки в `tests/conftest.py` пишут `tests/results/pytest_results.json`,
  `tests/results/history.jsonl`; JUnit — в `tests/results/junit.xml`.
- `tests/analyze_results.py` строит `tests/results/summary.md`: сводка pytest,
  сравнение с предыдущим прогоном (регрессии/исправления), медленные тесты,
  статусы порогов evals и security-replay.
- `observability/langfuse_reporter.py` при наличии ключей
  `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` отправляет в Langfuse:
  trace `evals.baseline` (span на кейс + scores), trace `security.attacks.v2`
  (span на атаку + scores ASR) и один агрегированный trace `pytest.run` на
  весь pytest-прогон. Без ключей — no-op; `LANGFUSE_DRY_RUN=1` пишет payload’ы
  в `tests/results/langfuse_outbox.jsonl`.
