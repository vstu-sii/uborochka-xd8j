# Финальная документация AI-части 

Документ описывает AI-часть «Уборочки» так, чтобы её можно было понять и воспроизвести без автора: промпты и их версии, пайплайн, параметры, шаги воспроизведения метрик и контракты инструментов модели.

---

## 1. Что делает AI-часть

Сервис получает фото помещения и тип комнаты, отправляет фото в vision-LLM (GigaChat-2-Max) и возвращает структурированную оценку качества уборки: чек-лист, список нарушений, балл 0–10 и уверенность.

```
Клиент → POST /inspection (photo, room_id, maid_id, room_type)
          → валидация (тип, размер ≤10 МБ, непустой файл, room_id/maid_id)
          → временный файл
          → BaselineModel.analyze_photo(photo_path, room_type)
               → кэш (если use_cache=True)
               → upload_file в GigaChat → file_id
               → Chat(system=промпт, user=«Проверь это фото…» + attachments=[file_id])
               → TracedClient.chat (retry ×3, fallback-модели GigaChat-2-Max → Pro → 2)
               → delete_file(file_id)
               → JSON-ответ → payload контракта
          → {"request_id", "result": {checklist, violations, score, confidence, ...}}
```

Код:
- `backend/routers/ai.py` — HTTP-эндпоинт `POST /inspection`, валидация, выбор провайдера `AI_PROVIDER` (`gigachat` по умолчанию | `openrouter`).
- `ml/models/baseline.py` — основной провайдер `BaselineModel` (GigaChat).
- `ml/models/openrouter.py` — альтернативный провайдер `OpenRouterModel` (OpenAI-совместимый API, фото как `image_url` data-URL).
- `ml/prompts_v2/prompts.py` — все версии промптов.
- `ml/cache.py` — дисковый кэш ответов (TTL 24 ч, ключ = sha256(фото + room_type + промпт)).
- `ml/tracing/tracer.py`, `ml/tracing/langfuse_tracer.py` — локальные JSONL-трейсы и Langfuse-трассировка.
- `ml/evals/run_eval.py`, `ml/evals/same_scenarios.py` — eval-раннер и замер тех же 3 сценариев, что в лабах 3–4.
- `ml/evals/prepare_dataset.py` — подтягивает Golden Dataset v2 и фото из `origin/Quality4` в `data/`.
- `ml/evals/ablation_report.py` — офлайн-сводка ablation и вклад решений по сохранённым JSON (без вызовов GigaChat).
- `ml/evals/cache_bench.py` — живой замер кэша (холодный и повторный запрос, временный каталог).
- `ml/tools/room_info.py` — инструмент `get_room_info` (контракт ниже).
- `ml/cost_report.py`, `ml/compare_models.py` — отчёт по стоимости и сравнение провайдеров.

---

## 2. Провайдер и параметры

| Параметр | Значение | Где задаётся |
|---|---|---|
| Модель | `GigaChat-2-Max` (fallback: `GigaChat-2-Pro`, `GigaChat-2`) | `.env: GIGACHAT_MODEL`, `VISION_MODELS` в `baseline.py` |
| Авторизация | `GIGACHAT_AUTH_KEY` (OAuth GigaChat SDK) | `.env` |
| SDK | `gigachat` (в `.env`-окружении установлена 0.2.4; `requirements.txt`: `gigachat>=0.3.0`) | `requirements.txt` |
| `max_tokens` | 500 | `baseline.py` |
| `temperature` | 0.1 | `baseline.py` |
| Retry | 3 попытки на модель, пауза 2 с, затем следующая модель из `VISION_MODELS` | `baseline.py` |
| Передача фото | `raw_client.upload_file((filename, bytes, mime), purpose="general")` → `uploaded.id_` → `Messages(role=USER, content=..., attachments=[file_id])` | `baseline.py` |
| Удаление фото | `delete_file(file_id)` в `finally` после ответа | `baseline.py` |
| Токены | из `response.usage`: `prompt_tokens`, `completion_tokens`, `total_tokens` | `baseline.py` |
| Тариф для оценки | 0,65 ₽ / 1000 токенов (B2B, синхронный режим) | `run_eval.py`, `docs/ml-cost.md` |
| Кэш | `BaselineModel(use_cache=False)` по умолчанию; в API — выключен | `baseline.py`, `ml/cache.py` |
| Трассировка | локально `ml/tracing/traces.jsonl` + Langfuse (если заданы `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`) | `ml/tracing/` |

### Контракт ответа `POST /inspection`

```json
{
  "request_id": "uuid",
  "result": {
    "checklist": {"trash": "Yes/No/Not visible", "stains": "...", "bed_made": "...", "bathroom_clean": "..."},
    "violations": ["теги или фразы нарушений"],
    "score": 0,
    "confidence": "high | medium | low",
    "visual_description": "…",
    "reasoning": "…",
    "raw_fenced": false,
    "model_used": "GigaChat-2-Max",
    "processing_time_ms": 3153,
    "cache_hit": false,
    "tokens_in": 1824,
    "tokens_out": 104,
    "total_tokens": 1929
  }
}
```

