import io
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Literal, Protocol

import httpx
from opentelemetry import trace
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError

from backend.observability import MODEL_CALLS_TOTAL, MODEL_TOKENS_TOTAL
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

        image_bytes = _to_jpeg(photo)
        uploaded_file_id = None
        try:
            with GigaChat(
                credentials=self.auth_key,
                model=self.model,
                verify_ssl_certs=True,
                ca_bundle_file=os.getenv("GIGACHAT_CA_BUNDLE_FILE") or None,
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
                    response = client.chat(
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
                        )
                    )
                finally:
                    _delete_uploaded_file(client, uploaded_file_id, GigaChatException)
        except (GigaChatException, httpx.HTTPError) as error:
            raise ProviderUnavailable("GigaChat request failed") from error

        try:
            if not response.choices:
                raise ValueError("GigaChat returned no completion choices")
            raw_text = response.choices[0].message.content
            result = GigaChatAssessmentSchema.model_validate_json(
                _strip_json_fence(raw_text)
            )
        except (AttributeError, TypeError, ValueError, ValidationError) as error:
            raise ProviderUnavailable(
                "GigaChat returned an invalid assessment"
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
    except ProviderUnavailable:
        if isinstance(provider, BaselineProvider):
            raise
        fallback = BaselineProvider()
        assessment, _ = _call_provider(fallback, photo, degraded=True)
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
        except ProviderUnavailable:
            latency = time.perf_counter() - started
            span.set_attribute("latency", latency)
            span.set_attribute("tokens", 0)
            span.set_attribute("degraded", True)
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
                },
            )
            raise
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


def _to_jpeg(photo: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(photo)) as image:
            converted = image.convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise ProviderUnavailable("Uploaded image could not be decoded") from error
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
