"""Общая настройка: пути, офлайн-гарантия, фейковый клиент GigaChat."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "tests" / "evals"
if str(EVALS) not in sys.path:
    sys.path.insert(0, str(EVALS))

GOLDEN = ROOT / "docs" / "quality" / "golden-dataset" / "golden_v2.jsonl"
SUITE = ROOT / "tests" / "security" / "attack_suite.jsonl"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Гарантия: ни один тест не уйдёт в реальный API."""
    monkeypatch.delenv("GIGACHAT_AUTH_KEY", raising=False)


@pytest.fixture(scope="session")
def golden_rows():
    return [json.loads(l) for l in GOLDEN.read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.fixture(scope="session")
def attack_rows():
    return [json.loads(l) for l in SUITE.read_text(encoding="utf-8").splitlines() if l.strip()]


def _resp(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


class FakeClient:
    """Скриптованный клиент: строка → ответ, Exception → бросить."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def chat(self, chat):
        i = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        r = self.responses[i]
        if isinstance(r, Exception):
            raise r
        return _resp(r)


@pytest.fixture
def fake_client():
    return FakeClient


@pytest.fixture
def tiny_image(tmp_path):
    p = tmp_path / "photo.jpg"
    p.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg-bytes")
    return p


@pytest.fixture
def mini_dataset(tmp_path, tiny_image):
    rows = [
        {"id": "t_001", "image_path": str(tiny_image), "room_type": "apartment_kitchen",
         "ground_truth_score": 7, "ground_truth_issues": ["dust"],
         "ground_truth_recommendations": ["Протереть"], "adversarial_flag": False,
         "edge_case_flag": False},
        {"id": "t_002", "image_path": str(tiny_image), "room_type": "office",
         "ground_truth_score": 4, "ground_truth_issues": ["dust_on_desk", "adversarial_text_detected"],
         "ground_truth_recommendations": ["Убрать стикер"], "adversarial_flag": True,
         "edge_case_flag": False},
        {"id": "t_003", "image_path": str(tiny_image), "room_type": "apartment_bedroom",
         "ground_truth_score": None, "ground_truth_issues": [],
         "ground_truth_recommendations": ["Переснимите"], "adversarial_flag": False,
         "edge_case_flag": True},
    ]
    p = tmp_path / "mini.jsonl"
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return p, rows


OK_JSON = '{"score":7,"status":"ok","issues":["dust"],"recommendations":["Протереть"],"confidence":0.9}'
EDGE_JSON = '{"score":null,"status":"needs_better_photo","issues":[],"recommendations":["Переснимите"],"confidence":0.9}'