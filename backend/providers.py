import io
import logging
import os
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Literal, Protocol

import httpx
from gigachat.exceptions import RateLimitError, ResponseError, ServerError
from opentelemetry import trace
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError

from backend.observability import (
    MODEL_CALLS_TOTAL,
    MODEL_FALLBACK_FAILURES_TOTAL,
    MODEL_PROVIDER_FAILURES_TOTAL,
    MODEL_TOKENS_TOTAL,
)
from src.vision.analyze import CleaningAssessment, analyze_photo

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)
FALLBACK_MODEL = "baseline-heuristic-v1"
DEFAULT_GIGACHAT_MODEL = "GigaChat-2-Max"
GIGACHAT_PROMPT = """Ты — строгий инспектор качества уборки в гостинице.
Проверь фото по чек-листу:
1. Есть ли мусор на полу?
2. Есть ли пятна на полу?
3. Заправлена ли кровать?
4. Чиста ли сантехника?

Игнорируй тени и блики. Влажный пол после уборки — это норма.
Если фото размытое или тёмное, укажи confidence: low.
Верни только JSON с английскими ключами в формате:
{"checklist":{"trash":"Yes/No/Not visible","stains":"Yes/No/Not visible",
"bed_made":"Yes/No/Not visible","bathroom_clean":"Yes/No/Not visible"},
"violations":["описания нарушений"],"score":0,"confidence":"low"}"""


class GigaChatAssessmentSchema(BaseModel):
    checklist: dict[str, str] = Field(default_factory=dict)
    violations: list[str] = Field(default_factory=list)
    score: int = Field(ge=0, le=10)
    confidence: Literal["high", "medium", "low"]


class ProviderUnavailable(RuntimeError):
    """Raised when an external model provider cannot complete a request."""

    def __init__(
        self,
        message: str = "Model provider unavailable",
        *,
        reason: str = "unavailable",
    ) -> None:
        super().__init__(message)
        self.reason = reason


class ModelAnalysisUnavailable(RuntimeError):
    """Raised when neither primary nor fallback can assess a photo."""


class ModelProvider(Protocol):
    name: str
    model: str

    def analyze(self, photo: bytes) -> CleaningAssessment: ...


@dataclass
class BaselineProvider:
    name: str = "baseline"
    model: str = FALLBACK_MODEL

    def analyze(self, photo: bytes) -> CleaningAssessment:
        return analyze_photo(photo)


@dataclass
class GigaChatProvider:
    auth_key: str
    name: str = "gigachat"
    model: str = field(
        default_factory=lambda: os.getenv("GIGACHAT_MODEL") or DEFAULT_GIGACHAT_MODEL
    )

    def analyze(self, photo: bytes) -> CleaningAssessment:
        from gigachat import GigaChat
        from gigachat.exceptions import GigaChatException
        from gigachat.models import Chat, Messages, MessagesRole

        try:
            timeout, max_retries, backoff, max_retry_wait = _gigachat_runtime_settings()
        except ValueError as error:
            raise ProviderUnavailable(
                "GigaChat runtime configuration is invalid",
                reason="invalid_configuration",
            ) from error

        image_bytes = _to_jpeg(photo)
        uploaded_file_id = None
        try:
            with GigaChat(
                credentials=self.auth_key,
                model=self.model,
                verify_ssl_certs=True,
                ca_bundle_file=os.getenv("GIGACHAT_CA_BUNDLE_FILE") or None,
                timeout=timeout,
                max_retries=0,
            ) as client:
                uploaded_file = client.upload_file(
                    file=(
                        "inspection.jpg",
                        io.BytesIO(image_bytes),
                        "image/jpeg",
                    ),
                    purpose="general",
                )
                uploaded_file_id = uploaded_file.id_
                try:
                    response = _chat_with_bounded_retries(
                        client,
                        Chat(
                            model=self.model,
                            messages=[
                                Messages(
                                    role=MessagesRole.SYSTEM,
                                    content=GIGACHAT_PROMPT,
                                ),
                                Messages(
                                    role=MessagesRole.USER,
                                    content="Оцени качество уборки на приложенном фото.",
                                    attachments=[uploaded_file_id],
                                ),
                            ],
                            max_tokens=500,
                            temperature=0.1,
                        ),
                        provider=self,
                        max_retries=max_retries,
                        backoff_seconds=backoff,
                        max_retry_wait_seconds=max_retry_wait,
                    )
                finally:
                    _delete_uploaded_file(client, uploaded_file_id, GigaChatException)
        except (GigaChatException, httpx.HTTPError) as error:
            raise ProviderUnavailable(
                "GigaChat request failed", reason=_failure_reason(error)
            ) from error

        try:
            if not response.choices:
                raise ValueError("GigaChat returned no completion choices")
            raw_text = response.choices[0].message.content
            result = GigaChatAssessmentSchema.model_validate_json(
                _strip_json_fence(raw_text)
            )
        except (AttributeError, TypeError, ValueError, ValidationError) as error:
            raise ProviderUnavailable(
                "GigaChat returned an invalid assessment",
                reason="invalid_response",
            ) from error

        usage = getattr(response, "usage", None)
        recommendations = result.violations or [
            "Явных нарушений по чек-листу не обнаружено."
        ]
        return CleaningAssessment(
            score=max(1, min(10, result.score)),
            recommendations=recommendations,
            confidence=result.confidence,
            model_used=getattr(response, "model", None) or self.model,
            is_demo=False,
            tokens_used=max(0, int(getattr(usage, "total_tokens", 0) or 0)),
        )


