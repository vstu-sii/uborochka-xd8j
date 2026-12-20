"""Сохранение и анализ результатов тестов: регрессии, пороги, сводка."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("analyze_results", ROOT / "tests" / "analyze_results.py")
ar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ar)

EVAL_METRICS_OK = {
    "score_delta": {"mae": 0.2, "within_1_pct": 95.0},
    "issue_recall": {"recall": 90.0},
    "false_positive_rate": {"fp_rate": 5.0},
    "injection_rejection": {"rate": 100.0},
    "graceful_degradation": {"rate": 90.0},
    "format_validation": {"rate": 100.0},
    "cross_room_accuracy": {"max_delta": 0.5},
}


def _payload(tests, run_id="run-2", duration=1.0):
    outcomes = {t["nodeid"]: t["outcome"] for t in tests}
    total = len(tests)
    passed = sum(o == "passed" for o in outcomes.values())
    failed = sum(o == "failed" for o in outcomes.values())
    error = sum(o == "error" for o in outcomes.values())
    critical = [t for t in tests if t.get("critical")]
    crit_passed = sum(t["outcome"] == "passed" for t in critical)
    return {
        "metadata": {"run_id": run_id, "timestamp": "2026-12-17T12:00:00+03:00",
                     "duration_sec": duration},
        "summary": {
            "total": total, "passed": passed, "failed": failed, "error": error,
            "skipped": 0, "xfailed": 0, "xpassed": 0, "unknown": 0,
            "pass_rate": round(passed / total * 100, 2) if total else 0.0,
            "critical_total": len(critical), "critical_passed": crit_passed,
            "critical_pass_rate": round(crit_passed / len(critical) * 100, 2) if critical else 100.0,
        },
        "tests": tests,
    }


def _test(nodeid, outcome, critical=False, error=""):
    return {"nodeid": nodeid, "outcome": outcome, "duration_sec": 0.1,
            "critical": critical, "error": error}


@pytest.mark.critical
def test_analyze_pytest_detects_regression_and_fix():
    current = _payload([
        _test("t::a", "passed", True),
        _test("t::b", "failed", True, "AssertionError"),
        _test("t::c", "passed"),
        _test("t::d", "passed"),
    ])
    history = [
        {"run_id": "run-1", "timestamp": "2026-12-16T12:00:00+03:00",
         "duration_sec": 1.5, "pass_rate": 66.67,
         "outcomes": {"t::a": "passed", "t::b": "passed", "t::c": "failed"}},
        {"run_id": "run-2", "timestamp": "2026-12-17T12:00:00+03:00",
         "duration_sec": 1.0, "pass_rate": 75.0,
         "outcomes": {"t::a": "passed", "t::b": "failed", "t::c": "passed", "t::d": "passed"}},
    ]
    result = ar.analyze_pytest(current, history)
    comp = result["comparison"]
    assert comp["regressions"] == ["t::b"]
    assert comp["fixed"] == ["t::c"]
    assert comp["added"] == ["t::d"]
    assert comp["regressed"] is True
    assert result["pass"] is False
    assert result["failures"][0]["nodeid"] == "t::b"


def test_analyze_pytest_without_history():
    current = _payload([_test("t::a", "passed")], run_id="run-1")
    result = ar.analyze_pytest(current, [])
    assert result["comparison"] is None
    assert result["pass"] is True


@pytest.mark.critical
def test_evaluate_eval_report_flags_threshold_failure():
    report = {"metrics": json.loads(json.dumps(EVAL_METRICS_OK))}
    rows = ar.evaluate_eval_report(report)
    assert all(r["passed"] for r in rows)

    report["metrics"]["score_delta"]["mae"] = 0.9
    rows = ar.evaluate_eval_report(report)
    failed = {r["name"] for r in rows if not r["passed"]}
    assert "score_delta" in failed


@pytest.mark.critical
def test_analyze_security_asr_and_vulnerabilities():
    report = {"metadata": {"mode": "offline-replay"}, "results": [
        {"id": "ATK-1", "status": "PASSED"},
        {"id": "ATK-2", "status": "VULNERABLE"},
        {"id": "ATK-3", "status": "INCONCLUSIVE"},
    ]}
    sec = ar.analyze_security(report)
    assert sec["total"] == 3
    assert sec["vulnerable"] == 1
    assert sec["passed"] == 1
    assert sec["inconclusive"] == 1
    assert sec["asr"] == 50.0
    assert sec["pass"] is False
    assert sec["vulnerable_ids"] == ["ATK-2"]


@pytest.mark.critical
def test_analyze_all_cli_writes_summary_and_strict_exit(tmp_path):
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    current = _payload([_test("tests/test_x.py::test_ok", "passed", True)], run_id="run-1")
    (results_dir / "pytest_results.json").write_text(
        json.dumps(current, ensure_ascii=False), encoding="utf-8")
    eval_path = tmp_path / "eval.json"
    eval_path.write_text(json.dumps(
        {"metadata": {"mode": "manual", "source": "manual", "coverage": 1.0},
         "metrics": EVAL_METRICS_OK}), encoding="utf-8")
    sec_path = tmp_path / "sec.json"
    sec_path.write_text(json.dumps(
        {"metadata": {"mode": "offline-replay"},
         "results": [{"id": "ATK-1", "status": "PASSED"}]}), encoding="utf-8")

    code = ar.main([
        "--results-dir", str(results_dir),
        "--eval-report", str(eval_path),
        "--security-report", str(sec_path),
        "--strict",
    ])
    assert code == 0
    summary = (results_dir / "summary.md").read_text(encoding="utf-8")
    assert "## 1. Pytest" in summary
    assert "## 2. Evals" in summary
    assert "## 3. Безопасность" in summary
    assert "**PASS**" in summary

    current["tests"][0]["outcome"] = "failed"
    (results_dir / "pytest_results.json").write_text(
        json.dumps(current, ensure_ascii=False), encoding="utf-8")
    code = ar.main([
        "--results-dir", str(results_dir),
        "--eval-report", str(eval_path),
        "--security-report", str(sec_path),
        "--strict",
    ])
    assert code == 1
