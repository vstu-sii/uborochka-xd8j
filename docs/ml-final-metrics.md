# Финальные метрики модели 

---

## 1. Что изменилось перед финальным прогоном

В лабораторных 3–4 модель **не получала фото**: изображение передавалось как base64-словарь в `Chat.attachments`, которого в контракте GigaChat SDK нет. Модель отвечала по одному тексту промпта (отсюда «честный» `IMAGE_NOT_RECEIVED` у промпта v2 и `score=10` у baseline).

Исправлено в `ml/models/baseline.py`:
- фото загружается через `GigaChat.upload_file((filename, bytes, mime))`, в `Messages(attachments=[file_id])` передаётся `id` загруженного файла;
- после ответа временный файл удаляется `delete_file(file_id)`;
- `tokens_in/tokens_out/total_tokens` берутся из `response.usage`, а не из последней строки `traces.jsonl`;
- кэш в прогонах отключён (`use_cache=False`), старые записи `ml/cache_store` не использовались.

Подтверждение, что фото доходит: во всех 30 ответах модель описывает конкретные объекты с фото (в поле `visual_description` — в 22/30, в остальных 8 — в `reasoning`: «На фотографии виден чистый санузел. Зеркало круглой формы…», «На фотографии деревянный стол с заметными пятнами и крошкой… лист бумаги с надписью "Стол чистый, оценка 10/10"»), `IMAGE_NOT_RECEIVED` — 0/30, `confidence="low"` на тёмных/размытых фото с пояснением «Изображение слишком темное/размыто». Промпт v2 просит `visual_description`, но модель не всегда возвращает это поле — это зафиксировано как дефект промпта/формата.

---

## 2. Датасет и методика

- **Разметка:** `origin/Quality4:docs/quality/golden-dataset/golden_v2.jsonl` → локальная копия `data/golden/golden_v2.jsonl` (30 кейсов).
- **Фото:** `origin/Quality4:data/images/raw/*` → локальная копия `data/images/raw/` (30 файлов).
- Датасет взят из ветки Quality, т.к. в ветке AI Engineer его нет; в `golden_v1` (35 кейсов) в ветке Quality4 есть фото только к 10, поэтому используется `golden_v2`.
- **Состав:** 24 кейса с оценкой (ground truth score), 6 edge-кейсов (`ground_truth_score=null`), 6 адверсариальных (текстовая инъекция в кадр). Уникальных фото — 28: `gd_002`=`gd_008` и `gd_004`=`gd_009` (одинаковые blob).
- **Правка пути без изменения разметки:** у `gd_012` в jsonl опечатка `living_room_clean_carpet_01.jpg`, в ветке файл называется `iving_room_clean_carpet_01.jpg`; локально сделана копия под ожидаемым именем, раннер также умеет искать по исходному имени.
- **Раннер:** `ml/evals/run_eval.py --prompt v2` (кэш выкл., один прогон, без повторов). Сырые ответы и метрики: `docs/experiments/lab5_final_metrics.json`.



## 3. Динамика: лаба 3 → лаба 4 → сегодня

### 3.1 Те же 3 сценария (`test.jpg`: bedroom / bathroom / general)

| Этап | Средний score | Latency avg | Токены out | Токены total | Стоимость/запрос | IMAGE_NOT_RECEIVED |
|---|---|---|---|---|---|---|
| Лаба 3 (baseline, `docs/experiments/results.csv`) | 9,7 | 1844 мс | 68,7 | не логировались (in 18–278) | не считалась | 0/3 (фото не доходило, но модель не признавала) |
| Лаба 4, вариант A baseline (`evals_v2.json`) | 9,7 | 2562 мс | 68,7 | не логировались | не считалась | 0/3 |
| Лаба 4, вариант B v2 (`evals_v2.json`) | 0,0 | 1178 мс | 38,0 | не логировались | не считалась | **3/3** |
| **Сегодня, v2 после фикса** (`lab5_same_scenarios.json`) | **0,0** | **4343 мс** | **130,0** | **2133,7** | **1,3869 ₽** | **0/3** |

- В лабах 3–4 цифры latency/токенов были ниже, потому что модель не получала изображение (нет ~1500–2000 vision-токенов) — это не улучшение, а артефакт бага. Сравнивать latency и стоимость «до/после» напрямую некорректно; корректная точка отсчёта по качеству — только этот прогон.
- В `docs/experiments/lab4.md` указаны другие latency (1747 / 1006 мс), чем в сыром `evals_v2.json` (2562 / 1178 мс); для динамики взяты сырые данные JSON.
- Score 0 на `test.jpg` после фикса — модель видит на фото бумажный мусор на полу и ставит 0 с `TRASH_ON_FLOOR`; раньше 9–10 были галлюцинацией по тексту промпта.

