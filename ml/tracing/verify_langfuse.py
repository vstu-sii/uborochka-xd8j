"""
Проверка Langfuse-трассировки.

  python ml/tracing/verify_langfuse.py --offline
      Офлайн-проверка без сети и без ключей: поднимает Langfuse-клиент
      с in-memory экспортером спанов, подменяет GigaChat фейком и проверяет
      структуру trace: inspection -> gigachat.chat, токены, scores, отсутствие base64.

  python ml/tracing/verify_langfuse.py --live
      Реальный запрос через BaselineModel (тратит токены GigaChat) и
      отправка трейса в Langfuse. Нужны LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY
      (и GIGACHAT_AUTH_KEY в .env).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")


class FakeGigaChatClient:
    """Фейковый GigaChat-клиент для офлайн-проверки (без сети)."""

    def __init__(self):
        self.answer = json.dumps({
            "checklist": {
                "trash": "No",
                "stains": "No",
                "bed_made": "Yes",
                "bathroom_clean": "Not visible",
            },
            "violations": [],
            "score": 8,
            "confidence": "medium",
        }, ensure_ascii=False)
        self.calls = 0
        self.uploaded = []
        self.deleted = []

    def upload_file(self, file):
        # GigaChat SDK: file = (filename, bytes, content_type) -> UploadedFile с id_
        name = file[0] if isinstance(file, tuple) else getattr(file, "name", "photo.jpg")
        file_id = f"fake-file-{len(self.uploaded) + 1}"
        self.uploaded.append({"name": name, "file_id": file_id})
        return SimpleNamespace(id_=file_id, filename=name)

    def delete_file(self, file_id):
        self.deleted.append(file_id)

    def chat(self, chat_request):
        self.calls += 1
        # проверяем, что фото реально прикреплено к сообщению USER как file_id
        user_msgs = [m for m in chat_request.messages if getattr(m, "role", "") == "user"]
        assert user_msgs and user_msgs[-1].attachments == [f"fake-file-{len(self.uploaded)}"], (
            f"attachments не переданы в Messages: {getattr(user_msgs[-1], 'attachments', None)!r}"
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.answer))],
            usage=SimpleNamespace(prompt_tokens=1500, completion_tokens=64, total_tokens=1564),
        )


def run_offline() -> int:
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from langfuse import Langfuse
    from langfuse._client.attributes import LangfuseOtelSpanAttributes as Attr

    import ml.models.baseline as baseline_mod
    import ml.tracing.tracer as tracer_mod
    from ml.models.baseline import BaselineModel
    from ml.tracing.langfuse_tracer import LangfuseTracer, get_tracer, reset_tracer
    from ml.tracing.tracer import TracedClient

    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key="pk-lf-offline-test",
        secret_key="sk-lf-offline-test",
        host="http://localhost:3000",
        environment="test",
        span_exporter=exporter,
    )
    captured_scores = []
    client.create_score = lambda **kwargs: captured_scores.append(kwargs)

    tracer = LangfuseTracer(client)

    original_get_tracer = baseline_mod.get_tracer
    original_client_get_tracer = tracer_mod.get_langfuse_tracer
    original_traces_file = tracer_mod.TRACES_FILE
    original_env = {
        k: os.environ.get(k)
        for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")
    }

    errors = []

    def check(condition: bool, message: str) -> None:
        if condition:
            print(f"  [OK] {message}")
        else:
            print(f"  [FAIL] {message}")
            errors.append(message)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tracer_mod.TRACES_FILE = tmp_dir / "traces.jsonl"

            # --- 1. Полный проход BaselineModel с фейковым GigaChat ---
            baseline_mod.get_tracer = lambda: tracer
            tracer_mod.get_langfuse_tracer = lambda: tracer
            model = object.__new__(BaselineModel)
            model.model_name = "GigaChat-2-Max"
            model.use_cache = False
            model.prompt = "Ты — строгий инспектор. Ответь JSON."
            model.last_langfuse_trace_id = None
            fake_client = FakeGigaChatClient()
            model.raw_client = fake_client
            model.client = TracedClient(fake_client, model_name=model.model_name)

            photo = PROJECT_ROOT / "test.jpg"
            result = model.analyze_photo(str(photo), room_type="bedroom")
            client.flush()

            spans = exporter.get_finished_spans()
            by_name = {span.name: span for span in spans}
            print("\n[1] Офлайн-проверка структуры trace")

            check(fake_client.calls == 1, "GigaChat вызван 1 раз (фейк)")
            check(len(fake_client.uploaded) == 1 and fake_client.deleted == ["fake-file-1"],
                  "фото загружено через upload_file и удалено через delete_file")
            check(result["result"]["score"] == 8, "контракт ответа сохранён (score=8)")
            check("inspection" in by_name, "корневой span 'inspection' создан")
            check("gigachat.chat" in by_name, "generation 'gigachat.chat' создан")

            root = by_name.get("inspection")
            gen = by_name.get("gigachat.chat")
            if root and gen:
                check(root.attributes.get(Attr.OBSERVATION_TYPE) == "span", "корневой span имеет тип span")
                check(root.attributes.get(Attr.TRACE_NAME) == "inspection", "trace_name = inspection")
                check(gen.attributes.get(Attr.OBSERVATION_TYPE) == "generation", "generation имеет тип generation")
                check(gen.parent is not None and gen.parent.span_id == root.context.span_id,
                      "generation вложен в корневой trace")
                check(gen.attributes.get(Attr.OBSERVATION_MODEL) == "GigaChat-2-Max",
                      "модель записана в generation")

                usage_raw = gen.attributes.get(Attr.OBSERVATION_USAGE_DETAILS)
                check(usage_raw is not None and "1564" in str(usage_raw),
                      "usage_details содержит total=1564")
                output_raw = str(gen.attributes.get(Attr.OBSERVATION_OUTPUT) or "")
                check('"score": 8' in output_raw or '"score":8' in output_raw,
                      "output generation содержит ответ модели")

                input_raw = str(gen.attributes.get(Attr.OBSERVATION_INPUT) or "")
                check("FAKE_BASE64" not in input_raw and "base64," not in input_raw,
                      "input generation не содержит base64-картинку")

                trace_id = model.last_langfuse_trace_id
                check(trace_id is not None and len(trace_id) > 0, "trace_id доступен (last_langfuse_trace_id)")

            local_lines = (tmp_dir / "traces.jsonl").read_text(encoding="utf-8").strip().splitlines()
            check(len(local_lines) == 1, "локальный JSONL-трейс записан (1 строка)")
            if local_lines:
                local_trace = json.loads(local_lines[0])
                check(local_trace.get("status") == "success", "локальный трейс: status=success")
                check(local_trace.get("langfuse_trace_id") == model.last_langfuse_trace_id,
                      "локальный трейс связан с Langfuse trace_id")

            score_names = {s.get("name"): s.get("value") for s in captured_scores}
            check(score_names.get("image_received") == 1.0, "score image_received=1.0")
            check(score_names.get("inspection_score") == 8.0, "score inspection_score=8.0")

            # --- 2. Ошибка модели: status=error, ошибка видна в Langfuse ---
            print("\n[2] Офлайн-проверка ошибки модели")

            class FailingChatClient:
                def chat(self, chat_request):
                    raise RuntimeError("boom")

            client2 = Langfuse(
                public_key="pk-lf-offline-test",
                secret_key="sk-lf-offline-test",
                host="http://localhost:3000",
                environment="test",
                span_exporter=exporter,
            )
            client2.create_score = lambda **kwargs: None
            tracer2 = LangfuseTracer(client2)
            baseline_mod.get_tracer = lambda: tracer2
            tracer_mod.get_langfuse_tracer = lambda: tracer2
            # Убираем sleep(2) на ретраях, чтобы проверка была быстрой
            original_sleep = baseline_mod.time.sleep
            baseline_mod.time.sleep = lambda _: None
            try:
                model.client = TracedClient(FailingChatClient(), model_name=model.model_name)
                # upload_file фейковый (FailingChatClient его не имеет) — ошибка должна быть в chat
                model.raw_client = fake_client
                err_result = model.analyze_photo(str(photo), room_type="bedroom")
            finally:
                baseline_mod.time.sleep = original_sleep
                client2.flush()

            check("Ошибка AI" in err_result["result"]["violations"][0], "ошибка вернулась по контракту")
            error_spans = exporter.get_finished_spans()
            failed_gens = [
                s for s in error_spans
                if s.name == "gigachat.chat" and s.attributes.get(Attr.OBSERVATION_LEVEL) == "ERROR"
            ]
            check(len(failed_gens) == 9,
                  "все 9 неудачных попыток (3 модели x 3 попытки) видны как generation со level=ERROR")
            failed_models = {str(s.attributes.get(Attr.OBSERVATION_MODEL)) for s in failed_gens}
            check(failed_models == {"GigaChat-2-Max", "GigaChat-2-Pro", "GigaChat-2"},
                  "в ошибках зафиксированы все модели fallback-цепочки")
            if failed_gens:
                check("boom" in str(failed_gens[0].attributes.get(Attr.OBSERVATION_STATUS_MESSAGE) or ""),
                      "status_message содержит текст ошибки")

        # --- 3. Без ключей: трассировщик выключен, ничего не ломается ---
        print("\n[3] Режим без ключей (no-op)")
        for k in original_env:
            os.environ.pop(k, None)
        reset_tracer()
        noop = get_tracer()
        check(noop.enabled is False, "без LANGFUSE_* ключей трассировщик выключен")
        with noop.request_trace(name="inspection") as span:
            span.update(output={"ok": True})
            span.score_trace(name="x", value=1.0)
        check(True, "no-op span не падает")

    finally:
        baseline_mod.get_tracer = original_get_tracer
        tracer_mod.get_langfuse_tracer = original_client_get_tracer
        tracer_mod.TRACES_FILE = original_traces_file
        for k, v in original_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        reset_tracer()
        try:
            client.shutdown()
        except Exception:
            pass

    print()
    if errors:
        print(f"ОФЛАЙН-ПРОВЕРКА ПРОВАЛЕНА: {len(errors)} ошибок")
        return 1
    print("ОФЛАЙН-ПРОВЕРКА ПРОЙДЕНА")
    return 0


def run_live() -> int:
    from ml.models.baseline import BaselineModel
    from ml.tracing.langfuse_tracer import get_tracer, reset_tracer

    reset_tracer()
    tracer = get_tracer()
    if not getattr(tracer, "enabled", False):
        print("Langfuse выключен: добавь LANGFUSE_PUBLIC_KEY и LANGFUSE_SECRET_KEY в .env")
        return 1

    photo = PROJECT_ROOT / "test.jpg"
    model = BaselineModel()
    result = model.analyze_photo(str(photo), room_type="bedroom")
    tracer.flush()

    print("\nОТВЕТ ПО КОНТРАКТУ")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    trace_id = model.last_langfuse_trace_id
    print(f"\nLangfuse trace_id: {trace_id}")
    url = tracer.get_trace_url(trace_id)
    if url:
        print(f"Langfuse trace URL: {url}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка Langfuse-трассировки")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true", help="офлайн-проверка без сети (по умолчанию)")
    group.add_argument("--live", action="store_true", help="реальный запрос в GigaChat + отправка в Langfuse")
    args = parser.parse_args()
    if args.live:
        return run_live()
    return run_offline()


if __name__ == "__main__":
    raise SystemExit(main())
