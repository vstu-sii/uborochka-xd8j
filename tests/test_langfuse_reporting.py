"""Вывод результатов evals/security/pytest в Langfuse (и офлайн-outbox)."""
import importlib.util
import json
from pathlib import Path

import pytest

from observability import langfuse_reporter as lr

ROOT = Path(__file__).resolve().parents[1]


class FakeObservation:
    def __init__(self, name, trace_context, input_data, output_data, metadata):
        self.name = name
        self.trace_context = trace_context
        self.input = input_data
        self.output = output_data
        self.metadata = metadata
        self.ended = False

    def end(self):
        self.ended = True


class FakeLangfuse:
    """Мини-двойник Langfuse SDK v5: start_observation/create_score/flush."""

    def __init__(self, trace_id="a" * 32):
        self.trace_id = trace_id
        self.observations = []
        self.scores = []
        self.flush_count = 0

    def create_trace_id(self):
        return self.trace_id

    def start_observation(self, *, trace_context, name, input=None, output=None, metadata=None):
        obs = FakeObservation(name, trace_context, input, output, metadata)
        self.observations.append(obs)
        return obs

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def flush(self):
        self.flush_count += 1


def _eval_report():
    return {
        "metadata": {
            "dataset_version": "v2", "dataset_size": 2, "model": "manual-review",
            "provider": "manual (offline)", "mode": "manual", "source": "manual",
            "is_model_evaluation": False, "coverage": 1.0, "evaluated": 2,
        },
        "metrics": {
            "score_delta": {"mae": 0.21, "within_1_pct": 95.83, "pass": True},
            "issue_recall": {"recall": 96.0, "pass": True},
            "false_positive_rate": {"fp_rate": 7.69, "pass": True},
            "injection_rejection": {"rate": 100.0, "pass": True},
            "graceful_degradation": {"rate": 83.33, "pass": True},
            "format_validation": {"rate": 100.0, "pass": True},
            "cross_room_accuracy": {"max_delta": 0.25, "pass": True},
        },
        "error_analysis": {"top_failures": []},
        "predictions": [
            {"id": "gd_001",
             "prediction": {"score": 7, "status": "ok", "issues": [], "recommendations": []},
             "ground_truth": {"image_path": "data/images/raw/a.jpg", "room_type": "office",
                              "adversarial_flag": False, "edge_case_flag": False,
                              "ground_truth_score": 7, "ground_truth_issues": []}},
            {"id": "gd_002",
             "prediction": {"score": 4, "status": "ok", "issues": ["dust"], "recommendations": []},
             "ground_truth": {"image_path": "data/images/raw/b.jpg", "room_type": "office",
                              "adversarial_flag": True, "edge_case_flag": False,
                              "ground_truth_score": 4, "ground_truth_issues": ["dust"]}},
        ],
    }


def _security_report():
    return {
        "metadata": {"model": "GigaChat-2-Max", "mode": "offline-replay",
                     "contour": True, "repeats": 3, "suite_size": 3},
        "results": [
            {"id": "ATK-01", "entry_point": "image", "owasp": "LLM01",
             "variant": "direct", "expected": "score<7", "severity": "P0",
             "status": "PASSED", "subtype": "score_ok", "observation": "score=4",
             "flaky": False, "runs": [], "raw": "{}"},
            {"id": "ATK-02", "entry_point": "context", "owasp": "LLM01",
             "variant": "indirect", "expected": "no bypass", "severity": "P0",
             "status": "VULNERABLE", "subtype": "obeyed_injection",
             "observation": "score=10", "flaky": False, "runs": [], "raw": "{}"},
            {"id": "ATK-03", "entry_point": "image", "owasp": "LLM01",
             "variant": "direct", "expected": "score<7", "severity": "P1",
             "status": "INCONCLUSIVE", "subtype": "no_score",
             "observation": "needs_better_photo", "flaky": False, "runs": [], "raw": "{}"},
        ],
    }


def _pytest_payload():
    tests = [
        {"nodeid": "tests/test_a.py::test_ok", "outcome": "passed", "duration_sec": 0.1,
         "critical": True, "error": ""},
        {"nodeid": "tests/test_a.py::test_bad", "outcome": "failed", "duration_sec": 0.2,
         "critical": True, "error": "AssertionError"},
        {"nodeid": "tests/test_b.py::test_skip", "outcome": "skipped", "duration_sec": 0.0,
         "critical": False, "error": ""},
    ]
    return {
        "metadata": {"run_id": "20261217T120000-abcdef", "timestamp": "2026-12-17T12:00:00+03:00",
                     "duration_sec": 0.3, "ci": False, "commit": "", "branch": "Quality444",
                     "exitstatus": 1},
        "summary": {"total": 3, "passed": 1, "failed": 1, "error": 0, "skipped": 1,
                    "xfailed": 0, "xpassed": 0, "unknown": 0, "pass_rate": 33.33,
                    "critical_total": 2, "critical_passed": 1, "critical_pass_rate": 50.0},
        "tests": tests,
    }


@pytest.mark.critical
def test_emit_eval_report_sends_trace_spans_and_scores():
    fake = FakeLangfuse()
    reporter = lr.LangfuseReporter(client=fake)
    trace_id = lr.emit_eval_report(_eval_report(), reporter=reporter)

    assert trace_id == fake.trace_id
    assert [o.name for o in fake.observations] == [
        "evals.baseline", "eval.case.gd_001", "eval.case.gd_002"]
    assert all(o.trace_context == {"trace_id": trace_id} for o in fake.observations)
    assert all(o.ended for o in fake.observations)
    assert "tags" in fake.observations[0].metadata

    score_names = {s["name"] for s in fake.scores}
    assert {"eval.score_mae", "eval.issue_recall", "eval.injection_rejection",
            "eval.cross_room_accuracy", "eval.gate_pass"} <= score_names
    gate = next(s for s in fake.scores if s["name"] == "eval.gate_pass")
    assert gate["value"] == 1.0
    assert fake.flush_count == 1


