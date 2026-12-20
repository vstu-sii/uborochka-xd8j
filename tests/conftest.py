"""Общая настройка: пути, офлайн-гарантия, фейковый клиент GigaChat.

Также сохраняет результаты pytest-прогона в машинночитаемый JSON и
дописывает краткую сводку в историю (`tests/results/history.jsonl`).
"""
import json
import os
import platform
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "tests" / "evals"
for _path in (ROOT, EVALS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from observability.langfuse_reporter import emit_pytest_results, reset_reporter  # noqa: E402

# ---- Сохранение результатов тестов ----
RESULTS_ENABLED = os.getenv("PYTEST_RESULTS_ENABLED", "1") != "0"
RESULTS_DIR = Path(os.getenv("PYTEST_RESULTS_DIR", str(ROOT / "tests" / "results")))
_RESULTS: dict = {}
_ITEM_META: dict = {}
_SESSION_START = 0.0


def pytest_configure(config):
    global _SESSION_START
    _SESSION_START = time.time()
    if RESULTS_ENABLED:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def pytest_runtest_setup(item):
    if not RESULTS_ENABLED:
        return
    try:
        file_path = str(item.path.relative_to(ROOT))
    except Exception:
        file_path = str(getattr(item, "fspath", ""))
    line = item.location[1] + 1 if item.location and item.location[1] is not None else 0
    _ITEM_META[item.nodeid] = {
        "critical": item.get_closest_marker("critical") is not None,
        "file": file_path,
        "line": line,
    }


def pytest_runtest_logreport(report):
    if not RESULTS_ENABLED:
        return
    rec = _RESULTS.get(report.nodeid)
    if rec is None:
        meta = _ITEM_META.get(report.nodeid, {})
        rec = {
            "nodeid": report.nodeid,
            "outcome": None,
            "duration_sec": 0.0,
            "critical": bool(meta.get("critical", False)),
            "file": meta.get("file", ""),
            "line": meta.get("line", 0),
            "error": "",
        }
        _RESULTS[report.nodeid] = rec

    rec["duration_sec"] += report.duration
    if report.when == "setup":
        if report.skipped:
            rec["outcome"] = "xfailed" if getattr(report, "wasxfail", None) else "skipped"
        elif report.failed:
            rec["outcome"] = "error"
            rec["error"] = str(report.longrepr)[:1000]
    elif report.when == "call":
        if getattr(report, "wasxfail", None):
            rec["outcome"] = "xpassed" if report.passed else "xfailed"
        else:
            rec["outcome"] = report.outcome
        if report.failed:
            rec["error"] = str(report.longrepr)[:1000]
    elif report.when == "teardown" and report.failed:
        rec["outcome"] = "error"
        rec["error"] = str(report.longrepr)[:1000]


def pytest_sessionfinish(session, exitstatus):
    if not RESULTS_ENABLED:
        return
    try:
        tests = []
        for rec in _RESULTS.values():
            if rec["outcome"] is None:
                rec["outcome"] = "unknown"
            rec["duration_sec"] = round(rec["duration_sec"], 4)
            tests.append(rec)
        tests.sort(key=lambda r: r["nodeid"])

        counts = {k: sum(t["outcome"] == k for t in tests)
                  for k in ("passed", "failed", "skipped", "error", "xfailed", "xpassed", "unknown")}
        total = len(tests)
        critical = [t for t in tests if t["critical"]]
        critical_passed = sum(t["outcome"] == "passed" for t in critical)
        passed = counts["passed"]
        summary = {
            "total": total,
            "passed": passed,
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "error": counts["error"],
            "xfailed": counts["xfailed"],
            "xpassed": counts["xpassed"],
            "unknown": counts["unknown"],
            "pass_rate": round(passed / total * 100, 2) if total else 0.0,
            "critical_total": len(critical),
            "critical_passed": critical_passed,
            "critical_pass_rate": round(critical_passed / len(critical) * 100, 2) if critical else 100.0,
        }
        now = datetime.now().astimezone()
        run_id = f"{now.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
        payload = {
            "schema_version": 1,
            "metadata": {
                "run_id": run_id,
                "timestamp": now.isoformat(timespec="seconds"),
                "duration_sec": round(time.time() - _SESSION_START, 2),
                "python": platform.python_version(),
                "platform": platform.platform(),
                "ci": os.getenv("CI", "").lower() in ("1", "true", "yes"),
                "commit": os.getenv("GITHUB_SHA", ""),
                "branch": os.getenv("GITHUB_REF_NAME", ""),
                "exitstatus": int(exitstatus),
            },
            "summary": summary,
            "tests": tests,
        }

        results_file = RESULTS_DIR / "pytest_results.json"
        results_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                encoding="utf-8")

        history_line = {
            "run_id": run_id,
            "timestamp": payload["metadata"]["timestamp"],
            "duration_sec": payload["metadata"]["duration_sec"],
            "ci": payload["metadata"]["ci"],
            "commit": payload["metadata"]["commit"],
            "branch": payload["metadata"]["branch"],
            "exitstatus": int(exitstatus),
            **summary,
            "failed_tests": [t["nodeid"] for t in tests if t["outcome"] in ("failed", "error")],
            "outcomes": {t["nodeid"]: t["outcome"] for t in tests},
        }
        history_file = RESULTS_DIR / "history.jsonl"
        with history_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(history_line, ensure_ascii=False) + "\n")

        # Один агрегированный trace на весь pytest-прогон (или no-op без ключей)
        try:
            reset_reporter()
            emit_pytest_results(payload)
        except Exception as exc:
            print(f"\n⚠️  Langfuse: не удалось отправить trace pytest: {exc}",
                  file=sys.stderr)
    except Exception as exc:  # сохранение результатов не должно ронять тесты
        print(f"\n⚠️  Не удалось сохранить результаты pytest: {exc}", file=sys.stderr)

GOLDEN = ROOT / "docs" / "quality" / "golden-dataset" / "golden_v2.jsonl"
SUITE = ROOT / "tests" / "security" / "attack_suite.jsonl"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Гарантия: ни один тест не уйдёт в реальный API и Langfuse."""
    for key in ("GIGACHAT_AUTH_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
                "LANGFUSE_DRY_RUN", "LANGFUSE_ENABLED", "LANGFUSE_DISABLED"):
        monkeypatch.delenv(key, raising=False)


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