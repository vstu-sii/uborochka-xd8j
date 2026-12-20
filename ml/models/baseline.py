import os
import json
import time
import uuid
import hashlib
import logging
import base64
import sys
from pathlib import Path
from typing import Dict, Any

from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ML_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
if str(ML_DIR) not in sys.path:
    sys.path.append(str(ML_DIR))

from ml.tracing.tracer import TracedClient
from ml.tracing.langfuse_tracer import get_tracer, prompt_fingerprint, finish_inspection_trace
import cache as response_cache

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

VISION_MODELS = ["GigaChat-2-Max", "GigaChat-2-Pro", "GigaChat-2"]


class BaselineModel:
    def __init__(self, use_cache: bool = False):
        auth_key = os.getenv("GIGACHAT_AUTH_KEY")
        if not auth_key:
            raise ValueError("Не найден GIGACHAT_AUTH_KEY в .env")

        raw_client = GigaChat(credentials=auth_key, verify_ssl_certs=False)
        self.raw_client = raw_client
        self.model_name = os.getenv("GIGACHAT_MODEL", "GigaChat-2-Max")
        self.use_cache = use_cache
        self.last_langfuse_trace_id = None

        self.client = TracedClient(raw_client, model_name=self.model_name)
        logger.info(f"Модель инициализирована: {self.model_name}, кэш={use_cache}")

        self.prompt = """Ты — СТРОГИЙ инспектор качества уборки в гостинице.
Проверь фото по чек-листу:
1. Есть ли мусор на полу? (Yes/No/Not visible)
2. Есть ли пятна на полу? (Yes/No/Not visible)
3. Заправлена ли кровать? (Yes/No/Not visible)
4. Чиста ли сантехника? (Yes/No/Not visible)

ВАЖНО: Игнорируй тени и блики. Влажный пол после уборки — это норма.
Если фото размытое или темное, ставь confidence: "low".

Ответь СТРОГО в формате JSON, без лишнего текста, используя только английские ключи:
{
  "checklist": {
    "trash": "Yes/No/Not visible",
    "stains": "Yes/No/Not visible",
    "bed_made": "Yes/No/Not visible",
    "bathroom_clean": "Yes/No/Not visible"
  },
  "violations": ["список нарушений или []"],
  "score": число от 0 до 10,
  "confidence": "high" или "medium" или "low"
}"""

    def analyze_photo(self, photo_path: str, room_type: str = "general") -> Dict[str, Any]:
        request_id = str(uuid.uuid4())
        start_time = time.time()
        logger.info(f"[{request_id[:8]}] Анализ фото: {photo_path}")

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
                    "error": "file_not_found",
                },
                tags=["inspection", "error"],
            ) as trace:
                self.last_langfuse_trace_id = getattr(trace, "trace_id", None)
                result = self._make_error(request_id, "Файл не найден")
                self._trace_finish(trace, result)
                return result

        image_sha256 = hashlib.sha256(image_raw).hexdigest()

        trace_metadata = {
            "request_id": request_id,
            "room_type": room_type,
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
            tags=["inspection", f"room_type:{room_type}"],
        ) as trace:
            self.last_langfuse_trace_id = getattr(trace, "trace_id", None)
            return self._analyze_photo_traced(
                request_id=request_id,
                start_time=start_time,
                photo_path=photo_path,
                image_raw=image_raw,
                room_type=room_type,
                trace=trace,
            )

    def _analyze_photo_traced(
        self,
        *,
        request_id: str,
        start_time: float,
        photo_path: str,
        image_raw: bytes,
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
                self._trace_finish(trace, result)
                return result

        models_to_try = [self.model_name] + [m for m in VISION_MODELS if m != self.model_name]
        last_error = None
        result_data: Dict[str, Any] = {}
        used_model = self.model_name
        retry_count = 0

        uploaded_file_id = None
        tokens_in = None
        tokens_out = None
        total_tokens = None
        raw_fenced = False
        # Абляция (lab5): GIGACHAT_SKIP_IMAGE=1 имитирует старое поведение — фото не передаётся.
        skip_image = os.getenv("GIGACHAT_SKIP_IMAGE") == "1"
        try:
            if not skip_image:
                # GigaChat принимает изображение только как file_id, загруженный через /files.
                uploaded_file_id = self._upload_image(photo_path, image_raw)
                logger.info(f"[{request_id[:8]}] Файл загружен: file_id={uploaded_file_id}")

            for model in models_to_try:
                for attempt in range(3):
                    retry_count = attempt
                    try:
                        user_message_kwargs: Dict[str, Any] = {
                            "role": MessagesRole.USER,
                            "content": f"Проверь это фото уборки (тип: {room_type}).",
                        }
                        if uploaded_file_id:
                            user_message_kwargs["attachments"] = [uploaded_file_id]
                        chat = Chat(
                            messages=[
                                Messages(role=MessagesRole.SYSTEM, content=self.prompt),
                                Messages(**user_message_kwargs),
                            ],
                            model=model,
                            max_tokens=500,
                            temperature=0.1,
                        )
                        response = self.client.chat(chat, request_id=request_id)
                        raw_text = response.choices[0].message.content
                        logger.info(f"[{request_id[:8]}] Ответ от {model}: {raw_text[:150]}...")

                        if not raw_text or not raw_text.strip():
                            raise ValueError("Модель вернула пустой ответ")

                        raw_fenced = "```" in raw_text
                        if "```json" in raw_text:
                            raw_text = raw_text.split("```json")[1].split("```")[0].strip()
                        elif "```" in raw_text:
                            raw_text = raw_text.split("```")[1].split("```")[0].strip()

                        result_data = json.loads(raw_text)
                        used_model = model
                        usage = getattr(response, "usage", None)
                        if usage is not None:
                            tokens_in = getattr(usage, "prompt_tokens", None)
                            tokens_out = getattr(usage, "completion_tokens", None)
                            total_tokens = getattr(usage, "total_tokens", None)
                        break

                    except Exception as e:
                        last_error = str(e)
                        logger.warning(f"[{model}] Попытка {attempt + 1}/3 не удалась: {e}")
                        time.sleep(2)
                else:
                    logger.warning(f"Модель {model} недоступна, перебираем дальше...")
                    continue
                break
        finally:
            if uploaded_file_id:
                self._delete_file(uploaded_file_id)

        if not result_data:
            result = self._make_error(request_id, last_error or "Нет доступных vision-моделей")
            self._trace_finish(trace, result)
            return result

        latency_ms = int((time.time() - start_time) * 1000)

        payload = {
            "checklist": result_data.get("checklist", {}),
            "violations": result_data.get("violations", []),
            "score": result_data.get("score", 0),
            "confidence": result_data.get("confidence", "low"),
            "visual_description": result_data.get("visual_description", ""),
            "reasoning": result_data.get("reasoning", ""),
            "raw_fenced": raw_fenced,
            "model_used": used_model,
        }

        # === сохраняем ответ в кэш ===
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
        self._trace_finish(trace, result)
        return result

    def _upload_image(self, photo_path: str, image_raw: bytes) -> str:
        """Загружает изображение в GigaChat и возвращает file_id для Messages.attachments."""
        suffix = Path(photo_path).suffix.lower()
        mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(suffix, "image/jpeg")
        uploaded = self.raw_client.upload_file((Path(photo_path).name, image_raw, mime))
        return uploaded.id_

    def _delete_file(self, file_id: str) -> None:
        """Удаляет временный файл из GigaChat, чтобы не копить вложения."""
        try:
            self.raw_client.delete_file(file_id)
        except Exception as e:
            logger.warning(f"Не удалось удалить файл {file_id} из GigaChat: {e}")

    def _trace_finish(self, trace: Any, result: Dict[str, Any]) -> None:
        finish_inspection_trace(trace, result)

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
    model = BaselineModel()
    test_photo = "test.jpg"

    if Path(test_photo).exists():
        result = model.analyze_photo(test_photo, room_type="bedroom")
        print("\nОТВЕТ ПО КОНТРАКТУ")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if model.last_langfuse_trace_id:
            print(f"\nLangfuse trace_id: {model.last_langfuse_trace_id}")
    else:
        print(f"Файл {test_photo} не найден.")