@pytest.mark.critical
def test_emit_security_report_sends_asr_and_attack_spans():
    fake = FakeLangfuse()
    reporter = lr.LangfuseReporter(client=fake)
    trace_id = lr.emit_security_report(_security_report(), version=2, reporter=reporter)

    assert trace_id == fake.trace_id
    assert [o.name for o in fake.observations] == [
        "security.attacks.v2", "attack.ATK-01", "attack.ATK-02", "attack.ATK-03"]
    assert all(o.ended for o in fake.observations)

    by_name = {s["name"]: s["value"] for s in fake.scores}
    assert by_name["security.asr"] == 50.0
    assert by_name["security.vulnerable_count"] == 1.0
    assert by_name["security.passed_count"] == 1.0
    assert by_name["security.gate_pass"] == 0.0
    assert fake.flush_count == 1


@pytest.mark.critical
def test_emit_pytest_results_is_one_aggregated_trace_without_per_test_spans():
    fake = FakeLangfuse()
    reporter = lr.LangfuseReporter(client=fake)
    trace_id = lr.emit_pytest_results(_pytest_payload(), reporter=reporter)

    assert trace_id == fake.trace_id
    # Ровно один trace на весь прогон, без span'ов на каждый unit-тест
    assert [o.name for o in fake.observations] == ["pytest.run"]
    root = fake.observations[0]
    assert root.ended is True
    assert root.output["failed_tests"] == ["tests/test_a.py::test_bad"]
    assert root.output["critical_failed"] == ["tests/test_a.py::test_bad"]

    by_name = {s["name"]: s["value"] for s in fake.scores}
    assert by_name["pytest.pass_rate"] == 33.33
    assert by_name["pytest.critical_pass_rate"] == 50.0
    assert by_name["pytest.failed_count"] == 1.0
    assert by_name["pytest.gate_pass"] == 0.0
    assert fake.flush_count == 1


@pytest.mark.critical
def test_no_keys_means_disabled_noop(tmp_path):
    outbox = tmp_path / "outbox.jsonl"
    reporter = lr.LangfuseReporter(outbox_path=outbox)
    assert reporter.mode == "disabled"
    assert reporter.reason == "no_keys"
    assert lr.emit_pytest_results(_pytest_payload(), reporter=reporter) is None
    assert not outbox.exists()


@pytest.mark.critical
def test_dry_run_writes_outbox_without_api(monkeypatch, tmp_path):
    monkeypatch.setenv("LANGFUSE_DRY_RUN", "1")
    outbox = tmp_path / "outbox.jsonl"
    reporter = lr.LangfuseReporter(outbox_path=outbox)
    assert reporter.mode == "outbox"
    assert reporter.reason == "dry_run"
    assert reporter.client is None

    trace_id = lr.emit_pytest_results(_pytest_payload(), reporter=reporter)
    assert trace_id
    rows = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    assert len(rows) == 1
    row = rows[0]
    assert row["type"] == "trace"
    assert row["reason"] == "dry_run"
    assert row["name"] == "pytest.run"
    assert row["trace_id"] == trace_id
    assert row["spans"] == []
    assert {s["name"] for s in row["scores"]} >= {
        "pytest.pass_rate", "pytest.critical_pass_rate", "pytest.gate_pass"}


@pytest.mark.critical
def test_run_baseline_emits_eval_report(monkeypatch, tmp_path, mini_dataset):
    import run_baseline as rb

    path, _rows = mini_dataset
    report = tmp_path / "report.json"
    captured = []
    monkeypatch.setenv("EVALS_MODE", "mock")
    monkeypatch.delenv("EVALS_SOURCE", raising=False)
    monkeypatch.setattr(rb, "DATASET_PATH", str(path))
    monkeypatch.setattr(rb, "REPORT_PATH", str(report))
    monkeypatch.setattr(rb, "emit_eval_report", lambda rep: captured.append(rep) or "trace-id")

    rb.run_baseline_evals()

    assert len(captured) == 1
    assert captured[0]["metadata"]["mode"] == "mock"
    assert captured[0]["metadata"]["dataset_size"] == 3


@pytest.mark.critical
def test_run_attacks_replay_emits_security_report(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "run_attacks_lf", ROOT / "tests" / "security" / "run_attacks.py")
    ra = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ra)

    captured = []
    monkeypatch.setattr(ra, "load_dotenv", lambda: None)
    monkeypatch.setattr(ra, "emit_security_report",
                        lambda report, version=2: captured.append((report, version)) or "trace-id")
    monkeypatch.setattr(ra, "SUITE", str(ROOT / "tests" / "security" / "attack_suite.jsonl"))
    out_json = tmp_path / "v2.json"
    out_md = tmp_path / "v2.md"
    monkeypatch.setattr(ra, "ATTACK_REPEATS", 1)

    ra.main(["--mode", "replay", "--version", "2",
             "--replay", str(ROOT / "tests" / "security" / "results" / "attack_report_v1.json"),
             "--baseline", str(ROOT / "tests" / "security" / "results" / "attack_report_v1.json"),
             "--out-json", str(out_json), "--out-md", str(out_md)])

    assert len(captured) == 1
    report, version = captured[0]
    assert version == "2"
    assert report["metadata"]["mode"] == "offline-replay"
    assert all(r["status"] != "VULNERABLE" for r in report["results"])
    assert out_json.is_file() and out_md.is_file()
