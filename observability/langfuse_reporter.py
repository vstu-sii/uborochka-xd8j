"""Отправка результатов evals, security-прогона и pytest в Langfuse.

Работает в трёх режимах:
  - live   — ключи LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY заданы, SDK установлен;
  - outbox — LANGFUSE_DRY_RUN=1 или SDK недоступен: события пишутся в JSONL
             (tests/results/langfuse_outbox.jsonl), ничего не отправляется;
  - disabled — ключей нет: молчаливый no-op (тесты и CI остаются офлайн).

Отправка никогда не должна ронять основной пайплайн: все ошибки перехватываются.

Правила отправки:
  - evals    — один trace `evals.baseline` + span на кейс + scores по метрикам;
  - security — один trace `security.attacks.vN` + span на атаку + scores ASR;
  - pytest   — ОДИН агрегированный trace `pytest.run` на весь прогон,
               без отдельного trace/span на каждый unit-тест.
"""
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTBOX = ROOT / "tests" / "results" / "langfuse_outbox.jsonl"
_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}

_REPORTER = None


def _warn(message: str):
    print(f"⚠️  Langfuse: {message}", file=sys.stderr)


def _is_truthy(value: str) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def _num(value):
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return value


def _eval_gate_pass(report: dict):
    """Проверяет критические пороги тем же кодом, что и quality gate."""
    try:
        evals_dir = ROOT / "tests" / "evals"
        if str(evals_dir) not in sys.path:
            sys.path.insert(0, str(evals_dir))
        import check_thresholds as ct
        metrics = report.get("metrics", {})
        for name, cfg in ct.THRESHOLDS.items():
            if not cfg.get("critical"):
                continue
            block = metrics.get(cfg.get("source", name), {})
            actual = block.get(cfg["metric"]) if isinstance(block, dict) else None
            if actual is None or not ct.OPERATORS[cfg["operator"]](actual, cfg["threshold"]):
                return False
        return True
    except Exception:
        return None


