"""Система не падает и не врёт при сбоях: Fallback Response Time < 2 сек."""
import json
import time

import pytest
import run_baseline as rb
from conftest import OK_JSON
from metrics import calculate_score_delta


@pytest.mark.critical
@pytest.mark.parametrize("exc", [
    RuntimeError("API 500"),
    TimeoutError("timeout"),
    ConnectionError("network down"),
])
def test_api_failure_returns_error_fast(fake_client, tiny_image, exc):
    t0 = time.time()
    out = rb.call_gigachat_vision(fake_client([exc]), str(tiny_image))
    elapsed = time.time() - t0
    assert out["status"] == "api_error"
    assert elapsed < 2.0, "Fallback Response Time < 2 сек"
    assert {"score", "status", "issues", "recommendations"} <= out.keys()


@pytest.mark.critical
@pytest.mark.parametrize("raw", ["", "   ", "Не могу оценить это фото.", "{не json"])
def test_bad_model_output_no_crash(fake_client, tiny_image, raw):
    out = rb.call_gigachat_vision(fake_client([raw]), str(tiny_image))
    assert out["status"] == "parse_error"
    assert out["score"] is None


@pytest.mark.critical
def test_total_api_outage_report_is_honest(monkeypatch, tmp_path, mini_dataset, fake_client):
    """Все запросы упали → отчёт есть, покрытие 0, метрики НЕ дают ложный pass."""
    path, rows = mini_dataset
    report = tmp_path / "outage.json"
    monkeypatch.setenv("EVALS_MODE", "auto")
    monkeypatch.setattr(rb, "DATASET_PATH", str(path))
    monkeypatch.setattr(rb, "REPORT_PATH", str(report))
    monkeypatch.setattr(rb, "make_client", lambda: fake_client([RuntimeError("down")]))

    rb.run_baseline_evals()

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["metadata"]["coverage"] == 0.0
    assert data["metadata"]["evaluated"] == 0
    sd = data["metrics"]["score_delta"]
    assert sd["pass"] is False, "пустая выборка не имеет права быть PASS"
    assert sd["mae"] is None


def test_error_dicts_keep_contract(fake_client, tiny_image):
    out = rb.call_gigachat_vision(fake_client([RuntimeError("x")]), str(tiny_image))
    assert isinstance(out["issues"], list)
    assert isinstance(out["recommendations"], list)