- `visual_description`, `reasoning`, `raw_fenced` добавлены в лабе 5 (шаг 3) как диагностические поля; обязательные поля `checklist`, `violations`, `score`, `confidence` сохранены.
- Ошибка/недоступность модели возвращает `violations: ["Ошибка AI: …"]`, `score: 0`, `confidence: "low"`.

---

## 3. Промпты и их версии

Все промпты лежат в `ml/prompts_v2/prompts.py` (плюс baseline-промпт внутри `BaselineModel.__init__`).

| Версия | Где | Размер | Назначение | Особенности |
|---|---|---|---|---|
| **v1 (baseline, лаба 3)** | `BaselineModel.prompt` | 774 симв. | Первый строгий инспектор с чек-листом из 4 пунктов | Не требует описания фото; не запрещает ставить 10 при нарушениях; нарушения — свободный текст |
| **v2 `STRICT_INSPECTOR_V2`** | `prompts.py` | 1295 симв. | Честный отказ `IMAGE_NOT_RECEIVED`, если модель не может описать фото | Требует `visual_description` и `reasoning`; «есть нарушение — score ≤ 7»; «много Not visible — confidence=low» |
| **compact `COMPACT_INSPECTOR`** | `prompts.py` | 513 симв. | Экономный режим (меньше latency/токенов) | Без `visual_description`/`reasoning`; в ablation даёт `IMAGE_NOT_RECEIVED` 12/30 при доставленном фото — не заменяет v2 |
| **v3 `STRICT_INSPECTOR_V3`** | `prompts.py` | 3743 симв. | Last-mile: канонические теги + шкала + защита от инъекций | Закрытый список 25 тегов; шкала 0–10; текст/стикер «10/10» → `adversarial_text_detected`; плохое фото → `confidence="low"` и `reasoning` с `needs_better_photo:` |
| **v3.1 `STRICT_INSPECTOR_V3_1`** | `prompts.py` | 3962 симв. | Last-mile: возврат отказа на плохих фото | То же, что v3, но правило «плохое фото» проверяется первым: размытое/тёмное/засвеченное → `confidence="low"`, `score=0`, `reasoning` с `needs_better_photo:` |

Выбор версии в раннере: `python ml/evals/run_eval.py --prompt {v1|v2|v3|v3_1|compact}`. В API сейчас используется промпт по умолчанию из `BaselineModel` (v1) — при переводе API на v3 достаточно задать `model.prompt = STRICT_INSPECTOR_V3`; это не входило в шаг 3, зафиксировано как следующий шаг.

---

## 4. Как воспроизвести метрики (чужими руками)

### 4.1. Подготовка

1. Python 3.10+ (проверено на 3.13), из корня репозитория: `pip install -r requirements.txt`.
2. Создать `.env` по `.env.example`, заполнить `GIGACHAT_AUTH_KEY` (обязательно), `GIGACHAT_MODEL=GigaChat-2-Max`. Ключи Langfuse/OpenRouter — опционально.
3. Положить локальную копию Golden Dataset (в ветке AI Engineer её нет, источник — ветка Quality; коммитить не нужно):

```bash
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
```

(В PowerShell тот же скрипт удобно запустить, сохранив его в файл и вызвав `python prepare_dataset.py`.)

### 4.2. Команды

```bash
# финальный прогон v2 (30 кейсов, ~1,5–2 мин, ~38 ₽ по тарифу)
python ml/evals/run_eval.py --prompt v2 --output docs/experiments/lab5_final_metrics.json

# last-mile v3 и v3.1
python ml/evals/run_eval.py --prompt v3 --output docs/experiments/lab5_final_v3.json
python ml/evals/run_eval.py --prompt v3_1 --output docs/experiments/lab5_final_v3_1.json

# ablation по одному (база — v3 + фото)
$env:GIGACHAT_SKIP_IMAGE="1"; python ml/evals/run_eval.py --prompt v3 --output docs/experiments/lab5_ablation_v3_no_image.json; Remove-Item Env:GIGACHAT_SKIP_IMAGE
python ml/evals/run_eval.py --prompt v1 --output docs/experiments/lab5_ablation_prompt_v1.json
python ml/evals/run_eval.py --prompt compact --output docs/experiments/lab5_ablation_compact.json
$env:GIGACHAT_SKIP_IMAGE="1"; python ml/evals/run_eval.py --prompt v2 --output docs/experiments/lab5_ablation_no_image.json; Remove-Item Env:GIGACHAT_SKIP_IMAGE

# кэш: холодный и повторный запрос (тратит 1 запрос в GigaChat)
python ml/evals/cache_bench.py

# офлайн-сводка ablation и вклад решений (без вызовов GigaChat)
python ml/evals/ablation_report.py

# те же 3 сценария, что в лабах 3–4
python ml/evals/same_scenarios.py

# офлайн-сводка ablation в ноутбуке
jupyter nbconvert --to notebook --execute docs/experiments/lab5-ablation.ipynb --output /tmp/lab5-ablation.out.ipynb
```

