import json
import time
import uuid
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from datetime import datetime

try:
    from .langfuse_tracer import get_tracer as get_langfuse_tracer
except ImportError:  # запуск файла напрямую из ml/tracing
    from langfuse_tracer import get_tracer as get_langfuse_tracer

logger = logging.getLogger(__name__)

TRACES_FILE = Path("ml/tracing/traces.jsonl")


def append_local_trace(trace: Dict[str, Any]) -> None:
    """Дописывает один трейс в локальный JSONL-файл (одна строка = один вызов)."""
    TRACES_FILE.parent.mkdir(parents=True, exist_ok=True)
    with TRACES_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(trace, ensure_ascii=False) + "\n")


class TracedClient:
    """
    Обёртка над GigaChat client. Каждый вызов .chat() логируется
    в traces.jsonl с полным контекстом: промпт, ответ, latency, ошибки.
    Дополнительно, если настроен Langfuse, создаётся generation-наблюдение
    внутри текущего trace запроса.
    """

    def __init__(self, client, model_name: str):
        self.client = client
        self.model_name = model_name
        TRACES_FILE.parent.mkdir(parents=True, exist_ok=True)

    def chat(self, chat_request, request_id: Optional[str] = None) -> Any:
        request_id = request_id or str(uuid.uuid4())
        start = time.time()

        # Фактическая модель конкретного вызова (важно при fallback/retry)
        actual_model = getattr(chat_request, "model", None) or self.model_name

        # Сохраняем промпт (без base64 картинки — она огромная)
        prompt_snapshot = self._serialize_messages(chat_request)
        attachments_snapshot = self._serialize_attachments(chat_request)

        trace: Dict[str, Any] = {
            "trace_id": str(uuid.uuid4()),
            "request_id": request_id,
            "timestamp": datetime.now().isoformat(),
            "model": actual_model,
            "prompt": prompt_snapshot,
        }

        # Метаданные вызова для Langfuse (без base64-содержимого картинки)
        model_parameters = {}
        for param in ("temperature", "max_tokens"):
            value = getattr(chat_request, param, None)
            if value is not None:
                model_parameters[param] = value
        langfuse_input = {
            "messages": prompt_snapshot,
            "attachments": attachments_snapshot,
        }
        langfuse_metadata = {
            "request_id": request_id,
            "model": actual_model,
        }

        langfuse_tracer = get_langfuse_tracer()
        with langfuse_tracer.generation(
            name="gigachat.chat",
            model=actual_model,
            input=langfuse_input,
            metadata=langfuse_metadata,
            model_parameters=model_parameters or None,
        ) as generation:
            try:
                response = self.client.chat(chat_request)
                elapsed_ms = int((time.time() - start) * 1000)

                answer = response.choices[0].message.content if response.choices else ""
                usage = getattr(response, "usage", None)

                tokens_in = getattr(usage, "prompt_tokens", None) if usage else None
                tokens_out = getattr(usage, "completion_tokens", None) if usage else None
                total_tokens = getattr(usage, "total_tokens", None) if usage else None

                trace.update({
                    "status": "success",
                    "latency_ms": elapsed_ms,
                    "answer": answer,
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "total_tokens": total_tokens,
                })

                usage_details = {}
                if tokens_in is not None:
                    usage_details["input"] = int(tokens_in)
                if tokens_out is not None:
                    usage_details["output"] = int(tokens_out)
                if total_tokens is not None:
                    usage_details["total"] = int(total_tokens)

                langfuse_trace_id = getattr(generation, "trace_id", None)
                if langfuse_trace_id:
                    trace["langfuse_trace_id"] = langfuse_trace_id

                generation.update(
                    output=answer,
                    usage_details=usage_details or None,
                    metadata={
                        **langfuse_metadata,
                        "status": "success",
                        "latency_ms": elapsed_ms,
                    },
                    level="DEFAULT",
                )

            except Exception as e:
                elapsed_ms = int((time.time() - start) * 1000)
                trace.update({
                    "status": "error",
                    "latency_ms": elapsed_ms,
                    "error": str(e),
                })
                generation.update(
                    level="ERROR",
                    status_message=str(e),
                    metadata={
                        **langfuse_metadata,
                        "status": "error",
                        "latency_ms": elapsed_ms,
                        "error": str(e),
                    },
                )

        # Пишем трейс в JSONL (одна строка = один вызов)
        append_local_trace(trace)

        logger.info(f"[TRACE {trace['trace_id'][:8]}] {trace['status']} "
                    f"latency={trace['latency_ms']}ms")

        # Если была ошибка — пробрасываем её дальше (чтобы retry в baseline сработал)
        if trace["status"] == "error":
            raise Exception(trace["error"])

        return response

    def _serialize_messages(self, chat_request) -> list:
        """Превращает Messages в plain dict для лога (обрезает base64)."""
        result = []
        for msg in chat_request.messages:
            content = msg.content
            # Обрезаем длинные base64 (картинки) до "[IMAGE ~N bytes]"
            if isinstance(content, str) and "base64," in content:
                content = content.split("base64,")[0] + "base64,[IMAGE]"
            msg_attachments = getattr(msg, "attachments", None) or []
            item: Dict[str, Any] = {"role": msg.role, "content": content}
            if msg_attachments:
                # GigaChat передаёт в Messages.attachments список file_id загруженных файлов.
                item["attachments"] = [str(a) for a in msg_attachments]
            result.append(item)
        return result

    def _serialize_attachments(self, chat_request) -> List[Dict[str, Any]]:
        """Описывает вложения без передачи самих данных (base64) в Langfuse."""
        attachments = getattr(chat_request, "attachments", None) or []
        result: List[Dict[str, Any]] = []
        if not attachments:
            # В актуальном SDK вложения живут на сообщениях: Messages.attachments = [file_id, ...].
            for msg in getattr(chat_request, "messages", []) or []:
                for file_id in getattr(msg, "attachments", None) or []:
                    result.append({"type": "gigachat_file_id", "file_id": str(file_id)})
            return result
        for attachment in attachments:
            if isinstance(attachment, dict):
                data = attachment.get("data")
                result.append({
                    "type": attachment.get("type"),
                    "has_data": bool(data),
                    "data_chars": len(data) if isinstance(data, str) else 0,
                })
            else:
                dump = getattr(attachment, "model_dump", None)
                data = dump() if callable(dump) else {}
                result.append({
                    "type": data.get("type") if isinstance(data, dict) else None,
                    "has_data": bool(data.get("data")) if isinstance(data, dict) else False,
                })
        return result


def read_traces(limit: int = 100) -> list:
    """Читает последние N трейсов из JSONL."""
    if not TRACES_FILE.exists():
        return []
    with TRACES_FILE.open("r", encoding="utf-8") as f:
        lines = f.readlines()
    return [json.loads(line) for line in lines[-limit:]]