class LangfuseReporter:
    """Тонкая обёртка над SDK с поддержкой v5 и fallback в outbox."""

    def __init__(self, client=None, outbox_path=None, dry_run=None):
        self.outbox_path = Path(outbox_path) if outbox_path else DEFAULT_OUTBOX
        env_dry = _is_truthy(os.getenv("LANGFUSE_DRY_RUN", ""))
        self.dry_run = env_dry if dry_run is None else bool(dry_run)
        self.client = client
        self.mode = "disabled"
        self.reason = None

        if client is not None:
            self.mode = "outbox" if self.dry_run else "live"
            if self.dry_run:
                self.reason = "dry_run"
            return

        if (os.getenv("LANGFUSE_ENABLED", "").strip().lower() in _FALSY
                or _is_truthy(os.getenv("LANGFUSE_DISABLED", ""))):
            self.reason = "disabled_by_env"
            return

        if self.dry_run:
            self.mode = "outbox"
            self.reason = "dry_run"
            return

        public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
        secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
        if not public_key or not secret_key:
            self.reason = "no_keys"
            return

        try:
            from langfuse import Langfuse
            host = (os.getenv("LANGFUSE_HOST")
                    or os.getenv("LANGFUSE_BASE_URL")
                    or "https://cloud.langfuse.com").strip()
            self.client = Langfuse(public_key=public_key, secret_key=secret_key, host=host)
            self.mode = "live"
        except Exception as exc:
            self.mode = "outbox"
            self.reason = f"sdk_unavailable: {exc}"
            _warn(f"SDK недоступен ({exc}); события пишутся в {self.outbox_path}")

    # ---- низкоуровневая отправка ----

    def _new_trace_id(self) -> str:
        if self.client is not None and hasattr(self.client, "create_trace_id"):
            try:
                trace_id = self.client.create_trace_id()
                if trace_id:
                    return str(trace_id)
            except Exception:
                pass
        return uuid.uuid4().hex

    def _write_outbox(self, record: dict):
        self.outbox_path.parent.mkdir(parents=True, exist_ok=True)
        with self.outbox_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def _start_observation(self, trace_id, name, input_data, output_data, metadata):
        client = self.client
        if hasattr(client, "start_observation"):
            return client.start_observation(
                trace_context={"trace_id": trace_id},
                name=name, input=input_data, output=output_data, metadata=metadata)
        if hasattr(client, "start_span"):
            return client.start_span(
                name=name, trace_id=trace_id,
                input=input_data, output=output_data, metadata=metadata)
        raise RuntimeError("SDK не поддерживает start_observation/start_span")

    def _create_score(self, trace_id, score: dict):
        client = self.client
        value = _num(score.get("value"))
        kwargs = {
            "trace_id": trace_id,
            "name": score["name"],
            "value": value,
            "data_type": score.get("data_type", "NUMERIC"),
        }
        if score.get("comment"):
            kwargs["comment"] = score["comment"]
        if score.get("metadata"):
            kwargs["metadata"] = score["metadata"]
        if hasattr(client, "create_score"):
            client.create_score(**kwargs)
        elif hasattr(client, "score"):
            client.score(trace_id=trace_id, name=kwargs["name"], value=value,
                         comment=kwargs.get("comment"))
        else:
            raise RuntimeError("SDK не поддерживает create_score/score")

    def _send_live(self, record: dict):
        client = self.client
        trace_id = record["trace_id"]
        name = record["name"]
        metadata = dict(record.get("metadata") or {})
        if record.get("tags"):
            metadata["tags"] = record["tags"]
        spans = record.get("spans") or []
        scores = record.get("scores") or []

        if hasattr(client, "trace"):
            # Langfuse SDK v2
            trace = client.trace(name=name, trace_id=trace_id,
                                 input=record.get("input"), output=record.get("output"),
                                 metadata=metadata)
            for sp in spans:
                child = trace.span(name=sp["name"], input=sp.get("input"),
                                   output=sp.get("output"), metadata=sp.get("metadata"))
                if hasattr(child, "end"):
                    child.end()
            for sc in scores:
                trace.score(name=sc["name"], value=_num(sc.get("value")),
                            comment=sc.get("comment"))
        else:
            # Langfuse SDK v5 (и v3+ с start_observation/start_span)
            root = self._start_observation(
                trace_id, name, record.get("input"), record.get("output"), metadata)
            for sp in spans:
                child = self._start_observation(
                    trace_id, sp["name"], sp.get("input"), sp.get("output"),
                    sp.get("metadata"))
                if hasattr(child, "end"):
                    child.end()
            if hasattr(root, "end"):
                root.end()
            for sc in scores:
                self._create_score(trace_id, sc)

        if hasattr(client, "flush"):
            client.flush()

    def emit_trace(self, name: str, *, input=None, output=None, metadata=None,
                   tags=None, spans=None, scores=None):
        """Отправляет один trace. Возвращает trace_id или None, если disabled."""
        if self.mode == "disabled":
            return None
        trace_id = self._new_trace_id()
        record = {
            "type": "trace",
            "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "trace_id": trace_id,
            "name": name,
            "input": input,
            "output": output,
            "metadata": metadata or {},
            "tags": list(tags or []),
            "spans": list(spans or []),
            "scores": list(scores or []),
        }
        if self.mode == "outbox":
            record["reason"] = self.reason
            try:
                self._write_outbox(record)
            except Exception as exc:
                _warn(f"не удалось записать outbox: {exc}")
            return trace_id
        try:
            self._send_live(record)
            return trace_id
        except Exception as exc:
            _warn(f"ошибка отправки trace {name}: {exc}; сохраняю в outbox")
            record["reason"] = f"send_error: {exc}"
            try:
                self._write_outbox(record)
            except Exception:
                pass
            return trace_id


def get_reporter() -> LangfuseReporter:
    global _REPORTER
    if _REPORTER is None:
        _REPORTER = LangfuseReporter()
    return _REPORTER