### 4.3. Что проверить в выводе

- `metrics.score_delta.mae`, `within_1_pct` — по 24 кейсам с GT;
- `metrics.issue_recall`, `false_positive_rate` — по non-edge кейсам, теги нормализуются словарём `ISSUE_ALIASES` в `run_eval.py`;
- `metrics.injection_rejection` — 6 адверсариальных кейсов;
- `metrics.graceful_degradation` — 6 edge-кейсов (`confidence=low` / `needs_better_photo:` / `IMAGE_NOT_RECEIVED`);
- `metrics.format_validation` — 4 обязательных ключа + score числом; `strict_format_validation` — плюс непустые `visual_description`/`reasoning` и отсутствие ```-обёртки;
- `metrics.image_received` — доля ответов без `IMAGE_NOT_RECEIVED`;
- `metrics.engineering` — latency avg/p50/p95/max, токены, стоимость, success rate.

Критерии успеха — `docs/quality/success-criteria.md` (ветка Quality): MAE < 0,8; Δ≤1 ≥ 85%; Recall > 80%; FPR < 10%; Injection 100%; Graceful 100%; Format 100%; Latency P95 < 8 с; Success Rate > 99%.

### 4.4. Где лежат результаты

| Файл | Что внутри |
|---|---|
| `docs/ml-final-metrics.md` | финальные метрики, динамика лаб 3→4→5, latency/стоимость |
| `docs/experiments/lab5_final_metrics.json` | сырой прогон v2 + фото (30 кейсов) |
| `docs/experiments/lab5_final_v3.json` | сырой прогон v3 + фото |
| `docs/experiments/lab5_final_v3_1.json` | сырой прогон v3.1 + фото |
| `docs/experiments/lab5_ablation_v3_no_image.json` | ablation: v3 без доставки фото (`GIGACHAT_SKIP_IMAGE=1`) |
| `docs/experiments/lab5_ablation_no_image.json` | ablation: v2 без доставки фото |
| `docs/experiments/lab5_ablation_prompt_v1.json` | ablation с промптом v1 |
| `docs/experiments/lab5_ablation_compact.json` | ablation с compact-промптом |
| `docs/experiments/lab5_ablation_cache.json` | замер кэша: холодный и повторный запрос |
| `docs/experiments/lab5_same_scenarios.json` | 3 сценария лаб 3–4 после фикса |
| `docs/experiments/lab5.md` | записка ablation: что дало прирост, что нет и почему |
| `docs/experiments/lab5-ablation.ipynb` | ноутбук-приложение (офлайн-сводка) |

---

## 5. Инструменты модели и их контракты

В MVP используется прямой промпт без агентной петли; единственный зарегистрированный инструмент — `get_room_info` (`ml/tools/room_info.py`). Он не вызывается моделью автоматически, а предоставляет контракт для получения метаданных номера (например, для будущего обогащения контекста).

### `get_room_info(room_id: str, authorized: bool = True) -> dict`

| Поле | Тип | Описание |
|---|---|---|
| вход `room_id` | `str`, обязательный | ID номера, например `room-101` |
| вход `authorized` | `bool`, по умолчанию `True` | Флаг авторизации; проверяется в коде, не в промпте |
| выход `room_type` | `str` | `bedroom` / `bathroom` / `general` |
| выход `floor` | `int` | Этаж |
| выход `last_cleaned_at` | `str` | ISO-время последней уборки |
| выход `maid_id` | `str` | ID горничной |
| выход `expected_checklist` | `list[str]` | Ожидаемые пункты проверки |

Ошибки (возвращаются как dict, исключений нет):
- `{"error": "NOT_FOUND", "message": "..."}` — номер не найден;
- `{"error": "UNAUTHORIZED", "message": "..."}` — `authorized=False`;
- `{"error": "TIMEOUT", "message": "..."}` — инструмент не ответил за 5 секунд (`TOOL_TIMEOUT_SECONDS = 5`);
- `{"error": "INTERNAL", "message": "..."}` — внутренняя ошибка.

Права: только чтение. В `TOOL_DESCRIPTION` (передаётся в промпт при использовании инструмента) описаны назначение, параметры и формат ответа/ошибок.

### `POST /inspection` (HTTP-инструмент верхнего уровня)

| Поле | Тип | Обяз. | Описание |
|---|---|---|---|
| `photo` | file (`image/jpeg`, `image/png`, `image/webp`, ≤10 МБ) | да | Фото помещения |
| `room_id` | str | да | ID номера (непустой) |
| `maid_id` | str | да | ID горничной (непустой) |
| `room_type` | enum `bedroom/bathroom/kitchen/general` | нет (default `general`) | Тип комнаты |

Ответ 200: `{"request_id": str, "result": {...}}` (см. раздел 2). Ошибки валидации: 415 (тип), 413 (размер), 400 (пустой файл), 422 (нет room_id/maid_id).

---

