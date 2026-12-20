# Langfuse-трассировка LLM-вызовов

Трассировка вызовов модели через [Langfuse](https://langfuse.com) (Python SDK v5, OpenTelemetry).
Локальный JSONL-трейсер (`ml/tracing/traces.jsonl`) и `dashboard.html` продолжают работать как раньше.

## Что попадает в Langfuse

Один запрос `BaselineModel.analyze_photo` = один trace `inspection`:

```
trace inspection  (span)
  metadata: request_id, room_type, photo_sha256, image_bytes,
            prompt_sha256, prompt_chars
  input:    room_type, photo_sha256, image_bytes
  output:   score, confidence, violations, checklist, model_used,
            cache_hit, tokens_in, tokens_out, processing_time_ms
  scores:   image_received (1/0)
            inspection_score (0–10, если изображение дошло до модели)
  └── generation gigachat.chat  (на каждую попытку вызова / fallback-модель)
        model: GigaChat-2-Max / GigaChat-2-Pro / GigaChat-2
        input: messages (системный и пользовательский промпт),
               attachments: [{type, has_data, data_chars}] — без base64
        model_parameters: temperature, max_tokens
        output: сырой ответ модели
        usage_details: input / output / total токенов
        metadata: request_id, model, status, latency_ms
        при ошибке: level=ERROR, status_message=текст ошибки

При попадании в кэш generation не создаётся: в корневом span `cache_hit=true`,
токены = 0.
```

Что **не** отправляется в Langfuse: base64-содержимое фотографии и ключи API.
В generation уходит только описание вложения (тип, наличие данных, длина).

## Включение

1. Установить зависимость:
   ```bash
   pip install -r requirements.txt
   ```
2. Создать проект в Langfuse (Cloud или self-hosted) и взять ключи в
   **Project Settings → API Keys**.
3. Скопировать `.env.example` → `.env` (или дописать в существующий `.env`):
   ```dotenv
   LANGFUSE_PUBLIC_KEY=pk-lf-...
   LANGFUSE_SECRET_KEY=sk-lf-...
   LANGFUSE_HOST=https://cloud.langfuse.com
   LANGFUSE_ENVIRONMENT=development
   ```
   Для US-региона Cloud: `LANGFUSE_HOST=https://us.cloud.langfuse.com`.
   Для self-hosted — адрес своего инстанса (например, `http://localhost:3000`).
4. Перезапустить приложение/скрипт. В логах появится:
   `Langfuse-трассировка включена: host=..., environment=...`

Если ключи не заданы, трассировщик автоматически переходит в no-op режим:
приложение работает как раньше, ошибок нет.

## Проверка

### Офлайн (без сети и без ключей)

```bash
python ml/tracing/verify_langfuse.py --offline
```

Скрипт поднимает Langfuse-клиент с in-memory экспортером спанов, подменяет
GigaChat фейком и проверяет:
- структуру `inspection` → `gigachat.chat` (вложенность, типы, модель);
- `usage_details` и output;
- отсутствие base64 в input;
- scores `image_received` и `inspection_score`;
- 9 ошибочных generation (`ERROR`) при полном отказе всех моделей fallback-цепочки;
- связь локального JSONL-трейса с `langfuse_trace_id`;
- no-op режим без ключей.

### Живой прогон

```bash
python ml/tracing/verify_langfuse.py --live
```

Делает реальный запрос через `BaselineModel` (тратит токены GigaChat),
выводит `trace_id` и ссылку на trace в Langfuse UI. Открыть UI и убедиться,
что trace `inspection` содержит generation `gigachat.chat`, токены, latency,
output и scores.

Также можно запустить API и отправить фото в `POST /inspection` — трейс
появится в Langfuse так же, как при `--live`.

## Файлы

- `ml/tracing/langfuse_tracer.py` — обёртка над Langfuse SDK v5, no-op при отсутствии ключей.
- `ml/tracing/tracer.py` — `TracedClient`: генерация `gigachat.chat` + локальный JSONL,
  в локальный трейс добавлено поле `langfuse_trace_id` (если Langfuse включён).
- `ml/models/baseline.py` — корневой trace `inspection`, метаданные запроса, scores.
- `ml/tracing/verify_langfuse.py` — офлайн/живая проверка.
- `requirements.txt` — зависимость `langfuse>=5.3.0`.
- `.env.example` — пример переменных окружения (без секретов).