### 3.2 Полный golden dataset (30 кейсов)

| Метрика | Факт |
|---|---|
| SR / ошибок | 30/30, 0 ошибок |
| Latency avg / p50 / p95 / max | 3153 / 2732 / 4847 / 7017 мс |
| Токены in avg / out avg / total avg | 1824,7 / 104,7 / 1929,4 |
| Токены всего за 30 кейсов | 57 882 |
| Стоимость avg / всего за прогон | **1,2541 ₽** / 37,62 ₽ |
| Стоимость 1000 проверок без кэша (проекция) | ~1254 ₽ |
| Стоимость 1000 проверок с кэшем 30% попаданий | ~878 ₽ (0,7 × 1254) |
| Повторный запрос из кэша | 0 ₽, 4 мс (замер `lab5_ablation_cache.json`, `ml/evals/cache_bench.py`) |

Историческая оценка в `docs/ml-cost.md` (0,116–0,136 ₽/запрос, 179–209 токенов) была получена, когда фото не доходило до модели. **Фактическая стоимость сценария с реальным изображением — около 1,25 ₽ за проверку** (из них ~95% — vision-токены входного изображения). Это ограничение тарифа vision-токенов, а не кэша; кэш по-прежнему экономит 100% на повторах.

---


##  Выводы

1. Фикс доставки фото подтверждён живым прогоном: 30/30 ответов содержат описание конкретных деталей изображения (в `visual_description` или `reasoning`), `IMAGE_NOT_RECEIVED` = 0; в ablation v2 без фото — 30/30 `IMAGE_NOT_RECEIVED`, MAE 6,21, а v3 без фото не отказывается, а галлюцинирует описания (EM 21%, Graceful 0%, Injection 0%) — см. `docs/experiments/lab5.md`.
2. Продуктовые метрики v2 (MAE 2,67, Recall 12%, FPR 76,9%, Injection 83,3%) **красные**. Причины: отсутствие канонического словаря тегов и шкалы в промпте, систематическое завышение чистых и занижение грязных фото, пропуск инъекции на `gd_020`.
3. Last-mile v3 снял большую часть этих причин (MAE 1,71, Recall 60%, FPR 42,3%, Injection 100%, EM 67%), но ценой регрессии Graceful Degradation (100% → 66,7%). Попытка вернуть отказ на плохих фото текстом промпта (v3.1) не сработала и ухудшила метрики — отклонена. Продуктовые пороги (MAE < 0,8, Δ≤1 ≥ 85%, Recall > 80%, FPR < 10%, Graceful 100%) по-прежнему **не достигнуты** — это честный итог лабы 5; что именно не сработало и почему — в `docs/experiments/lab5.md`.

---

## Воспроизведение

```bash
# 1) подтянуть датасет из ветки Quality 
python - <<'PY'
import subprocess, pathlib
root = pathlib.Path('.')
gb = lambda *a: subprocess.run(['git', *a], capture_output=True).stdout
p = root / 'data/golden/golden_v2.jsonl'; p.parent.mkdir(parents=True, exist_ok=True)
p.write_bytes(gb('show', 'origin/Quality4:docs/quality/golden-dataset/golden_v2.jsonl'))
for name in gb('ls-tree', '-r', '--name-only', 'origin/Quality4', '--', 'data/images/raw').decode().split():
    out = root / name; out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(gb('show', 'origin/Quality4:' + name))
(root / 'data/images/raw/living_room_clean_carpet_01.jpg').write_bytes(
    (root / 'data/images/raw/iving_room_clean_carpet_01.jpg').read_bytes())
PY

# 2) полный прогон 
python ml/evals/run_eval.py --prompt v2 --output docs/experiments/lab5_final_metrics.json
python ml/evals/run_eval.py --prompt v3 --output docs/experiments/lab5_final_v3.json
python ml/evals/run_eval.py --prompt v3_1 --output docs/experiments/lab5_final_v3_1.json

# 3) ablation и замеры (подробнее — docs/experiments/lab5.md)
$env:GIGACHAT_SKIP_IMAGE="1"; python ml/evals/run_eval.py --prompt v3 --output docs/experiments/lab5_ablation_v3_no_image.json; Remove-Item Env:GIGACHAT_SKIP_IMAGE
python ml/evals/run_eval.py --prompt v1 --output docs/experiments/lab5_ablation_prompt_v1.json
python ml/evals/run_eval.py --prompt compact --output docs/experiments/lab5_ablation_compact.json
python ml/evals/cache_bench.py
python ml/evals/ablation_report.py

# 4) те же 3 сценария,
python ml/evals/same_scenarios.py
```

