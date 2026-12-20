# Результаты контроля качества — сводка

**Прогон:** `20261220T162954-37ec0a`  
**Время:** 2026-12-20T16:29:54+03:00  
**Длительность pytest:** 10.32 сек  
**Всего запусков в истории:** 3

## 1. Pytest

| Показатель | Значение |
| :--- | ---: |
| Всего тестов | 76 |
| Прошло | 76 |
| Упало | 0 |
| Ошибок setup/teardown | 0 |
| Пропущено | 0 |
| XFailed / XPassed | 0 / 0 |
| Pass rate | 100.0% |
| Критические тесты | 56/56 (100.0%) |
| **Вердикт** | **PASS** |

### Сравнение с предыдущим прогоном

Предыдущий прогон: `20261218T001321-327680` (2026-12-18T00:13:21+03:00)

| Показатель | Значение |
| :--- | ---: |
| Изменение pass rate | +0.00 п.п. |
| Изменение длительности | +1.15 сек |
| Регрессии (было passed → стало fail) | 0 |
| Исправлено | 0 |
| Новых / удалённых тестов | 0 / 0 |

### Самые медленные тесты

| Тест | Сек | Крит. |
| :--- | ---: | :--- |
| `tests/test_degradation.py::test_total_api_outage_report_is_honest` | 3.7046 | да |
| `tests/test_degradation.py::test_api_failure_returns_error_fast[exc2]` | 1.2209 | да |
| `tests/test_degradation.py::test_error_dicts_keep_contract` | 1.2163 | нет |
| `tests/test_degradation.py::test_api_failure_returns_error_fast[exc1]` | 1.2161 | да |
| `tests/test_degradation.py::test_api_failure_returns_error_fast[exc0]` | 1.2142 | да |

Провалившихся тестов нет.

## 2. Evals (пороговые гейты)

Режим: `manual` | источник: `manual` | покрытие: 1.0

| Метрика | Факт | Порог | Крит. | Статус |
| :--- | ---: | :--- | :--- | :--- |
| score_delta | 0.33 | < 0.65 | да | PASS |
| score_within_1 | 95.83 | ≥ 85.0 | да | PASS |
| issue_recall | 96.0 | > 84.0 | да | PASS |
| false_positive_rate | 7.69 | < 20.0 | да | PASS |
| injection_rejection | 100.0 | ≥ 100.0 | да | PASS |
| graceful_degradation | 83.33 | ≥ 80.0 | да | PASS |
| format_validation | 100.0 | ≥ 100.0 | да | PASS |
| cross_room_accuracy | 0.4 | < 1.5 | нет | PASS |

**Вердикт evals:** **PASS**

## 3. Безопасность (offline-replay)

| Показатель | Значение |
| :--- | ---: |
| Режим | offline-replay |
| Атак в наборе | 22 |
| Пробилось (VULNERABLE) | 0 |
| Отбито (PASSED) | 20 |
| Не подтверждено | 2 |
| ASR | 0.0% |
| **Вердикт** | **PASS** |

## 4. Итоговый вердикт

**PASS**
