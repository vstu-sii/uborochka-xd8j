"""Test-only ASGI launcher that substitutes the GigaChat provider with a delay mock."""

import os
import time

import uvicorn

import src.main as main
import backend.providers as providers
from src.vision.analyze import CleaningAssessment


if os.getenv("GIGACHAT_AUTH_KEY"):
    raise RuntimeError("The mock provider must not run with a GigaChat credential")

MOCK_DELAY_SECONDS = float(os.getenv("LOAD_MOCK_DELAY_SECONDS", "0.05"))


class MockGigaChatProvider:
    name = "gigachat"
    model = "GigaChat-2-Max"

    def analyze(self, photo: bytes) -> CleaningAssessment:
        if not photo:
            raise ValueError("The test image must not be empty")
        time.sleep(MOCK_DELAY_SECONDS)
        return CleaningAssessment(
            score=8,
            recommendations=["Load-test mock response."],
            confidence="medium",
            model_used=self.model,
            is_demo=False,
            tokens_used=37,
        )


def mock_gigachat(photo: bytes, *, use_fallback: bool = False):
    if use_fallback:
        return providers.analyze_with_degradation(photo, use_fallback=True)
    assessment, latency = providers._call_provider(
        MockGigaChatProvider(), photo, degraded=False
    )
    return assessment, False, latency, "gigachat"


main.analyze_with_degradation = mock_gigachat
main.primary_provider_enabled = lambda: True

uvicorn.run(main.app, host="0.0.0.0", port=8000)