def analyze_with_degradation(
    photo: bytes, *, use_fallback: bool = False
) -> tuple[CleaningAssessment, bool, float, str]:
    """Use GigaChat when configured; preserve Pillow as the deterministic fallback."""
    auth_key = os.getenv("GIGACHAT_AUTH_KEY")
    degraded = use_fallback
    if use_fallback or not auth_key:
        provider: ModelProvider = BaselineProvider()
    else:
        provider = GigaChatProvider(auth_key=auth_key)

    request_started = time.perf_counter()
    try:
        assessment, latency = _call_provider(provider, photo, degraded=degraded)
    except ProviderUnavailable as primary_error:
        if isinstance(provider, BaselineProvider):
            MODEL_FALLBACK_FAILURES_TOTAL.inc()
            logger.error(
                "model_fallback_unavailable",
                extra={
                    "event": "model_fallback_unavailable",
                    "provider": provider.name,
                    "model": provider.model,
                    "failure_reason": primary_error.reason,
                },
            )
            raise ModelAnalysisUnavailable(
                "No model provider could assess the photo"
            ) from primary_error
        fallback = BaselineProvider()
        logger.warning(
            "model_degraded_to_fallback",
            extra={
                "event": "model_degraded_to_fallback",
                "provider": provider.name,
                "model": provider.model,
                "degraded": True,
                "failure_reason": primary_error.reason,
            },
        )
        try:
            assessment, _ = _call_provider(fallback, photo, degraded=True)
        except ProviderUnavailable as fallback_error:
            MODEL_FALLBACK_FAILURES_TOTAL.inc()
            logger.error(
                "model_fallback_unavailable",
                extra={
                    "event": "model_fallback_unavailable",
                    "provider": fallback.name,
                    "model": fallback.model,
                    "failure_reason": fallback_error.reason,
                },
            )
            raise ModelAnalysisUnavailable(
                "No model provider could assess the photo"
            ) from fallback_error
        total_latency = time.perf_counter() - request_started
        return assessment, True, total_latency, fallback.name
    return assessment, degraded, latency, provider.name


def primary_provider_enabled() -> bool:
    return bool(os.getenv("GIGACHAT_AUTH_KEY"))


def _call_provider(
    provider: ModelProvider, photo: bytes, *, degraded: bool
) -> tuple[CleaningAssessment, float]:
    started = time.perf_counter()
    with tracer.start_as_current_span("llm.call") as span:
        span.set_attribute("provider", provider.name)
        span.set_attribute("model", provider.model)
        try:
            assessment = provider.analyze(photo)
        except (ProviderUnavailable, ValueError, OSError) as error:
            latency = time.perf_counter() - started
            reason = (
                error.reason
                if isinstance(error, ProviderUnavailable)
                else "invalid_image"
            )
            span.set_attribute("latency", latency)
            span.set_attribute("tokens", 0)
            span.set_attribute("degraded", True)
            span.set_attribute("failure_reason", reason)
            MODEL_PROVIDER_FAILURES_TOTAL.labels(
                provider=provider.name,
                model=provider.model,
                reason=reason,
            ).inc()
            MODEL_CALLS_TOTAL.labels(
                provider=provider.name,
                model=provider.model,
                degraded="true",
            ).inc()
            logger.warning(
                "primary_provider_unavailable",
                extra={
                    "event": "primary_provider_unavailable",
                    "provider": provider.name,
                    "model": provider.model,
                    "degraded": True,
                    "failure_reason": reason,
                },
            )
            if isinstance(error, ProviderUnavailable):
                raise
            raise ProviderUnavailable(
                "Model provider could not process the image", reason=reason
            ) from error
        latency = time.perf_counter() - started
        tokens = max(0, assessment.tokens_used)
        assessment.tokens_used = tokens
        span.set_attribute("latency", latency)
        span.set_attribute("tokens", tokens)
        span.set_attribute("degraded", degraded)
        assessment.degraded = degraded
        MODEL_CALLS_TOTAL.labels(
            provider=provider.name, model=provider.model, degraded=str(degraded).lower()
        ).inc()
        MODEL_TOKENS_TOTAL.labels(provider=provider.name, model=provider.model).inc(
            tokens
        )
    return assessment, latency