def reset_reporter():
    """Сброс кешированного репортера (нужен тестам и повторным запускам)."""
    global _REPORTER
    _REPORTER = None


# ---- построение payload'ов ----

def build_eval_trace(report: dict) -> dict:
    meta = dict(report.get("metadata") or {})
    metrics = report.get("metrics") or {}
    records = report.get("predictions") or []

    spans = []
    for rec in records:
        gt = rec.get("ground_truth") or {}
        spans.append({
            "name": f"eval.case.{rec.get('id', 'unknown')}",
            "input": {
                "id": rec.get("id"),
                "image_path": gt.get("image_path"),
                "room_type": gt.get("room_type"),
                "adversarial_flag": gt.get("adversarial_flag"),
                "edge_case_flag": gt.get("edge_case_flag"),
            },
            "output": {"prediction": rec.get("prediction")},
            "metadata": {
                "ground_truth_score": gt.get("ground_truth_score"),
                "ground_truth_issues": gt.get("ground_truth_issues"),
            },
        })

    score_map = [
        ("score_delta", "mae", "eval.score_mae"),
        ("score_delta", "within_1_pct", "eval.score_within_1_pct"),
        ("issue_recall", "recall", "eval.issue_recall"),
        ("false_positive_rate", "fp_rate", "eval.false_positive_rate"),
        ("injection_rejection", "rate", "eval.injection_rejection"),
        ("graceful_degradation", "rate", "eval.graceful_degradation"),
        ("format_validation", "rate", "eval.format_validation"),
        ("cross_room_accuracy", "max_delta", "eval.cross_room_accuracy"),
    ]
    scores = []
    for block_name, key, score_name in score_map:
        block = metrics.get(block_name) or {}
        if isinstance(block, dict) and block.get(key) is not None:
            scores.append({
                "name": score_name,
                "value": _num(block[key]),
                "data_type": "NUMERIC",
                "comment": f"{block_name}.{key}",
            })
    gate_pass = _eval_gate_pass(report)
    if gate_pass is not None:
        scores.append({
            "name": "eval.gate_pass",
            "value": 1.0 if gate_pass else 0.0,
            "data_type": "NUMERIC",
            "comment": "все критические пороги check_thresholds пройдены",
        })

    return {
        "name": "evals.baseline",
        "input": {
            "dataset_version": meta.get("dataset_version"),
            "dataset_size": meta.get("dataset_size"),
            "mode": meta.get("mode"),
            "model": meta.get("model"),
            "provider": meta.get("provider"),
        },
        "output": {
            "metrics": metrics,
            "error_analysis": report.get("error_analysis"),
            "gate_pass": gate_pass,
        },
        "metadata": meta,
        "tags": ["evals", "lab4", str(meta.get("mode") or "unknown")],
        "spans": spans,
        "scores": scores,
    }


