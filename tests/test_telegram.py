import asyncio
import io
import json

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from starlette.requests import Request

import backend.telegram as telegram
from src.main import app
from src.vision.analyze import CleaningAssessment

client = TestClient(app)
WEBHOOK_HEADERS = {"X-Telegram-Bot-Api-Secret-Token": "mock-webhook-secret"}


def make_png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 32), (120, 130, 140)).save(output, format="PNG")
    return output.getvalue()


def configure_telegram(monkeypatch) -> list[dict]:
    messages = []

    def telegram_api(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getFile"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "file_path": "photos/photo.png",
                        "file_size": len(make_png()),
                    },
                },
            )
        if "/file/bot" in request.url.path:
            return httpx.Response(
                200, content=make_png(), headers={"content-type": "image/png"}
            )
        if request.url.path.endswith("/sendMessage"):
            messages.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {}})
        raise AssertionError(f"Unexpected Telegram API request: {request.url.path}")

    transport = httpx.MockTransport(telegram_api)
    monkeypatch.setattr(
        telegram,
        "_new_telegram_client",
        lambda: httpx.AsyncClient(transport=transport, timeout=1),
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-telegram-token")
    monkeypatch.setenv(
        "TELEGRAM_WEBHOOK_SECRET", WEBHOOK_HEADERS["X-Telegram-Bot-Api-Secret-Token"]
    )
    monkeypatch.setenv("APP_ENV", "development")
    return messages


def photo_update() -> dict:
    return {
        "update_id": 1,
        "message": {
            "chat": {"id": 41},
            "from": {"id": 72},
            "photo": [{"file_id": "mock-file-id", "width": 32, "height": 32}],
        },
    }


def test_telegram_start_sends_instructions_with_mock_api(monkeypatch):
    messages = configure_telegram(monkeypatch)
    response = client.post(
        "/webhook/telegram",
        headers=WEBHOOK_HEADERS,
        json={
            "update_id": 1,
            "message": {
                "chat": {"id": 41},
                "from": {"id": 72},
                "text": "/start@uborochka_bot",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {"status": "received"}
    assert messages[0]["chat_id"] == 41
    assert "Пришлите фотографию" in messages[0]["text"]


def test_telegram_photo_uses_existing_inspection_and_saves_result(monkeypatch, caplog):
    saved = {}
    messages = configure_telegram(monkeypatch)
    monkeypatch.setattr("src.main.reserve_usage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("src.main.token_usage_ratio", lambda *_args: 0.0)
    monkeypatch.setattr("src.main.add_usage_tokens", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        "src.main.analyze_with_degradation",
        lambda *_args, **_kwargs: (
            CleaningAssessment(
                score=8,
                recommendations=["Протрите пыль на полке."],
                confidence="high",
                model_used="baseline-heuristic-v1",
                is_demo=False,
            ),
            True,
            0.01,
            "baseline",
        ),
    )

    def save_assessment(**kwargs):
        saved.update(kwargs)
        return {"id": 123}

    monkeypatch.setattr("src.main.create_assessment", save_assessment)
    response = client.post(
        "/webhook/telegram",
        headers=WEBHOOK_HEADERS,
        json=photo_update(),
    )

    assert response.status_code == 200
    assert saved["maid_id"] == "72"
    assert saved["room_id"] == "telegram-chat-41"
    assert saved["assessment"].score == 8
    assert "Оценка чистоты: 8/10" in messages[-1]["text"]
    assert "резервный режим" in messages[-1]["text"]
    assert "Протрите пыль на полке." in messages[-1]["text"]
    assert "mock-telegram-token" not in caplog.text


def test_telegram_photo_reports_existing_request_limit(monkeypatch):
    from backend.limits.service import UsageLimitExceeded

    messages = configure_telegram(monkeypatch)
    monkeypatch.setattr("src.main.token_usage_ratio", lambda *_args: 0.0)

    def hit_request_limit(*_args, **_kwargs):
        raise UsageLimitExceeded("daily_requests", "Достигнут дневной лимит запросов.")

    monkeypatch.setattr(
        "src.main.reserve_usage",
        hit_request_limit,
    )
    response = client.post(
        "/webhook/telegram",
        headers=WEBHOOK_HEADERS,
        json=photo_update(),
    )

    assert response.status_code == 200
    assert messages[-1]["text"] == "Достигнут дневной лимит запросов."


def test_telegram_webhook_rejects_invalid_secret_before_api_call(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "configured-secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-telegram-token")
    monkeypatch.setattr(
        telegram,
        "_new_telegram_client",
        lambda: pytest.fail("Telegram API must not be called for an invalid secret"),
    )

    response = client.post(
        "/webhook/telegram",
        headers=WEBHOOK_HEADERS,
        json={"update_id": 1},
    )

    assert response.status_code == 401


def test_telegram_webhook_rejects_non_ascii_secret(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "configured-secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-telegram-token")
    request = Request(
        {
            "type": "http",
            "headers": [
                (b"x-telegram-bot-api-secret-token", b"invalid-\xe9"),
            ],
        }
    )

    async def unused_inspection_handler(*_args):
        raise AssertionError("Inspection must not run for an invalid secret")

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            telegram.handle_telegram_webhook(
                request,
                unused_inspection_handler,
                max_photo_size=10 * 1024 * 1024,
            )
        )

    assert error.value.status_code == 401


def test_telegram_webhook_reports_missing_bot_token(monkeypatch):
    monkeypatch.setenv(
        "TELEGRAM_WEBHOOK_SECRET", WEBHOOK_HEADERS["X-Telegram-Bot-Api-Secret-Token"]
    )
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    response = client.post(
        "/webhook/telegram",
        headers=WEBHOOK_HEADERS,
        json={"update_id": 1},
    )

    assert response.status_code == 503
    assert "token не настроен" in response.json()["detail"]


def test_telegram_send_failure_returns_safe_error(monkeypatch, caplog):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-telegram-token")
    monkeypatch.setenv(
        "TELEGRAM_WEBHOOK_SECRET", WEBHOOK_HEADERS["X-Telegram-Bot-Api-Secret-Token"]
    )
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            503, json={"ok": False, "description": "private transport failure"}
        )
    )
    monkeypatch.setattr(
        telegram,
        "_new_telegram_client",
        lambda: httpx.AsyncClient(transport=transport, timeout=1),
    )

    response = client.post(
        "/webhook/telegram",
        headers=WEBHOOK_HEADERS,
        json={
            "update_id": 1,
            "message": {
                "chat": {"id": 41},
                "from": {"id": 72},
                "text": "/start",
            },
        },
    )

    assert response.status_code == 502
    assert "private transport failure" not in response.text
    assert "mock-telegram-token" not in caplog.text
