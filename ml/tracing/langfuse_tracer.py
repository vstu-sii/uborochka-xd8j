"""
Langfuse-трассировка LLM-вызовов (SDK Langfuse v5, OpenTelemetry).

Что трассируется:
  trace "inspection"
    └── generation "gigachat.chat"  — один вызов модели (включая retry/fallback)

Если переменные окружения LANGFUSE_PUBLIC_KEY и LANGFUSE_SECRET_KEY не заданы,
трассировка Langfuse отключается (no-op), а приложение продолжает работать
как раньше: локальный JSONL-трейсер (ml/tracing/traces.jsonl) не затрагивается.

Переменные окружения:
  LANGFUSE_PUBLIC_KEY   — публичный ключ проекта Langfuse (pk-lf-...)
  LANGFUSE_SECRET_KEY   — секретный ключ проекта Langfuse (sk-lf-...)
  LANGFUSE_HOST         — адрес Langfuse, по умолчанию https://cloud.langfuse.com
  LANGFUSE_ENVIRONMENT  — окружение (development / staging / production)
  LANGFUSE_RELEASE      — версия релиза (необязательно)
"""

from __future__ import annotations

import atexit
import hashlib
import logging
import os
import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_LANGFUSE_HOST = "https://cloud.langfuse.com"


class _NoopObservation:
    """Заглушка наблюдения, когда Langfuse выключен."""

    trace_id: Optional[str] = None
    id: Optional[str] = None

    def update(self, **kwargs: Any) -> "_NoopObservation":
        return self

    def score(self, **kwargs: Any) -> None:
        return None

    def score_trace(self, **kwargs: Any) -> None:
        return None

    def end(self, **kwargs: Any) -> "_NoopObservation":
        return self


class _NoopTracer:
    """Заглушка трассировщика: ничего не отправляет, ничего не ломает."""

    enabled = False

    @contextmanager
    def request_trace(
        self,
        *,
        name: str,
        input: Optional[Any] = None,
        metadata: Optional[Any] = None,
        tags: Optional[List[str]] = None,
    ) -> Iterator[_NoopObservation]:
        yield _NoopObservation()

    @contextmanager
    def generation(
        self,
        *,
        name: str,
        model: str,
        input: Optional[Any] = None,
        metadata: Optional[Any] = None,
        model_parameters: Optional[Dict[str, Any]] = None,
    ) -> Iterator[_NoopObservation]:
        yield _NoopObservation()

    def flush(self) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def get_trace_url(self, trace_id: Optional[str]) -> Optional[str]:
        return None


class LangfuseTracer:
    """Обёртка над клиентом Langfuse v5."""

    enabled = True

    def __init__(self, client: Any):
        self._client = client

    @contextmanager
    def request_trace(
        self,
        *,
        name: str,
        input: Optional[Any] = None,
        metadata: Optional[Any] = None,
        tags: Optional[List[str]] = None,
    ) -> Iterator[Any]:
        """Корневой span запроса. Внутри него создаются generation-спаны."""
        from langfuse import propagate_attributes

        with propagate_attributes(trace_name=name, tags=tags or []):
            with self._client.start_as_current_observation(
                name=name,
                as_type="span",
                input=input,
                metadata=metadata,
            ) as span:
                yield span

    @contextmanager
    def generation(
        self,
        *,
        name: str,
        model: str,
        input: Optional[Any] = None,
        metadata: Optional[Any] = None,
        model_parameters: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Any]:
        """Generation-наблюдение для одного вызова LLM."""
        with self._client.start_as_current_observation(
            name=name,
            as_type="generation",
            model=model,
            input=input,
            metadata=metadata,
            model_parameters=model_parameters,
        ) as generation:
            yield generation

    def get_trace_url(self, trace_id: Optional[str]) -> Optional[str]:
        if not trace_id:
            return None
        try:
            return self._client.get_trace_url(trace_id=trace_id)
        except Exception:
            return None

    def flush(self) -> None:
        try:
            self._client.flush()
        except Exception:
            logger.warning("Langfuse: не удалось выполнить flush", exc_info=True)

    def shutdown(self) -> None:
        try:
            self._client.shutdown()
        except Exception:
            logger.warning("Langfuse: не удалось выполнить shutdown", exc_info=True)


_tracer: Optional[Any] = None
_lock = threading.Lock()


def _build_tracer() -> Any:
    public_key = (os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip()
    secret_key = (os.getenv("LANGFUSE_SECRET_KEY") or "").strip()

    if not public_key or not secret_key:
        logger.info(
            "Langfuse отключён: не заданы LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY. "
            "Локальный JSONL-трейсер продолжает работать."
        )
        return _NoopTracer()

    try:
        from langfuse import Langfuse
    except ImportError:
        logger.warning("Langfuse отключён: пакет langfuse не установлен (pip install langfuse)")
        return _NoopTracer()

    host = (os.getenv("LANGFUSE_HOST") or os.getenv("LANGFUSE_BASE_URL") or DEFAULT_LANGFUSE_HOST).strip()
    environment = (os.getenv("LANGFUSE_ENVIRONMENT") or "development").strip()
    release = (os.getenv("LANGFUSE_RELEASE") or "").strip() or None

    try:
        client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
            environment=environment,
            release=release,
        )
    except Exception:
        logger.warning("Langfuse отключён: не удалось инициализировать клиент", exc_info=True)
        return _NoopTracer()

    tracer = LangfuseTracer(client)
    atexit.register(tracer.flush)
    logger.info("Langfuse-трассировка включена: host=%s, environment=%s", host, environment)
    return tracer


def get_tracer() -> Any:
    """Возвращает singleton трассировщика (Langfuse или no-op)."""
    global _tracer
    if _tracer is None:
        with _lock:
            if _tracer is None:
                _tracer = _build_tracer()
    return _tracer


def reset_tracer() -> None:
    """Сбрасывает singleton (используется в проверках/тестах)."""
    global _tracer
    with _lock:
        if _tracer is not None and getattr(_tracer, "enabled", False):
            _tracer.flush()
        _tracer = None


def prompt_fingerprint(prompt: str) -> str:
    """Короткий хэш промпта для сопоставления версий в трейсах."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


def finish_inspection_trace(trace: Any, result: Dict[str, Any]) -> None:
    """Обновляет корневой span проверки output'ом и выставляет scores."""
    r = result.get("result", {}) if isinstance(result, dict) else {}
    violations = r.get("violations") or []

    payload = {
        "score": r.get("score"),
        "confidence": r.get("confidence"),
        "violations": violations,
        "checklist": r.get("checklist"),
        "model_used": r.get("model_used"),
        "cache_hit": r.get("cache_hit"),
        "tokens_in": r.get("tokens_in"),
        "tokens_out": r.get("tokens_out"),
        "processing_time_ms": r.get("processing_time_ms"),
    }
    try:
        trace.update(output=payload)
    except Exception:
        logger.warning("Langfuse: не удалось обновить output трейса", exc_info=True)

    is_error = any(str(v).startswith("Ошибка AI") for v in violations)
    if is_error:
        return

    try:
        image_received = 0.0 if "IMAGE_NOT_RECEIVED" in [str(v) for v in violations] else 1.0
        trace.score_trace(name="image_received", value=image_received)
        score = r.get("score")
        if image_received == 1.0 and isinstance(score, (int, float)) and not isinstance(score, bool):
            trace.score_trace(
                name="inspection_score",
                value=float(score),
                comment=f"confidence={r.get('confidence')}, model={r.get('model_used')}",
            )
    except Exception:
        logger.warning("Langfuse: не удалось выставить scores", exc_info=True)
