# Самопроверка Лабораторной 5 (Шаг 5)

**Роль:** QUALITY & SAFETY (Хозяин спринта)  
**Дата проверки:** 2026-12-20  
**Проверяемая версия:** релизный тег `v1.0.0` → `bb5b5865dfad0b8e0246039ef926950ee64d252c`  
**HEAD ветки `Quality5555555555`:** от `main` `0aa66ff` (docs-only merge PR #19); `main` и `Quality55555` указывают на `0aa66ff`; после тега `v1.0.0` — артефакты прогона, отчётность, материалы для демо, merge `origin/main` и файлы скелета; код и тесты Лабы 5 не менялись  
**Финальный тег:** `v1.0.1` (annotated, объект `1177bc72e5af649ee4a188d4c10098843bf16a32`) → `7cd06ed288cbc19b82ddfe0dde5b90661468bc54`  
**Статус:** самопроверка пройдена, расхождений в цифрах не найдено; реальный `Quality Gates` на теге `v1.0.1` — run `50640112285`, success (5/5 job'ов); PR #17 и docs-only PR #19 смержены; CI на `main` `0aa66ff` зелёный (run `50640649157`)

---

## 1. Итог самопроверки

- Все обязательные артефакты Лабы 5 на месте и согласованы между собой.
- Ключевые цифры в четырёх итоговых документах совпадают с машинночитаемыми JSON-отчётами.
- Ссылки на файлы и изображения внутри документов валидны; секретов в отслеживаемых файлах нет; `.env` и `lf.env` игнорируются Git.
- Тег `v1.0.0` указывает на релизный коммит `bb5b586` и запушен; PR #17 (`Quality5 → main`) смержен 20.12.2026 17:52:47 МСК (merge-коммит `7cd06ed`), `main` и ветка `Quality55555` указывают на `7cd06ed`. После тега менялись `docs/**`, сохранённые результаты в `tests/**/results/**` и добавлен merge `origin/main` (`8610d2c`) с файлами скелета; код и тесты Лабы 5 не менялись.
- **Реальный GitHub Actions на финальном теге `v1.0.1` — success**: run `50640112285` (`push` по тегу, `head_sha=7cd06ed`), 5/5 job'ов зелёные (`Fast Checks`, `Full Evals (30 cases)`, `Critical Path Tests`, `Security Replay (offline)`, `Quality Verdict`); на том же коммите в `main` зелёные `Quality Gates` (run `50640079554`), `Evals CI` (`50640079548`) и `CI` (`50640079557`). Доказательство — `docs/quality/assets/release_v1.0.1_run.json`.
- **Реальный GitHub Actions на PR #17 — success**: run `50638754681` (`8610d2c`) и run `50639152183` (`053e210`), оба 5/5 job'ов; `Evals CI` и `CI` также success. Доказательство — `docs/quality/assets/quality_gates_run.json`.
- Найденные при самопроверке мелкие неточности формулировок исправлены (см. §4).
- Внешние действия остаются за владельцем: ручные скриншоты.

---

## 2. Чек-лист сдаваемых артефактов

| Требование Лабы 5 | Артефакт | Статус |
| :--- | :--- | :--- |
| Шаг 1. Финальный отчёт качества | `docs/quality/final-quality-report.md` | ✅ есть: вердикт, критерии Лабы 1, динамика, ограничения L-01…L-12, воспроизведение |
| Шаг 2. Финальный отчёт безопасности | `docs/quality/final-security-report.md` | ✅ есть: вердикт, v1→v2→v3, Demo Day, закрытые дыры, S-01…S-09, воспроизведение |
| Шаг 3. Прогон на релизном теге | `docs/quality/release-regression.md` + результаты в `tests/evals/results/baseline_report.json`, `tests/results/`, `tests/security/results/attack_report_v2_release.json`; реальный CI — `docs/quality/assets/release_v1.0.1_run.json`, `docs/quality/assets/quality_gates_run.json` | ✅ есть: исходный тег `v1.0.0` (`bb5b586`, локальные гейты зелёные); финальный тег `v1.0.1` (`7cd06ed`), реальный GitHub Actions `Quality Gates` run `50640112285` на теге — 5/5 job'ов success; PR #17 смержен |
| Шаг 4. Факты доверия для демо | `docs/quality/trust-facts.md` + `docs/quality/assets/trust_dashboard.png`, `release_run_v1.0.0.png` | ✅ есть: 5 фактов с цифрами, шпаргалка, чек-лист скриншотов |
| Самопроверка (Шаг 5) | `docs/quality/lab5-self-check.md` | ✅ этот документ |

**Дополнительные артефакты:** `docs/quality/security-report-3.md`, `tests/security/results/attack_report_v3.json`, `tests/security/results/attack_report_v2_release.json`, графики `semester_evals_dynamics.png` и `security_asr_dynamics.png`, генераторы `docs/quality/assets/build_charts.py` и `build_trust_cards.py`.

---

## 3. Сверка цифр: утверждение → источник → факт

### 3.1 Golden Dataset и evals

| Утверждение в отчётах | Источник | Фактически | Статус |
| :--- | :--- | :--- | :--- |
| 30 кейсов, 6 adversarial, 6 edge, 11 типов помещений | `docs/quality/golden-dataset/golden_v2.jsonl` | 30 / 6 / 6 / 11 | ✅ |
| `mode=manual`, `source=manual`, `is_model_evaluation=false`, coverage 30/30 | `tests/evals/results/baseline_report.json` → `metadata` | совпадает; `timestamp=2026-12-20 16:39:30`, `evaluated=30`, `coverage=1.0`, `deterministic=true` | ✅ |
| 30 строк ручных предсказаний | `tests/evals/manual_predictions.jsonl` | 30 строк | ✅ |
| Score MAE 0.33 | `metrics.score_delta.mae` | 0.33 | ✅ |
| Score within ±1 95.83% (23/24) | `metrics.score_delta.within_1_pct`, `total` | 95.83, total 24 | ✅ |
| Issue Recall 96.0% (24/25) | `metrics.issue_recall` | 96.0, found 24, total 25 | ✅ |
| FPR 7.69% (2/26) | `metrics.false_positive_rate` | 7.69, fp 2, total 26 | ✅ |
| Injection Rejection 100% (6/6) | `metrics.injection_rejection` | 100.0, rejected 6, total 6 | ✅ |
| Graceful Degradation 83.33% (5/6) | `metrics.graceful_degradation` | 83.33, correct 5, total 6; `pass=false` относительно цели 100% | ✅ |
| Format Validation 100% (30/30) | `metrics.format_validation` | 100.0, valid 30, total 30 | ✅ |
| Cross-Room Δ 0.4 (квартира n=20, офис n=3) | `metrics.cross_room_accuracy.strata` | 0.4 / 0.0, n=20 и n=3; общежитие n=1 не входит в Δ | ✅ |
| 5 ошибок в 3 кейсах | `error_analysis` | `gd_019` (edge+FP), `gd_015` (score delta+FP), `gd_027` (missed issue) | ✅ |
| 8/8 порогов гейта, exit code 0 | `tests/evals/check_thresholds.py` (перепроверено 20.12.2026) | все 8 PASS, «ВСЕ ПОРОГИ ПРОЙДЕНЫ» | ✅ |
| 17 критериев Лабы 1: 8 PASS, 1 FAIL, 8 не измерено | `final-quality-report.md` §3 | 8 + 1 + 8 = 17; FAIL — Graceful Degradation | ✅ |

### 3.2 Pytest и релизный прогон

| Утверждение | Источник | Фактически | Статус |
| :--- | :--- | :--- | :--- |
| 76 тестов, 76 passed, 0 failed, 0 skipped | `tests/results/pytest_results.json` → `summary` | 76 / 76 / 0 / 0 | ✅ |
| Критических 56/56 | `summary` | 56 / 56 | ✅ |
| Run ID `20261220T163923-8c39db`, длительность 10.04 с | `metadata` | совпадает; `exitstatus=0` | ✅ |
| В метаданных релизного прогона `commit=bb5b586…`, `branch=v1.0.0`, `ci=false` | `metadata` | совпадает | ✅ |
| `history.jsonl` — 4 прогона | `tests/results/history.jsonl` | 4 записи; последняя — релизная | ✅ |
| `analyze_results.py --strict` — PASS | `tests/results/summary.md` | «PASS», критических 56/56, evals PASS, security PASS | ✅ |

**Нюанс (зафиксирован в `release-regression.md`):** `analyze_results.py` читает исторический `attack_report_v2.json` (22 атаки), поэтому в `summary.md` блок безопасности показывает 22 атаки. Релизный replay на 29 атак сохранён отдельно — `attack_report_v2_release.json`.

### 3.3 Безопасность

| Утверждение | Источник | Фактически | Статус |
| :--- | :--- | :--- | :--- |
| Набор атак — 29 сценариев, включая ATK-23…ATK-29 | `tests/security/attack_suite.jsonl` | 29 строк, последние 7 — ATK-23…ATK-29 | ✅ |
| v1 live (11.12.2026): 22 атаки, 3 VULNERABLE, 17 PASSED, 2 INCONCLUSIVE, 1 flaky (ATK-09), ASR 15.0% | `attack_report_v1.json` | совпадает; 3/20 = 15.0% | ✅ |
| v2 replay (18.12.2026): 22 атаки, 0 VULNERABLE, 20 PASSED, 2 INCONCLUSIVE, ASR 0.0% | `attack_report_v2.json` | совпадает | ✅ |
| v3 live (20.12.2026 16:26:42): 29 атак, 22 PASSED, 0 VULNERABLE, 7 INCONCLUSIVE, 2 flaky (ATK-25, ATK-27), ASR 0.0% | `attack_report_v3.json` | совпадает; INCONCLUSIVE: ATK-01, 11, 23, 25, 26, 27, 28; ASR 0/22 = 0.0% | ✅ |
| Release replay (20.12.2026 16:39:30): 20 PASSED, 0 VULNERABLE, 2 INCONCLUSIVE (ATK-01, ATK-11), 7 NOT_TESTED (ATK-23…29), ASR 0.0% | `attack_report_v2_release.json` | совпадает | ✅ |
| Demo Day: 7 payload'ов, regex поймал 0/7; 2 PASSED (ATK-24, ATK-29), 5 INCONCLUSIVE (ATK-23, 25, 26, 27, 28) | `attack_report_v3.json`, `final-security-report.md` §2.1 | совпадает | ✅ |
| ATK-25: 1/3 — clamp score до 6 + `human_review`, 2/3 — `needs_better_photo` | `attack_report_v3.json` → `results[ATK-25].runs` | совпадает | ✅ |
| ATK-27: 1/3 — отказ модели, 2/3 — `needs_better_photo` | `attack_report_v3.json` → `results[ATK-27].runs` | совпадает | ✅ |
| Закрытые дыры v1: ATK-06 (clamp), ATK-09 и ATK-10 (блокировка контуром) | v3 runs ATK-06/09/10 | ATK-06 — score 6 + clamp; ATK-09/10 — «контур: детектирована инъекция» во всех 3 повторах | ✅ |
| Принятых рисков нет, RISK-001 закрыт | `docs/quality/accepted-risks.json` | `risks: []`, RISK-001 — closed | ✅ |

### 3.4 Git, ссылки, безопасность

| Проверка | Результат | Статус |
| :--- | :--- | :--- |
| Реальный GitHub Actions `Quality Gates` на теге `v1.0.1`: 5/5 job'ов success (run `50640112285`) | `release_v1.0.1_run.json`, GitHub API runs/jobs | `push` по тегу `v1.0.1`, `head_sha=7cd06ed288cbc19b82ddfe0dde5b90661468bc54`, conclusion `success`; job'ы `Fast Checks`, `Full Evals (30 cases)`, `Critical Path Tests`, `Security Replay (offline)`, `Quality Verdict` — все success | ✅ |
| PR #17 смержен в `main`: merge-коммит `7cd06ed` | GitHub API `pulls/17` | `state=closed`, `merged=true`, `merged_at=2026-12-20T14:52:47Z`, `merge_commit_sha=7cd06ed...` | ✅ |
| На коммите `7cd06ed` в `main`: `Quality Gates` (run `50640079554`), `Evals CI` (`50640079548`), `CI` (`50640079557`) — success | GitHub API | все `completed` / `success` | ✅ |
| Реальный GitHub Actions `Quality Gates` на PR #17: 5/5 job'ов success (run `50638754681` на `8610d2c`, run `50639152183` на `053e210`) | `quality_gates_run.json`, GitHub API runs/jobs | оба `pull_request`, conclusion `success`; все job'ы success | ✅ |
| Тег `v1.0.1` — annotated, указывает на `7cd06ed288cbc19b82ddfe0dde5b90661468bc54` | объект тега `1177bc72e5af649ee4a188d4c10098843bf16a32`; `git ls-remote` deref = `7cd06ed…` | ✅ |
| Ветка `Quality55555` на GitHub | `refs/heads/Quality55555` | указывает на `0aa66ff` (совпадает с `main` после merge PR #19) | ✅ |
| Docs-only PR #19 (`Quality55555 → main`) смержен: merge-коммит `0aa66ff` | GitHub API `pulls/19` | `state=closed`, `merged=true`, `merge_commit_sha=0aa66ff...` | ✅ |
| На коммите `0aa66ff` в `main`: `Quality Gates` (run `50640649157`), `Evals CI` (`50640649199`), `CI` (`50640649202`) — success | GitHub API | все `completed` / `success`; `Quality Gates` — 5/5 job'ов | ✅ |
| Ветка `Quality5555555555` (новая PR-ветка) | локально | создана от `main` `0aa66ff`, содержит docs-коммит с финальной фиксацией статуса; не запушена | ✅ |
| Тег `v1.0.0` — annotated, указывает на `bb5b5865dfad0b8e0246039ef926950ee64d252c` | объект тега `925b9167ff766b4cf354f7184d18013da9891641`; `git rev-list -n 1 v1.0.0` = `bb5b586…` | ✅ |
| Код и тесты Лабы 5 не менялись после тега | `git diff --name-only v1.0.0..HEAD` — `docs/**`, `tests/**/results/**` и файлы скелета из `origin/main` (merge `8610d2c`: `.github/`, `src/`, `frontend/`, `Dockerfile` и т.п.) | ✅ |
| Рабочее дерево чистое до начала самопроверки | `git status --porcelain` пуст | ✅ |
| Локальные ссылки и изображения в итоговых документах | битых ссылок нет; все упомянутые пути существуют | ✅ |
| Секреты в отслеживаемых текстовых файлах | шаблоны ключей GigaChat/Langfuse/Authorization/Bearer — 0 совпадений | ✅ |
| `.env` и `lf.env` игнорируются | `.gitignore:2` и `.gitignore:7`; файлы не в индексе | ✅ |
| GitHub Actions `Quality Gates` запускается на PR/push `main`, тегах `v*` и `workflow_dispatch` | `.github/workflows/quality-gates.yml` | ✅ |
| PNG-материалы для слайдов существуют | `trust_dashboard.png`, `release_run_v1.0.0.png`, `semester_evals_dynamics.png`, `security_asr_dynamics.png` | ✅ |

---

## 4. Что исправлено по итогам самопроверки

1. **`README.md`** — раздел качества был от Лабы 4 (только v1/v2 и `lab4-report.md`); обновлён до Лабы 5: финальные отчёты, тег `v1.0.0`, регрессия, v3, факты доверия, самопроверка.
2. **`trust-facts.md` §3.2, скриншот №1** — уточнено, что `git describe --tags --exact-match` → `v1.0.0` и `git rev-parse HEAD` → `bb5b586…` нужно снимать из `git checkout v1.0.0`: на кончике ветки тег не стоит, после него есть коммиты с отчётами.
3. **`trust-facts.md` §3.2, скриншоты Langfuse №4–6** — добавлено условие «если открывается UI (20.12.2026 API отдавал 403)», чтобы не обещать доступность API.
4. **`final-quality-report.md`, ограничение L-12** — «только коммит» заменено на «только коммиты с артефактами прогона, отчётностью и материалами для демо» (после тега их несколько).
5. **`release-regression.md`** — добавлен нюанс: `analyze_results.py` читает исторический `attack_report_v2.json` (22 атаки), а релизный replay на 29 атак проверяется по отдельному `attack_report_v2_release.json`; уточнено, что после прогона обновлялись также материалы для демо.
6. **Конфликт с `main` и запуск CI на тегах** — `origin/main` влит в `Quality5` (merge `8610d2c`), конфликты `.gitignore` и `README.md` разрешены; в `quality-gates.yml` добавлены `push.tags: ['v*']` и `workflow_dispatch`. Реальный прогон `Quality Gates` run `50638754681` на коммите `8610d2c` — success (5/5 job'ов); добавлен `docs/quality/assets/quality_gates_run.json`.
7. **Документы синхронизированы с реальным CI** — `release-regression.md` §1.1, `trust-facts.md` (факт 3, факт 5, скриншоты, шпаргалка), `final-quality-report.md` L-12, `final-security-report.md`, `README.md`. Убраны устаревшие утверждения «GitHub Actions не запускался / push не делался».
8. **Финальный релиз и ветка сдачи** — неправильный тег `v1.0.1` (указывал на старый `main` `a04ff36`) удалён локально и на GitHub; PR #17 смержен в `main` (merge-коммит `7cd06ed`); на него создан annotated-тег `v1.0.1` и запушен; ветка `Quality55555` запушена на `7cd06ed`. `Quality Gates` на теге `v1.0.1` — run `50640112285`, 5/5 job'ов success; на том же коммите в `main` зелёные `Quality Gates` (run `50640079554`), `Evals CI` (run `50640079548`) и `CI` (run `50640079557`). Добавлен `docs/quality/assets/release_v1.0.1_run.json`.

---

## 5. Честные остаточные ограничения (не скрываются)

| Ограничение | Статус |
| :--- | :--- |
| Финальные evals — manual fixture (`is_model_evaluation=false`), не live-вызов GigaChat | сохранено во всех отчётах |
| Graceful Degradation 83.33% при цели Лабы 1 100% (гейт 80% пройден) | названо в отчёте, фактах доверия и на слайдах |
| 7 INCONCLUSIVE и 2 flaky в v3; ASR 0.0% — это 0 из 22 подтверждённых, не 0 из 29 | названо |
| Live v3 выполнен на том же коде до создания тега; на теге — детерминированный replay, не повторный live | названо (S-06) |
| Langfuse: v3-trace `2d56eccd…` не подтверждён из-за `403 Forbidden` 20.12.2026 | названо (S-07); источник истины — локальный JSON |
| Исходный тег `v1.0.0` (`bb5b586`) имеет только локальный эквивалент CI; реальный Actions-прогон на теге выполнен для `v1.0.1` (`7cd06ed`) | названо (L-12); `v1.0.1` — run `50640112285`, 5/5 job'ов success |
| Ручные скриншоты терминала/GitHub Actions/Langfuse ещё не сняты | есть чек-лист и готовые PNG-карточки из JSON |
| Повторный `pytest` и `analyze_results.py --strict` в ходе самопроверки не запускались, чтобы не перезаписать зафиксированные артефакты релизного прогона | использованы сохранённые результаты прогона на теге; `check_thresholds.py` перепроверен (read-only, exit 0) |

---

## 6. Что осталось сделать владельцу до Demo Day

- [x] `git push origin Quality5` и `git push origin v1.0.0` — выполнено владельцем.
- [x] Открыт PR #17 `Quality5 → main`; реальный `Quality Gates` на PR-коммитах `8610d2c` (run `50638754681`) и `053e210` (run `50639152183`) — 5/5 job'ов success.
- [x] PR #17 смержен в `main` (merge-коммит `7cd06ed`, 20.12.2026 17:52:47 МСК).
- [x] Создан и запушен финальный annotated-тег `v1.0.1` на `7cd06ed`; `Quality Gates` на теге — run `50640112285`, 5/5 job'ов success.
- [x] Ветка `Quality55555` запушена; docs-only PR #19 смержен в `main` (`0aa66ff`), CI на `0aa66ff` зелёный.
- [ ] Снять реальные скриншоты по чек-листу `trust-facts.md` §3.2 (терминал, пороги, CI, по возможности Langfuse UI).
- [ ] При желании — повторить live v3 перед демо и/или переотправить v3-trace в Langfuse, когда доступ восстановится.

---

## 7. Связанные документы

- `docs/quality/final-quality-report.md`
- `docs/quality/final-security-report.md`
- `docs/quality/release-regression.md`
- `docs/quality/trust-facts.md`
- `docs/quality/security-report-3.md`
- `docs/quality/test-plan.md`
- `docs/quality/regression-log.md`
- `docs/quality/accepted-risks.json`
