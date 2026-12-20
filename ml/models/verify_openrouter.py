"""
Офлайн-проверка OpenRouter-адаптера без сети и без ключей.

  python ml/models/verify_openrouter.py

Подменяет requests.post фейком и Langfuse-клиент in-memory экспортером,
проверяет: формат запроса (image_url data URL), контракт ответа, usage,
retry/fallback, ошибки HTTP, кэш, локальный JSONL и Langfuse-спаны.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

import ml.models.openrouter as or_mod
import ml.tracing.tracer as tracer_mod
from ml.models.openrouter import OpenRouterModel
from ml.tracing.langfuse_tracer import LangfuseTracer


class FakeResponse:
    def __init__(self, status_code: int, data: dict | None = None, text: str | None = None):
        self.status_code = status_code
        self._data = data if data is not None else {}
        self.text = text if text is not None else json.dumps(self._data, ensure_ascii=False)

    def json(self):
        return self._data


def chat_completion(content: str, *, tokens_in=1500, tokens_out=80, cost=0.00042) -> FakeResponse:
    return FakeResponse(200, {
        "id": "gen-test",
        "model": "test/model",
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {
            "prompt_tokens": tokens_in,
            "completion_tokens": tokens_out,
            "total_tokens": tokens_in + tokens_out,
            "cost": cost,
        },
    })


GOOD_JSON = json.dumps({
    "visual_description": "Кровать заправлена, пол чистый, сантехника не видна.",
    "checklist": {
        "trash": "No",
        "stains": "No",
        "bed_made": "No",
        "bathroom_clean": "Not visible",
    },
    "violations": [],
    "score": 9,
    "confidence": "high",
    "reasoning": "Видимых нарушений нет.",
}, ensure_ascii=False)

IMAGE_NOT_RECEIVED_JSON = json.dumps({
    "checklist": {},
    "violations": ["IMAGE_NOT_RECEIVED"],
    "score": 0,
    "confidence": "low",
    "reasoning": "Image not received",
}, ensure_ascii=False)


def main() -> int:
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from langfuse import Langfuse
    from langfuse._client.attributes import LangfuseOtelSpanAttributes as Attr

    errors = []

    def check(condition: bool, message: str) -> None:
        if condition:
            print(f"  [OK] {message}")
        else:
            print(f"  [FAIL] {message}")
            errors.append(message)

    photo = PROJECT_ROOT / "test.jpg"
    original_post = or_mod.requests.post
    original_sleep = or_mod.time.sleep
    original_get_tracer = or_mod.get_tracer
    original_traces_file = tracer_mod.TRACES_FILE
    original_cache_get = or_mod.response_cache.get
    original_cache_put = or_mod.response_cache.put
    original_env = {k: os.environ.get(k) for k in ("OPENROUTER_API_KEY",)}

    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key="pk-lf-offline-test",
        secret_key="sk-lf-offline-test",
        host="http://localhost:3000",
        environment="test",
        span_exporter=exporter,
    )
    scores = []
    client.create_score = lambda **kwargs: scores.append(kwargs)
    tracer = LangfuseTracer(client)

    try:
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key"
        or_mod.time.sleep = lambda _: None
        or_mod.get_tracer = lambda: tracer

        with tempfile.TemporaryDirectory() as tmp:
            traces_path = Path(tmp) / "traces.jsonl"
            tracer_mod.TRACES_FILE = traces_path

            def reset_case():
                exporter.clear()
                scores.clear()
                traces_path.unlink(missing_ok=True)

            def local_traces():
                if not traces_path.exists():
                    return []
                return [json.loads(x) for x in traces_path.read_text(encoding="utf-8").splitlines()]

            # --- 1. Без ключа ---
            print("\n[1] Проверка отсутствия ключа")
            os.environ.pop("OPENROUTER_API_KEY", None)
            try:
                OpenRouterModel(api_key=None)
                check(False, "без OPENROUTER_API_KEY выбрасывается ValueError")
            except ValueError:
                check(True, "без OPENROUTER_API_KEY выбрасывается ValueError")
            os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key"

            # --- 2. Успешный вызов + Langfuse + локальный JSONL ---
            print("\n[2] Успешный вызов (200) + Langfuse + JSONL")
            reset_case()
            captured = {}

            def fake_post_ok(url, headers=None, json=None, timeout=None, proxies=None):
                captured.update({"url": url, "headers": headers, "json": json, "timeout": timeout})
                return chat_completion(GOOD_JSON)

            or_mod.requests.post = fake_post_ok
            model = OpenRouterModel(models=["test/vision-model"], prompt="PROMPT", api_key="sk-or-test-key", timeout=30)
            result = model.analyze_photo(str(photo), room_type="bedroom")
            client.flush()

            check(captured["url"] == "https://openrouter.ai/api/v1/chat/completions", "URL chat/completions верный")
            check(captured["headers"].get("Authorization") == "Bearer sk-or-test-key", "Authorization header передан")
            body = captured["json"]
            check(body.get("model") == "test/vision-model", "model передан в теле запроса")
            user_content = body["messages"][1]["content"]
            image_part = next((p for p in user_content if p.get("type") == "image_url"), None)
            check(
                image_part is not None and image_part["image_url"]["url"].startswith("data:image/jpeg;base64,"),
                "изображение передано как image_url data:image/jpeg;base64",
            )
            check(body["messages"][0]["content"] == "PROMPT", "системный промпт передан")
            check(body.get("usage", {}).get("include") is True, "usage.include=true для получения стоимости")

            r = result["result"]
            check(r["score"] == 9 and r["confidence"] == "high", "контракт ответа: score=9, confidence=high")
            check(r["model_used"] == "test/vision-model", "model_used заполнен")
            check(r["tokens_in"] == 1500 and r["tokens_out"] == 80 and r["total_tokens"] == 1580,
                  "токены из usage разобраны")
            check(r["cache_hit"] is False, "cache_hit=False")
            check((model.last_raw_result or {}).get("visual_description", "").startswith("Кровать"),
                  "last_raw_result содержит visual_description")
            check((model.last_usage or {}).get("cost") == 0.00042, "стоимость usage.cost сохранена")

            spans = exporter.get_finished_spans()
            by_name = {s.name: s for s in spans}
            root = by_name.get("inspection")
            gen = by_name.get("openrouter.chat")
            check(root is not None and gen is not None, "спаны inspection и openrouter.chat созданы")
            if root and gen:
                check(gen.parent is not None and gen.parent.span_id == root.context.span_id,
                      "openrouter.chat вложен в inspection")
                check(gen.attributes.get(Attr.OBSERVATION_MODEL) == "test/vision-model",
                      "модель записана в generation")
                check("1580" in str(gen.attributes.get(Attr.OBSERVATION_USAGE_DETAILS)),
                      "usage_details содержит total=1580")
                input_raw = str(gen.attributes.get(Attr.OBSERVATION_INPUT) or "")
                check("base64," not in input_raw, "input generation не содержит base64-картинку")
                check(root.attributes.get(Attr.TRACE_NAME) == "inspection", "trace_name=inspection")
            score_map = {s.get("name"): s.get("value") for s in scores}
            check(score_map.get("image_received") == 1.0, "score image_received=1.0")
            check(score_map.get("inspection_score") == 9.0, "score inspection_score=9.0")

            local = local_traces()
            check(len(local) == 1, "локальный JSONL: 1 запись")
            if local:
                check(local[0].get("provider") == "openrouter" and local[0].get("model") == "test/vision-model",
                      "локальный трейс содержит provider=openrouter и model")
                check(local[0].get("langfuse_trace_id") == model.last_langfuse_trace_id,
                      "локальный трейс связан с Langfuse trace_id")

            # --- 3. IMAGE_NOT_RECEIVED: image_received=0, без inspection_score ---
            print("\n[3] Ответ IMAGE_NOT_RECEIVED")
            reset_case()
            or_mod.requests.post = lambda *a, **k: chat_completion(IMAGE_NOT_RECEIVED_JSON)
            model3 = OpenRouterModel(models=["test/vision-model"], api_key="sk-or-test-key")
            res3 = model3.analyze_photo(str(photo), room_type="bedroom")
            client.flush()
            check("IMAGE_NOT_RECEIVED" in res3["result"]["violations"], "violations содержит IMAGE_NOT_RECEIVED")
            score_map3 = {s.get("name"): s.get("value") for s in scores}
            check(score_map3.get("image_received") == 0.0, "score image_received=0.0")
            check("inspection_score" not in score_map3, "inspection_score не выставлен при IMAGE_NOT_RECEIVED")

            # --- 4. Retry на 429 ---
            print("\n[4] Retry на HTTP 429")
            reset_case()
            state = {"n": 0}

            def fake_post_429(url, **kwargs):
                state["n"] += 1
                if state["n"] == 1:
                    return FakeResponse(429, {"error": {"message": "rate limited"}})
                return chat_completion(GOOD_JSON)

            or_mod.requests.post = fake_post_429
            model4 = OpenRouterModel(models=["test/vision-model"], api_key="sk-or-test-key", max_attempts=2)
            res4 = model4.analyze_photo(str(photo), room_type="bedroom")
            client.flush()
            check(state["n"] == 2, "после 429 выполнена повторная попытка")
            check(res4["result"]["score"] == 9, "повторная попытка успешна")
            gens4 = [s for s in exporter.get_finished_spans() if s.name == "openrouter.chat"]
            levels4 = [s.attributes.get(Attr.OBSERVATION_LEVEL) for s in gens4]
            check(len(gens4) == 2 and levels4.count("ERROR") == 1,
                  "в Langfuse 2 generation: ERROR и успешный")
            local4 = local_traces()
            check([x["status"] for x in local4] == ["error", "success"],
                  "локальный JSONL: error -> success")

            # --- 5. Fallback между моделями ---
            print("\n[5] Fallback: первая модель 400 -> вторая успешна")
            reset_case()
            calls5 = []

            def fake_post_fallback(url, **kwargs):
                model_id = kwargs["json"]["model"]
                calls5.append(model_id)
                if model_id == "bad/model":
                    return FakeResponse(400, {"error": {"message": "model not found"}})
                return chat_completion(GOOD_JSON)

            or_mod.requests.post = fake_post_fallback
            model5 = OpenRouterModel(models=["bad/model", "good/model"], api_key="sk-or-test-key", max_attempts=2)
            res5 = model5.analyze_photo(str(photo), room_type="bedroom")
            client.flush()
            check(calls5 == ["bad/model", "good/model"], "400 не ретраится, сразу переход к fallback-модели")
            check(res5["result"]["model_used"] == "good/model", "model_used = good/model")
            check(res5["result"]["score"] == 9, "fallback вернул корректный результат")
            gens5 = [s for s in exporter.get_finished_spans() if s.name == "openrouter.chat"]
            check(len(gens5) == 2 and gens5[0].attributes.get(Attr.OBSERVATION_MODEL) == "bad/model"
                  and gens5[1].attributes.get(Attr.OBSERVATION_MODEL) == "good/model",
                  "в Langfuse видны generation обеих моделей")

            # --- 6. HTTP 401: ошибка по контракту ---
            print("\n[6] HTTP 401 -> ошибка по контракту")
            reset_case()
            or_mod.requests.post = lambda *a, **k: FakeResponse(
                401, {"error": {"message": "No auth credentials found"}}, text='{"error":"No auth credentials found"}'
            )
            model6 = OpenRouterModel(models=["test/vision-model"], api_key="sk-or-test-key")
            res6 = model6.analyze_photo(str(photo), room_type="bedroom")
            client.flush()
            check(res6["result"]["violations"][0].startswith("Ошибка AI: OpenRouter HTTP 401"),
                  "ошибка 401 вернулась по контракту")
            failed6 = [s for s in exporter.get_finished_spans()
                       if s.name == "openrouter.chat" and s.attributes.get(Attr.OBSERVATION_LEVEL) == "ERROR"]
            check(len(failed6) == 1, "401 не ретраится (1 ERROR generation)")
            if failed6:
                check("401" in str(failed6[0].attributes.get(Attr.OBSERVATION_STATUS_MESSAGE) or ""),
                      "status_message содержит код 401")

            # --- 7. Кэш ---
            print("\n[7] Кэш повторного запроса")
            reset_case()
            cache_store = {}
            or_mod.response_cache.get = lambda key: cache_store.get(key)
            or_mod.response_cache.put = lambda key, value: cache_store.__setitem__(key, value)
            post_count = {"n": 0}

            def fake_post_cache(url, **kwargs):
                post_count["n"] += 1
                return chat_completion(GOOD_JSON)

            or_mod.requests.post = fake_post_cache
            model7 = OpenRouterModel(models=["test/vision-model"], api_key="sk-or-test-key", use_cache=True)
            first = model7.analyze_photo(str(photo), room_type="bedroom")
            second = model7.analyze_photo(str(photo), room_type="bedroom")
            client.flush()
            check(first["result"]["cache_hit"] is False, "первый запрос: cache_hit=False")
            check(second["result"]["cache_hit"] is True and second["result"]["total_tokens"] == 0,
                  "второй запрос: cache_hit=True, токены=0")
            check(post_count["n"] == 1, "HTTP-вызов выполнен только 1 раз")

    finally:
        or_mod.requests.post = original_post
        or_mod.time.sleep = original_sleep
        or_mod.get_tracer = original_get_tracer
        tracer_mod.TRACES_FILE = original_traces_file
        or_mod.response_cache.get = original_cache_get
        or_mod.response_cache.put = original_cache_put
        for k, v in original_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        try:
            client.shutdown()
        except Exception:
            pass

    print()
    if errors:
        print(f"ПРОВЕРКА OPENROUTER ПРОВАЛЕНА: {len(errors)} ошибок")
        return 1
    print("ПРОВЕРКА OPENROUTER ПРОЙДЕНА")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
