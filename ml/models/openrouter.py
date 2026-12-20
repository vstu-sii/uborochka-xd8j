"""
OpenRouter vision-провайдер (OpenAI-совместимый API).

Контракт analyze_photo совпадает с GigaChat BaselineModel:
  {"request_id": ..., "result": {checklist, violations, score, confidence,
                                 model_used, processing_time_ms, cache_hit,
                                 tokens_in, tokens_out, total_tokens},
   "retry_count": ...}

Переменные окружения:
  OPENROUTER_API_KEY            — ключ OpenRouter (обязателен)
  OPENROUTER_MODEL              — основная модель (например, google/gemini-2.5-flash)
  OPENROUTER_FALLBACK_MODELS    — запасные модели через запятую
  OPENROUTER_BASE_URL           — по умолчанию https://openrouter.ai/api/v1
  OPENROUTER_TIMEOUT_SECONDS    — таймаут HTTP-запроса, по умолчанию 60
  OPENROUTER_MAX_TOKENS         — по умолчанию 500
  OPENROUTER_TEMPERATURE        — по умолчанию 0.1
  OPENROUTER_PROXY              — необязательный HTTP(S)-прокси
  OPENROUTER_SITE_URL           — необязательный HTTP-Referer для OpenRouter
  OPENROUTER_APP_TITLE          — заголовок X-Title для OpenRouter
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ML_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
if str(ML_DIR) not in sys.path:
    sys.path.append(str(ML_DIR))

from ml.prompts_v2.prompts import STRICT_INSPECTOR_V2
from ml.tracing.langfuse_tracer import get_tracer, prompt_fingerprint, finish_inspection_trace
from ml.tracing.tracer import append_local_trace
import cache as response_cache

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MODEL = "google/gemini-2.5-flash"
DEFAULT_MAX_TOKENS = 500
DEFAULT_TEMPERATURE = 0.1
DEFAULT_MAX_ATTEMPTS = 2
RETRY_SLEEP_SECONDS = 2.0
RETRYABLE_HTTP_STATUSES = {408, 409, 429, 500, 502, 503, 504}

_MIME_BY_SUFFIX = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def _guess_mime_type(photo_path: str) -> str:
    return _MIME_BY_SUFFIX.get(Path(photo_path).suffix.lower(), "image/jpeg")


def _extract_text_content(content: Any) -> str:
    """OpenAI-совместимый content: строка или список частей."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") in ("text", "output_text"):
                parts.append(str(part.get("text") or ""))
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return ""


def _strip_code_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if "```json" in text:
        text = text.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in text:
        text = text.split("```", 1)[1].split("```", 1)[0].strip()
    return text


class _OpenRouterHTTPError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


