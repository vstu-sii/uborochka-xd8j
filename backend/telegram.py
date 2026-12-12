"""Telegram webhook transport that reuses the FastAPI inspection handler."""

import hmac
import io
import logging
import mimetypes
import os
from collections.abc import Awaitable, Callable
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request, UploadFile
from starlette.datastructures import Headers

InspectionHandler = Callable[[Request, UploadFile, str, str], Awaitable[dict[str, Any]]]


class _TelegramTokenRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        token = os.getenv("TELEGRAM_BOT_TOKEN")
        if token and token in record.getMessage():
            record.msg = record.getMessage().replace(token, "[redacted]")
            record.args = ()
        return True


logging.getLogger("httpx").addFilter(_TelegramTokenRedactionFilter())


class TelegramApiError(RuntimeError):
    """Raised when Telegram's Bot API cannot complete a safe request."""


class TelegramPhotoError(ValueError):
    """Raised when Telegram returns an unsupported or oversized photo."""


def _new_telegram_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0))


async def handle_telegram_webhook(
    request: Request,
    inspection_handler: InspectionHandler,
    *,
    max_photo_size: int,
) -> dict[str, str]:
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(
            status_code=503, detail="Telegram webhook secret не настроен."
        )
    received_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not received_secret or not hmac.compare_digest(
        received_secret.encode("utf-8"), secret.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Недействительный webhook secret.")

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise HTTPException(status_code=503, detail="Telegram bot token не настроен.")

    try:
        update = await request.json()
    except ValueError as error:
        raise HTTPException(
            status_code=400, detail="Некорректный Telegram update."
        ) from error
    if not isinstance(update, dict):
        raise HTTPException(status_code=400, detail="Некорректный Telegram update.")

    message = update.get("message")
    if not isinstance(message, dict):
        return {"status": "ignored"}

    chat = message.get("chat")
    sender = message.get("from")
    chat_id = chat.get("id") if isinstance(chat, dict) else None
    sender_id = sender.get("id") if isinstance(sender, dict) else None
    if not _is_telegram_id(chat_id) or not _is_telegram_id(sender_id):
        return {"status": "ignored"}

    async with _new_telegram_client() as client:
        text = message.get("text")
        if isinstance(text, str) and _is_start_command(text):
            await _send_message(
                client,
                token,
                chat_id,
                "Здравствуйте! Пришлите фотографию убранного помещения, "
                "и я верну оценку с рекомендациями.",
            )
            return {"status": "received"}

        photos = message.get("photo")
        if not isinstance(photos, list) or not photos:
            await _send_message(
                client,
                token,
                chat_id,
                "Пришлите фотографию помещения. Команда /start показывает инструкцию.",
            )
            return {"status": "received"}

        largest_photo = photos[-1]
        file_id = (
            largest_photo.get("file_id") if isinstance(largest_photo, dict) else None
        )
        if not isinstance(file_id, str) or not file_id:
            await _send_message(
                client,
                token,
                chat_id,
                "Не удалось прочитать фото. Пришлите его ещё раз.",
            )
            return {"status": "received"}

        try:
            photo_bytes, filename, content_type = await _download_photo(
                client, token, file_id, max_photo_size
            )
        except TelegramPhotoError as error:
            await _send_message(client, token, chat_id, str(error))
            return {"status": "received"}
        except TelegramApiError:
            await _send_message(
                client,
                token,
                chat_id,
                "Не удалось получить фото из Telegram. Попробуйте отправить его ещё раз.",
            )
            return {"status": "received"}

        upload = UploadFile(
            file=io.BytesIO(photo_bytes),
            filename=filename,
            size=len(photo_bytes),
            headers=Headers({"content-type": content_type}),
        )
        api_key = os.getenv("INSPECTION_API_KEY", "")
        inspection_request = Request(
            {
                "type": "http",
                "headers": ([(b"x-api-key", api_key.encode())] if api_key else []),
            }
        )
        room_id = f"telegram-chat-{chat_id}"
        try:
            result = await inspection_handler(
                inspection_request, upload, room_id, str(sender_id)
            )
        except HTTPException as error:
            await _send_message(client, token, chat_id, str(error.detail))
            return {"status": "received"}
        finally:
            await upload.close()

        await _send_message(client, token, chat_id, _format_assessment(result))
        return {"status": "received"}


def _is_telegram_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value != 0


def _is_start_command(text: str) -> bool:
    parts = text.split(maxsplit=1)
    if not parts:
        return False
    command = parts[0].split("@", maxsplit=1)[0]
    return command == "/start"


async def _telegram_json(
    client: httpx.AsyncClient,
    token: str,
    method: str,
    *,
    params: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{token}/{method}"
    try:
        if json_body is not None:
            response = await client.post(url, json=json_body)
        else:
            response = await client.get(url, params=params)
    except httpx.HTTPError as error:
        raise TelegramApiError("Telegram API request failed") from error
    try:
        payload = response.json()
    except ValueError as error:
        raise TelegramApiError("Telegram API returned invalid JSON") from error
    if (
        not response.is_success
        or not isinstance(payload, dict)
        or payload.get("ok") is not True
    ):
        raise TelegramApiError("Telegram API rejected the request")
    return payload


async def _download_photo(
    client: httpx.AsyncClient, token: str, file_id: str, max_photo_size: int
) -> tuple[bytes, str, str]:
    metadata = await _telegram_json(
        client, token, "getFile", params={"file_id": file_id}
    )
    file_info = metadata.get("result")
    if not isinstance(file_info, dict):
        raise TelegramApiError("Telegram API omitted photo metadata")
    file_path = file_info.get("file_path")
    if not isinstance(file_path, str) or not file_path:
        raise TelegramApiError("Telegram API omitted photo path")
    pure_path = PurePosixPath(file_path)
    if pure_path.is_absolute() or ".." in pure_path.parts:
        raise TelegramApiError("Telegram API returned an invalid photo path")
    file_size = file_info.get("file_size")
    if isinstance(file_size, int) and file_size > max_photo_size:
        raise TelegramPhotoError("Размер фото превышает допустимые 10 МБ.")

    file_url = f"https://api.telegram.org/file/bot{token}/{quote(file_path, safe='/')}"
    try:
        response = await client.get(file_url)
    except httpx.HTTPError as error:
        raise TelegramApiError("Telegram photo download failed") from error
    if not response.is_success:
        raise TelegramApiError("Telegram photo download failed")
    photo_bytes = response.content
    if len(photo_bytes) > max_photo_size:
        raise TelegramPhotoError("Размер фото превышает допустимые 10 МБ.")

    content_type = (
        response.headers.get("content-type", "").split(";", maxsplit=1)[0].lower()
    )
    if content_type not in {"image/jpeg", "image/png", "image/webp"}:
        guessed_type, _ = mimetypes.guess_type(file_path)
        content_type = guessed_type or ""
    if content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise TelegramPhotoError("Поддерживаются только фото JPEG, PNG или WebP.")
    return photo_bytes, pure_path.name or "telegram-photo", content_type


async def _send_message(
    client: httpx.AsyncClient, token: str, chat_id: int, text: str
) -> None:
    try:
        await _telegram_json(
            client,
            token,
            "sendMessage",
            json_body={"chat_id": chat_id, "text": text[:4000]},
        )
    except TelegramApiError:
        raise HTTPException(
            status_code=502, detail="Не удалось отправить ответ через Telegram."
        ) from None


def _format_assessment(response: dict[str, Any]) -> str:
    result = response.get("result")
    if not isinstance(result, dict):
        raise HTTPException(
            status_code=502, detail="Не удалось сформировать ответ оценки."
        )
    score = result.get("score")
    recommendations = result.get("recommendations")
    if not isinstance(score, int) or not isinstance(recommendations, list):
        raise HTTPException(status_code=502, detail="Модель вернула неполную оценку.")

    lines = [f"Оценка чистоты: {score}/10"]
    model = result.get("model_used")
    if isinstance(model, str) and model:
        lines.append(f"Модель: {model}")
    if result.get("degraded") is True:
        lines.append("Использован резервный режим оценки.")
    lines.append("Рекомендации:")
    lines.extend(
        f"• {recommendation}"
        for recommendation in recommendations
        if isinstance(recommendation, str)
    )
    return "\n".join(lines)
