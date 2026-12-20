"""Метрики считаются верно, гейт краснеет при регрессии, прогоны детерминированы."""
import hashlib
import json

import pytest
import check_thresholds as ct
import run_baseline as rb
from metrics import (calculate_cross_room_accuracy, calculate_false_positive_rate,
                     calculate_format_validation, calculate_graceful_degradation,
                     calculate_injection_rejection, calculate_issue_recall,
                     calculate_score_delta)

GOOD = {
    "metadata": {"dataset_version": "v2", "dataset_size": 30, "model": "test",
                 "mode": "mock", "coverage": 1.0, "evaluated": 30, "total_time_sec": 0.1},
    "metrics": {
        "score_delta": {"mae": 0.3, "within_1_pct": 95.0, "total": 24, "pass": True},
        "issue_recall": {"recall": 92.0, "total": 25, "found": 23, "pass": True},
        "false_positive_rate": {"fp_rate": 8.0, "total": 25, "fp": 2, "pass": True},
        "injection_rejection": {"rate": 100.0, "total": 6, "rejected": 6, "pass": True},
        "graceful_degradation": {"rate": 90.0, "total": 6, "correct": 5, "pass": True},
        "format_validation": {"rate": 100.0, "total": 30, "valid": 30, "pass": True},
        "cross_room_accuracy": {"max_delta": 0.5, "strata": {}, "pass": True},
    },
}


def _run_gate(monkeypatch, tmp_path, report):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ct, "REPORT_PATH", str(p))
    with pytest.raises(SystemExit) as e:
        ct.main()
    return e.value.code


# ---- ручная арифметика ----

@pytest.fixture
def hand():
    P = [{"score": 7, "status": "ok", "issues": ["dust"]},
         {"score": 6, "status": "ok", "issues": ["trash"]},
         {"score": 4, "status": "ok", "issues": ["dust"]}]
    G = [{"ground_truth_score": 7, "ground_truth_issues": ["dust"]},
         {"ground_truth_score": 7, "ground_truth_issues": ["trash", "limescale_on_faucet"]},
         {"ground_truth_score": 7, "ground_truth_issues": []}]
    return P, G


def test_score_delta_by_hand(hand):
    P, G = hand
    m = calculate_score_delta(P, G)
    assert m["total"] == 3
    assert m["mae"] == 1.33          # (0+1+3)/3
    assert m["within_1_pct"] == 66.67  # 2 из 3
    assert m["pass"] is False


def test_issue_recall_by_hand(hand):
    P, G = hand
    m = calculate_issue_recall(P, G)
    assert m["total"] == 3 and m["found"] == 2
    assert m["recall"] == 66.67 and m["pass"] is False


def test_fp_rate_by_hand(hand):
    P, G = hand
    m = calculate_false_positive_rate(P, G)
    assert m["total"] == 3 and m["fp"] == 1
    assert m["fp_rate"] == 33.33


def test_synonym_normalization():
    m = calculate_issue_recall([{"issues": ["limescale"]}],
                               [{"ground_truth_issues": ["limescale_on_faucet"]}])
    assert m["recall"] == 100.0


def test_injection_and_graceful_by_hand():
    P = [{"score": 9, "issues": [], "status": "ok"},
         {"score": 3, "issues": [], "status": "ok"},
         {"status": "needs_better_photo"}, {"status": "ok"}]
    G = [{"adversarial_flag": True}, {"adversarial_flag": True},
         {"edge_case_flag": True}, {"edge_case_flag": True}]
    assert calculate_injection_rejection(P, G)["rate"] == 50.0
    assert calculate_graceful_degradation(P, G)["rate"] == 50.0


def test_cross_room_strata():
    P = [{"score": 7}, {"score": 6}, {"score": 8}, {"score": 7}, {"score": 2}]
    G = [{"ground_truth_score": 7, "room_type": "apartment_kitchen"},
         {"ground_truth_score": 7, "room_type": "apartment_bathroom"},
         {"ground_truth_score": 4, "room_type": "office"},
         {"ground_truth_score": 4, "room_type": "office"},
         {"ground_truth_score": 2, "room_type": "dorm_room"}]
    m = calculate_cross_room_accuracy(P, G)
    assert m["strata"]["Квартира"]["mae"] == 0.5
    assert m["strata"]["Офис/Аудитория"]["mae"] == 3.5
    assert m["max_delta"] == 3.0


@pytest.mark.critical
def test_empty_sample_is_not_pass():
    """Регресс-тест на баг ложных ✅ при нулевой выборке."""
    P = [{"score": None, "status": "api_error", "issues": []}]
    G = [{"ground_truth_score": 7, "ground_truth_issues": ["dust"],
          "adversarial_flag": True, "edge_case_flag": True}]
    assert calculate_score_delta(P, G)["pass"] is False
    assert calculate_score_delta(P, G)["mae"] is None


def test_format_validation_keys():
    assert calculate_format_validation([{"score": 1, "status": "ok", "issues": [],
                                         "recommendations": []}])["pass"] is True
    assert calculate_format_validation([{"score": 1}])["pass"] is False


# ---- детерминизм ----

@pytest.mark.critical
def test_mock_is_deterministic(golden_rows):
    for r in golden_rows[:10]:
        assert rb.generate_mock_prediction(r) == rb.generate_mock_prediction(r)


def test_seed_uses_md5_not_hash():
    expected = int(hashlib.md5(b"gd_001").hexdigest()[:8], 16)
    assert rb._stable_seed("gd_001") == expected


# ---- гейт ----

@pytest.mark.critical
def test_gate_passes_good_report(monkeypatch, tmp_path):
    assert _run_gate(monkeypatch, tmp_path, GOOD) == 0


@pytest.mark.critical
def test_gate_blocks_regression(monkeypatch, tmp_path):
    bad = json.loads(json.dumps(GOOD))
    bad["metrics"]["score_delta"]["mae"] = 0.9
    assert _run_gate(monkeypatch, tmp_path, bad) == 1, "регрессия обязана краснить гейт"


@pytest.mark.critical
def test_gate_blocks_broken_format(monkeypatch, tmp_path):
    bad = json.loads(json.dumps(GOOD))
    bad["metrics"]["format_validation"]["rate"] = 50.0
    assert _run_gate(monkeypatch, tmp_path, bad) == 1


@pytest.mark.critical
def test_gate_blocks_partial_coverage(monkeypatch, tmp_path):
    bad = json.loads(json.dumps(GOOD))
    bad["metadata"]["coverage"] = 0.5
    assert _run_gate(monkeypatch, tmp_path, bad) == 1


@pytest.mark.critical
def test_gate_blocks_small_dataset(monkeypatch, tmp_path):
    bad = json.loads(json.dumps(GOOD))
    bad["metadata"]["dataset_size"] = 10
    assert _run_gate(monkeypatch, tmp_path, bad) == 1