class OpenRouterModel:
    def __init__(
        self,
        use_cache: bool = False,
        models: Optional[List[str]] = None,
        prompt: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_attempts: Optional[int] = None,
    ):
        self.api_key = (api_key or os.getenv("OPENROUTER_API_KEY") or "").strip()
        if not self.api_key:
            raise ValueError("Не найден OPENROUTER_API_KEY в .env (или переменной окружения)")

        env_model = (os.getenv("OPENROUTER_MODEL") or "").strip()
        env_fallbacks = [
            m.strip() for m in (os.getenv("OPENROUTER_FALLBACK_MODELS") or "").split(",") if m.strip()
        ]
        if models:
            model_list = list(models)
        else:
            model_list = ([env_model] if env_model else [DEFAULT_MODEL]) + env_fallbacks
        self.models = list(dict.fromkeys(model_list))
        self.model_name = self.models[0]

        self.base_url = (base_url or os.getenv("OPENROUTER_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        timeout_raw = timeout if timeout is not None else os.getenv("OPENROUTER_TIMEOUT_SECONDS")
        try:
            self.timeout = float(timeout_raw) if timeout_raw else DEFAULT_TIMEOUT_SECONDS
        except ValueError:
            self.timeout = DEFAULT_TIMEOUT_SECONDS

        attempts_raw = max_attempts if max_attempts is not None else os.getenv("OPENROUTER_MAX_ATTEMPTS")
        try:
            self.max_attempts = max(1, int(attempts_raw)) if attempts_raw else DEFAULT_MAX_ATTEMPTS
        except ValueError:
            self.max_attempts = DEFAULT_MAX_ATTEMPTS

        try:
            self.max_tokens = int(os.getenv("OPENROUTER_MAX_TOKENS") or DEFAULT_MAX_TOKENS)
        except ValueError:
            self.max_tokens = DEFAULT_MAX_TOKENS
        try:
            self.temperature = float(os.getenv("OPENROUTER_TEMPERATURE") or DEFAULT_TEMPERATURE)
        except ValueError:
            self.temperature = DEFAULT_TEMPERATURE

        self.use_cache = use_cache
        self.prompt = prompt or STRICT_INSPECTOR_V2
        self.proxy = (os.getenv("OPENROUTER_PROXY") or "").strip() or None

        self.last_langfuse_trace_id: Optional[str] = None
        self.last_raw_result: Optional[Dict[str, Any]] = None
        self.last_usage: Dict[str, Any] = {}

        self._headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": (os.getenv("OPENROUTER_APP_TITLE") or "uborochka-xd8j").strip(),
        }
        site_url = (os.getenv("OPENROUTER_SITE_URL") or "").strip()
        if site_url:
            self._headers["HTTP-Referer"] = site_url

        logger.info(
            "OpenRouter инициализирован: models=%s, base_url=%s, timeout=%ss, cache=%s",
            self.models,
            self.base_url,
            self.timeout,
            use_cache,
        )

    # ------------------------------------------------------------------ public

    def analyze_photo(self, photo_path: str, room_type: str = "general") -> Dict[str, Any]:
        request_id = str(uuid.uuid4())
        start_time = time.time()
        logger.info(f"[{request_id[:8]}] OpenRouter анализ фото: {photo_path}")

        tracer = get_tracer()

        try:
            image_raw = Path(photo_path).read_bytes()
        except FileNotFoundError:
            with tracer.request_trace(
                name="inspection",
                input={"room_type": room_type, "photo_path": str(photo_path)},
                metadata={
                    "request_id": request_id,
                    "room_type": room_type,
                    "provider": "openrouter",
                    "error": "file_not_found",
                },
                tags=["inspection", "openrouter", "error"],
            ) as trace:
                self.last_langfuse_trace_id = getattr(trace, "trace_id", None)
                result = self._make_error(request_id, "Файл не найден")
                finish_inspection_trace(trace, result)
                return result

        image_b64 = base64.b64encode(image_raw).decode("utf-8")
        image_sha256 = hashlib.sha256(image_raw).hexdigest()
        mime_type = _guess_mime_type(photo_path)

        trace_metadata = {
            "request_id": request_id,
            "room_type": room_type,
            "provider": "openrouter",
            "photo_sha256": image_sha256,
            "image_bytes": len(image_raw),
            "prompt_sha256": prompt_fingerprint(self.prompt),
            "prompt_chars": len(self.prompt),
        }

        with tracer.request_trace(
            name="inspection",
            input={
                "room_type": room_type,
                "photo_sha256": image_sha256,
                "image_bytes": len(image_raw),
            },
            metadata=trace_metadata,
            tags=["inspection", "openrouter", f"room_type:{room_type}"],
        ) as trace:
            self.last_langfuse_trace_id = getattr(trace, "trace_id", None)
            return self._analyze_photo_traced(
                request_id=request_id,
                start_time=start_time,
                photo_path=photo_path,
                image_b64=image_b64,
                mime_type=mime_type,
                room_type=room_type,
                trace=trace,
            )

    # ---------------------------------------------------------------- internal

    def _analyze_photo_traced(
        self,
        *,
        request_id: str,
        start_time: float,
        photo_path: str,
        image_b64: str,
        mime_type: str,
        room_type: str,
        trace: Any,
    ) -> Dict[str, Any]:
        # === КЭШ: повторный запрос не тратит токены ===
        cache_key = None
        if self.use_cache:
            cache_key = response_cache.make_key(photo_path, room_type, self.prompt)
            cached = response_cache.get(cache_key)
            if cached is not None:
                latency_ms = int((time.time() - start_time) * 1000)
                logger.info(f"[{request_id[:8]}] CACHE HIT, latency={latency_ms}ms")
                result = {
                    "request_id": request_id,
                    "result": {
                        **cached,
                        "processing_time_ms": latency_ms,
                        "cache_hit": True,
                        "tokens_in": 0,
                        "tokens_out": 0,
                        "total_tokens": 0,
                    },
                    "retry_count": 0,
                }
                finish_inspection_trace(trace, result)
                return result

        user_text = f"Проверь это фото уборки (тип: {room_type})."

        last_error: Optional[str] = None
        result_data: Dict[str, Any] = {}
        used_model = self.models[0]
        usage: Dict[str, Any] = {}
        retry_count = 0

        for model in self.models:
            model_failed = False
            for attempt in range(self.max_attempts):
                retry_count = attempt
                try:
                    raw_text, usage = self._call_model(
                        model=model,
                        user_text=user_text,
                        image_b64=image_b64,
                        mime_type=mime_type,
                        request_id=request_id,
                    )
                    logger.info(f"[{request_id[:8]}] Ответ от {model}: {raw_text[:150]}...")

                    parsed_text = _strip_code_fences(raw_text)
                    parsed = json.loads(parsed_text)
                    if not isinstance(parsed, dict):
                        raise ValueError("Модель вернула JSON не-объект")
                    result_data = parsed
                    used_model = model
                    model_failed = False
                    break
                except Exception as e:
                    last_error = str(e)
                    model_failed = True
                    retryable = getattr(e, "retryable", True)
                    logger.warning(
                        "[openrouter:%s] Попытка %s/%s не удалась: %s",
                        model, attempt + 1, self.max_attempts, e,
                    )
                    if not retryable:
                        break
                    if attempt < self.max_attempts - 1:
                        time.sleep(RETRY_SLEEP_SECONDS)
            if not model_failed:
                break
            logger.warning("Модель %s недоступна, перебираем дальше...", model)

        if not result_data:
            result = self._make_error(request_id, last_error or "Нет доступных моделей OpenRouter")
            finish_inspection_trace(trace, result)
            return result

        self.last_raw_result = result_data
        self.last_usage = usage

        latency_ms = int((time.time() - start_time) * 1000)
        tokens_in = usage.get("prompt_tokens")
        tokens_out = usage.get("completion_tokens")
        total_tokens = usage.get("total_tokens")
        if total_tokens is None and (tokens_in is not None or tokens_out is not None):
            total_tokens = int(tokens_in or 0) + int(tokens_out or 0)

        payload = {
            "checklist": result_data.get("checklist", {}),
            "violations": result_data.get("violations", []),
            "score": result_data.get("score", 0),
            "confidence": result_data.get("confidence", "low"),
            "model_used": used_model,
        }

        if self.use_cache and cache_key:
            response_cache.put(cache_key, payload)

        result = {
            "request_id": request_id,
            "result": {
                **payload,
                "processing_time_ms": latency_ms,
                "cache_hit": False,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "total_tokens": total_tokens,
            },
            "retry_count": retry_count,
        }
        finish_inspection_trace(trace, result)
        return result

    def _call_model(
        self,
        *,
        model: str,
        user_text: str,
        image_b64: str,
        mime_type: str,
        request_id: str,
    ) -> Tuple[str, Dict[str, Any]]:
        """Один HTTP-вызов OpenRouter с generation-спаном Langfuse и локальным трейсом."""
        url = f"{self.base_url}/chat/completions"
        image_data_url = f"data:{mime_type};base64,{image_b64}"

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": self.prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                },
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "usage": {"include": True},
        }

        prompt_snapshot = [
            {"role": "system", "content": self.prompt},
            {"role": "user", "content": user_text},
        ]
        attachments_snapshot = [{
            "type": mime_type,
            "has_data": True,
            "data_chars": len(image_b64),
        }]

        local_trace: Dict[str, Any] = {
            "trace_id": str(uuid.uuid4()),
            "request_id": request_id,
            "timestamp": datetime.now().isoformat(),
            "provider": "openrouter",
            "model": model,
            "prompt": prompt_snapshot,
        }

        langfuse_input = {
            "messages": prompt_snapshot,
            "attachments": attachments_snapshot,
        }
        langfuse_metadata = {
            "request_id": request_id,
            "provider": "openrouter",
            "model": model,
        }
        model_parameters = {
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        proxies = {"http": self.proxy, "https": self.proxy} if self.proxy else None

        tracer = get_tracer()
        start = time.time()
        with tracer.generation(
            name="openrouter.chat",
            model=model,
            input=langfuse_input,
            metadata=langfuse_metadata,
            model_parameters=model_parameters,
        ) as generation:
            try:
                response = requests.post(
                    url,
                    headers=self._headers,
                    json=payload,
                    timeout=self.timeout,
                    proxies=proxies,
                )
                elapsed_ms = int((time.time() - start) * 1000)

                if response.status_code >= 400:
                    detail = (response.text or "")[:500]
                    retryable = (
                        response.status_code in RETRYABLE_HTTP_STATUSES
                        or response.status_code >= 500
                    )
                    raise _OpenRouterHTTPError(
                        f"OpenRouter HTTP {response.status_code}: {detail}",
                        retryable=retryable,
                    )

                try:
                    data = response.json()
                except ValueError as exc:
                    raise _OpenRouterHTTPError(
                        f"OpenRouter вернул не-JSON ответ: {(response.text or '')[:200]}",
                        retryable=True,
                    ) from exc

                if data.get("error"):
                    raise _OpenRouterHTTPError(
                        f"OpenRouter error: {data['error']}",
                        retryable=False,
                    )

                choices = data.get("choices") or []
                message = (choices[0].get("message") if choices else None) or {}
                raw_text = _extract_text_content(message.get("content"))
                if not raw_text.strip():
                    raise _OpenRouterHTTPError("Модель вернула пустой ответ", retryable=True)

                usage = data.get("usage") or {}
                tokens_in = usage.get("prompt_tokens")
                tokens_out = usage.get("completion_tokens")
                total_tokens = usage.get("total_tokens")
                if total_tokens is None and (tokens_in is not None or tokens_out is not None):
                    total_tokens = int(tokens_in or 0) + int(tokens_out or 0)
                cost_usd = usage.get("cost")

                usage_details: Dict[str, int] = {}
                if tokens_in is not None:
                    usage_details["input"] = int(tokens_in)
                if tokens_out is not None:
                    usage_details["output"] = int(tokens_out)
                if total_tokens is not None:
                    usage_details["total"] = int(total_tokens)

                local_trace.update({
                    "status": "success",
                    "latency_ms": elapsed_ms,
                    "answer": raw_text,
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "total_tokens": total_tokens,
                    "cost_usd": cost_usd,
                })
                langfuse_trace_id = getattr(generation, "trace_id", None)
                if langfuse_trace_id:
                    local_trace["langfuse_trace_id"] = langfuse_trace_id

                gen_metadata: Dict[str, Any] = {
                    **langfuse_metadata,
                    "status": "success",
                    "latency_ms": elapsed_ms,
                }
                if cost_usd is not None:
                    gen_metadata["cost_usd"] = cost_usd

                generation.update(
                    output=raw_text,
                    usage_details=usage_details or None,
                    metadata=gen_metadata,
                    level="DEFAULT",
                )

            except Exception as e:
                elapsed_ms = int((time.time() - start) * 1000)
                local_trace.update({
                    "status": "error",
                    "latency_ms": elapsed_ms,
                    "error": str(e),
                })
                langfuse_trace_id = getattr(generation, "trace_id", None)
                if langfuse_trace_id:
                    local_trace["langfuse_trace_id"] = langfuse_trace_id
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
                append_local_trace(local_trace)
                raise

        append_local_trace(local_trace)
        logger.info(
            "[TRACE %s] %s latency=%sms model=%s",
            local_trace["trace_id"][:8], local_trace["status"], local_trace["latency_ms"], model,
        )
        return raw_text, usage

    def _make_error(self, request_id: str, msg: str) -> Dict[str, Any]:
        return {
            "request_id": request_id,
            "result": {
                "checklist": {},
                "violations": [f"Ошибка AI: {msg}"],
                "score": 0,
                "confidence": "low",
                "model_used": self.model_name,
                "processing_time_ms": 0,
                "cache_hit": False,
            },
        }


if __name__ == "__main__":
    model = OpenRouterModel()
    test_photo = "test.jpg"

    if Path(test_photo).exists():
        result = model.analyze_photo(test_photo, room_type="bedroom")
        print("\nОТВЕТ ПО КОНТРАКТУ")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if model.last_langfuse_trace_id:
            print(f"\nLangfuse trace_id: {model.last_langfuse_trace_id}")
    else:
        print(f"Файл {test_photo} не найден.")
