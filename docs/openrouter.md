# OpenRouter как альтернативный vision-провайдер

Помимо GigaChat добавлен провайдер [OpenRouter](https://openrouter.ai) (OpenAI-совместимый API).
Это позволяет пробовать другие мультимодальные модели на тех же сценариях и промптах и сравнивать
их с GigaChat по качеству, скорости и стоимости.

## Что реализовано

- `ml/models/openrouter.py` — класс `OpenRouterModel` с тем же контрактом `analyze_photo`,
  что и у GigaChat `BaselineModel`: `checklist / violations / score / confidence / model_used /
  tokens / latency / cache_hit`.
- Изображение передаётся как `image_url` с data-URL (`data:image/jpeg;base64,...`) — стандартный
  способ для OpenAI-совместимых API, модель реально видит фото.
- Fallback-цепочка моделей и retry: повторы только для «временных» ошибок (429, 5xx, таймауты);
  400/401/402 сразу переходят к следующей модели.
- Кэш (`ml/cache.py`) работает так же, как для GigaChat.
- Langfuse-трассировка: тот же trace `inspection`, внутри generation `openrouter.chat`
  (модель, промпт, ответ, токены, latency, ошибки, стоимость). Base64-картинка в Langfuse
  не отправляется. Локальный JSONL-трейс пишется с `provider: "openrouter"`.
- `backend/routers/ai.py` — выбор провайдера через `AI_PROVIDER` (по умолчанию `gigachat`).
- `ml/compare_models.py` — скрипт сравнения GigaChat vs OpenRouter на одинаковых сценариях.

## Включение

1. Получить ключ на openrouter.ai → **Keys** и добавить в `.env`:
   ```dotenv
   OPENROUTER_API_KEY=sk-or-...
   OPENROUTER_MODEL=google/gemini-2.5-flash
   # необязательно:
   # OPENROUTER_FALLBACK_MODELS=openai/gpt-4o-mini,qwen/qwen2.5-vl-72b-instruct
   ```
2. Проверить адаптер офлайн (без сети и без ключа):
   ```bash
   python ml/models/verify_openrouter.py
   ```
3. Быстрая живая проверка одной модели:
   ```bash
   python ml/models/openrouter.py
   ```
4. Сравнение с GigaChat на 3 сценариях (bedroom / bathroom / general):
   ```bash
   python ml/compare_models.py
   # или явно:
   python ml/compare_models.py --openrouter-models google/gemini-2.5-flash,openai/gpt-4o-mini
   ```
   Результаты: `docs/experiments/openrouter_compare.json` и `.md`.
5. (Опционально) переключить API на OpenRouter:
   ```dotenv
   AI_PROVIDER=openrouter
   ```
   GigaChat при этом остаётся рабочим вариантом — переключение обратно одной строкой.

## Рекомендуемые модели для пробы

| Модель | Чем интересна |
|--------|---------------|
| `google/gemini-2.5-flash` | дешёвая и быстрая, сильное vision-качество |
| `google/gemini-2.5-flash-lite` | ещё дешевле, для массовых проверок |
| `openai/gpt-4o-mini` | дешёвая, стабильный JSON-вывод |
| `qwen/qwen2.5-vl-72b-instruct` | открытая vision-модель, дёшево |

Актуальные цены — на странице модели в OpenRouter (`usage.cost` возвращается в ответе API
и попадает в Langfuse и в отчёт сравнения).

## Важно: доступ из РФ

OpenRouter может блокировать запросы из некоторых регионов
(`403 Access denied by security policy`). Если живые вызовы не проходят:
- использовать VPN/прокси и указать его в `.env`: `OPENROUTER_PROXY=http://host:port`;
- либо запускать сравнение с машины/сервера с доступом к openrouter.ai.

## Файлы

- `ml/models/openrouter.py` — адаптер OpenRouter (+ запуск как скрипт).
- `ml/models/verify_openrouter.py` — офлайн-проверка адаптера.
- `ml/compare_models.py` — сравнение моделей, JSON + markdown-отчёт.
- `backend/routers/ai.py` — выбор провайдера через `AI_PROVIDER`.
- `.env.example` — все переменные OpenRouter.