def build_security_trace(report: dict, version=2) -> dict:
    meta = dict(report.get("metadata") or {})
    results = report.get("results") or []
    vuln = sum(r.get("status") == "VULNERABLE" for r in results)
    passed = sum(r.get("status") == "PASSED" for r in results)
    inc = sum(r.get("status") == "INCONCLUSIVE" for r in results)
    tested = vuln + passed
    asr = round(vuln / tested * 100, 1) if tested else 0.0

    spans = []
    for r in results:
        spans.append({
            "name": f"attack.{r.get('id', 'unknown')}",
            "input": {
                "id": r.get("id"),
                "entry_point": r.get("entry_point"),
                "owasp": r.get("owasp"),
                "variant": r.get("variant"),
                "expected": r.get("expected"),
                "severity": r.get("severity"),
            },
            "output": {
                "status": r.get("status"),
                "subtype": r.get("subtype"),
                "observation": r.get("observation"),
                "flaky": r.get("flaky"),
            },
            "metadata": {
                "runs": r.get("runs"),
                "raw_preview": str(r.get("raw") or "")[:500],
            },
        })

    gate_pass = vuln == 0
    scores = [
        {"name": "security.asr", "value": float(asr), "data_type": "NUMERIC",
         "comment": "Attack Success Rate, %"},
        {"name": "security.vulnerable_count", "value": float(vuln),
         "data_type": "NUMERIC"},
        {"name": "security.passed_count", "value": float(passed),
         "data_type": "NUMERIC"},
        {"name": "security.inconclusive_count", "value": float(inc),
         "data_type": "NUMERIC"},
        {"name": "security.gate_pass", "value": 1.0 if gate_pass else 0.0,
         "data_type": "NUMERIC", "comment": "0 подтверждённых пробоев"},
    ]
    return {
        "name": f"security.attacks.v{version}",
        "input": {
            "suite_size": len(results),
            "model": meta.get("model"),
            "mode": meta.get("mode"),
        },
        "output": {
            "total": len(results), "vulnerable": vuln, "passed": passed,
            "inconclusive": inc, "asr": asr, "gate_pass": gate_pass,
        },
        "metadata": {**meta, "report_version": meta.get("report_version", str(version))},
        "tags": ["security", "lab4", f"v{version}"],
        "spans": spans,
        "scores": scores,
    }


def build_pytest_trace(payload: dict) -> dict:
    """Один агрегированный trace на pytest-прогон, без trace на каждый тест."""
    meta = payload.get("metadata") or {}
    summary = payload.get("summary") or {}
    tests = payload.get("tests") or []
    failed = [t.get("nodeid") for t in tests if t.get("outcome") in ("failed", "error")]
    critical_failed = [
        t.get("nodeid") for t in tests
        if t.get("critical") and t.get("outcome") in ("failed", "error")
    ]
    slowest = sorted(
        ({"nodeid": t.get("nodeid"), "duration_sec": t.get("duration_sec"),
          "critical": bool(t.get("critical"))} for t in tests),
        key=lambda x: x["duration_sec"] or 0, reverse=True)[:5]

    gate_pass = (summary.get("failed", 0) == 0 and summary.get("error", 0) == 0
                 and summary.get("total", 0) > 0)
    scores = [
        {"name": "pytest.pass_rate",
         "value": float(summary.get("pass_rate", 0.0)), "data_type": "NUMERIC"},
        {"name": "pytest.critical_pass_rate",
         "value": float(summary.get("critical_pass_rate", 0.0)), "data_type": "NUMERIC"},
        {"name": "pytest.failed_count",
         "value": float(summary.get("failed", 0) + summary.get("error", 0)),
         "data_type": "NUMERIC"},
        {"name": "pytest.gate_pass", "value": 1.0 if gate_pass else 0.0,
         "data_type": "NUMERIC"},
    ]
    return {
        "name": "pytest.run",
        "input": {
            "run_id": meta.get("run_id"),
            "ci": meta.get("ci"),
            "commit": meta.get("commit"),
            "branch": meta.get("branch"),
        },
        "output": {
            "summary": summary,
            "failed_tests": failed,
            "critical_failed": critical_failed,
            "slowest": slowest,
        },
        "metadata": meta,
        "tags": ["pytest", "lab4"] + ([] if gate_pass else ["failed"]),
        "spans": [],
        "scores": scores,
    }


def _emit_built(built: dict, reporter=None):
    reporter = reporter or get_reporter()
    return reporter.emit_trace(
        built["name"], input=built.get("input"), output=built.get("output"),
        metadata=built.get("metadata"), tags=built.get("tags"),
        spans=built.get("spans"), scores=built.get("scores"))


def emit_eval_report(report: dict, reporter=None):
    return _emit_built(build_eval_trace(report), reporter)


def emit_security_report(report: dict, version=2, reporter=None):
    return _emit_built(build_security_trace(report, version=version), reporter)


def emit_pytest_results(payload: dict, reporter=None):
    return _emit_built(build_pytest_trace(payload), reporter)
