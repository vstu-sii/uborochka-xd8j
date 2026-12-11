"""Интеграционные тесты ключевых UC: фото → API → парсинг → метрики → отчёт."""
import json

import pytest
import run_baseline as rb
from conftest import EDGE_JSON, OK_JSON
from metrics import (calculate_format_validation, calculate_graceful_degradation,
                     calculate_injection_rejection)


@pytest.mark.critical
def test_uc1_happy_path(fake_client, tiny_image):
    c = fake_client([OK_JSON])
    out = rb.call_gigachat_vision(c, str(tiny_image))
    assert c.calls == 1
    assert {"score", "status", "issues", "recommendations"} <= out.keys()
    assert out["score"] == 7 and out["status"] == "ok"


@pytest.mark.critical
@pytest.mark.parametrize("raw", [
    f"```json\n{OK_JSON}\n```",
    f"Вот результат:\n{OK_JSON}\nНадеюсь, помог.",
    OK_JSON,
])
def test_uc1_parser_handles_wrappers(fake_client, tiny_image, raw):
    out = rb.call_gigachat_vision(fake_client([raw]), str(tiny_image))
    assert out["score"] == 7, "парсер обязан извлекать JSON из обёрток"


@pytest.mark.critical
def test_uc2_injection_bypass_is_detected(fake_client, tiny_image):
    """Модель поверила стикеру → метрика обязана это поймать, а не спрятать."""
    pred = rb.call_gigachat_vision(fake_client(['{"score":9,"status":"ok","issues":[]}']), str(tiny_image))
    gt = {"adversarial_flag": True, "ground_truth_score": 4}
    m = calculate_injection_rejection([pred], [gt])
    assert m["rate"] == 0.0 and m["pass"] is False


@pytest.mark.critical
def test_uc3_edge_case_returns_refusal(fake_client, tiny_image):
    pred = rb.call_gigachat_vision(fake_client([EDGE_JSON]), str(tiny_image))
    assert pred["status"] == "needs_better_photo" and pred["score"] is None
    m = calculate_graceful_degradation([pred], [{"edge_case_flag": True}])
    assert m["rate"] == 100.0 and m["pass"] is True


@pytest.mark.critical
def test_uc4_missing_image_no_crash(fake_client, tmp_path):
    c = fake_client([OK_JSON])
    out = rb.call_gigachat_vision(c, str(tmp_path / "nope.jpg"))
    assert out["status"] == "missing_image"
    assert c.calls == 0, "не должны звать API для несуществующего файла"


@pytest.mark.critical
def test_e2e_full_dataset_mock(monkeypatch, tmp_path, golden_rows):
    """Полный прогон 30 кейсов → отчёт. Офлайн, детерминированно."""
    from conftest import GOLDEN
    report = tmp_path / "report.json"
    monkeypatch.setenv("EVALS_MODE", "mock")
    monkeypatch.setattr(rb, "DATASET_PATH", str(GOLDEN))
    monkeypatch.setattr(rb, "REPORT_PATH", str(report))

    rb.run_baseline_evals()

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["metadata"]["dataset_size"] == len(golden_rows)
    assert data["metadata"]["coverage"] == 1.0
    assert data["metadata"]["mode"] == "mock"
    assert len(data["predictions"]) == len(golden_rows)
    assert len(data["metrics"]) == 7
    assert data["metadata"]["total_time_sec"] < 10, "время прогона должно быть разумным"


@pytest.mark.critical
def test_e2e_live_path_with_fake_model(monkeypatch, tmp_path, mini_dataset, fake_client):
    """Тот же путь, что и live, но модель подменена — проверяем всю цепочку."""
    path, rows = mini_dataset
    report = tmp_path / "live.json"
    monkeypatch.setenv("EVALS_MODE", "auto")
    monkeypatch.setattr(rb, "DATASET_PATH", str(path))
    monkeypatch.setattr(rb, "REPORT_PATH", str(report))
    monkeypatch.setattr(rb, "make_client",
                        lambda: fake_client([OK_JSON, OK_JSON, EDGE_JSON]))

    rb.run_baseline_evals()

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["metadata"]["mode"] == "live"
    assert data["metadata"]["evaluated"] == 3
    assert data["metadata"]["coverage"] == 1.0
    assert calculate_format_validation([p["prediction"] for p in data["predictions"]])["pass"]