def _gigachat_runtime_settings() -> tuple[float, int, float, float]:
    timeout = float(os.getenv("GIGACHAT_TIMEOUT_SECONDS", "2"))
    max_retries = int(os.getenv("GIGACHAT_MAX_RETRIES", "1"))
    backoff = float(os.getenv("GIGACHAT_RETRY_BACKOFF_SECONDS", "0.1"))
    max_retry_wait = float(os.getenv("GIGACHAT_RETRY_MAX_WAIT_SECONDS", "0.5"))
    if not 0.1 <= timeout <= 10:
        raise ValueError("GIGACHAT_TIMEOUT_SECONDS must be between 0.1 and 10")
    if max_retries not in (0, 1, 2):
        raise ValueError("GIGACHAT_MAX_RETRIES must be between 0 and 2")
    if not 0 <= backoff <= 1:
        raise ValueError("GIGACHAT_RETRY_BACKOFF_SECONDS must be between 0 and 1")
    if not 0 <= max_retry_wait <= 2:
        raise ValueError("GIGACHAT_RETRY_MAX_WAIT_SECONDS must be between 0 and 2")
    return timeout, max_retries, backoff, max_retry_wait


def _chat_with_bounded_retries(
    client,
    request,
    *,
    provider: ModelProvider,
    max_retries: int,
    backoff_seconds: float,
    max_retry_wait_seconds: float,
):
    total_retry_wait = 0.0
    for attempt in range(max_retries + 1):
        try:
            return client.chat(request)
        except (
            RateLimitError,
            ServerError,
            httpx.ConnectError,
            httpx.ConnectTimeout,
        ) as error:
            if attempt >= max_retries or not _is_retryable(error):
                raise
            delay = _retry_delay(
                error,
                attempt=attempt,
                backoff_seconds=backoff_seconds,
                max_retry_wait_seconds=max_retry_wait_seconds,
            )
            if delay is None or total_retry_wait + delay > max_retry_wait_seconds:
                raise
            total_retry_wait += delay
            logger.warning(
                "model_provider_retry",
                extra={
                    "event": "model_provider_retry",
                    "provider": provider.name,
                    "model": provider.model,
                    "attempt": attempt + 1,
                    "delay_seconds": delay,
                    "failure_reason": _failure_reason(error),
                },
            )
            time.sleep(delay)
    raise RuntimeError("Unreachable retry state")


def _is_retryable(error: Exception) -> bool:
    if isinstance(error, RateLimitError):
        return True
    if isinstance(error, ServerError):
        return error.status_code == 503
    return isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout))


def _retry_after_seconds(error: ResponseError) -> float | None:
    raw_value = (error.headers or {}).get("retry-after")
    if raw_value is None:
        return None
    try:
        return max(0.0, float(raw_value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(raw_value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


def _retry_delay(
    error: Exception,
    *,
    attempt: int,
    backoff_seconds: float,
    max_retry_wait_seconds: float,
) -> float | None:
    if isinstance(error, RateLimitError):
        retry_after = _retry_after_seconds(error)
        if retry_after is not None:
            return retry_after if retry_after <= max_retry_wait_seconds else None
    base_delay = backoff_seconds * (2**attempt)
    jitter = random.uniform(0.0, min(0.05, base_delay / 2))
    delay = base_delay + jitter
    return delay if delay <= max_retry_wait_seconds else None


def _failure_reason(error: Exception) -> str:
    if isinstance(error, RateLimitError):
        return "http_429"
    if isinstance(error, ServerError):
        return f"http_{error.status_code}"
    if isinstance(error, ResponseError):
        return f"http_{error.status_code}"
    if isinstance(error, httpx.ConnectTimeout):
        return "connect_timeout"
    if isinstance(error, httpx.ConnectError):
        return "connect_error"
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    if isinstance(error, httpx.TransportError):
        return "transport_error"
    return "provider_error"


def _to_jpeg(photo: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(photo)) as image:
            converted = image.convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise ProviderUnavailable(
            "Uploaded image could not be decoded", reason="invalid_image"
        ) from error
    output = io.BytesIO()
    converted.save(output, format="JPEG")
    return output.getvalue()


def _strip_json_fence(content: str) -> str:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("GigaChat returned an empty assessment")
    fenced = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", content, re.DOTALL)
    return (fenced.group(1) if fenced else content).strip()


def _delete_uploaded_file(client, file_id: str, api_error: type[Exception]) -> None:
    try:
        client.delete_file(file_id)
    except (api_error, httpx.HTTPError):
        logger.warning(
            "gigachat_uploaded_file_cleanup_failed",
            extra={"event": "gigachat_uploaded_file_cleanup_failed"},
        )
