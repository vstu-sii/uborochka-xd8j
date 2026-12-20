"""Анализ сохранённых результатов тестов, evals и security-прогона.

Читает:
  - tests/results/pytest_results.json  (пишется conftest.py после каждого pytest)
  - tests/results/history.jsonl       (история прогонов pytest)
  - tests/evals/results/baseline_report.json (если есть)
  - tests/security/results/attack_report_v2.json (если есть)

Пишет человекочитаемую сводку в tests/results/summary.md и печатает её.
Запуск из корня проекта:
    python tests/analyze_results.py
    python tests/analyze_results.py --strict   # exit 1 при провале любого гейта
"""
import argparse
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parents[1]
EVALS_DIR = ROOT / "tests" / "evals"
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import check_thresholds as ct  # noqa: E402

DEFAULT_RESULTS_DIR = ROOT / "tests" / "results"
DEFAULT_EVAL_REPORT = ROOT / "tests" / "evals" / "results" / "baseline_report.json"
DEFAULT_SECURITY_REPORT = ROOT / "tests" / "security" / "results" / "attack_report_v2.json"
DEFAULT_SECURITY_REPORT_FALLBACK = ROOT / "tests" / "security" / "results" / "attack_report.json"


def _load_json(path: Path):
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _load_history(path: Path):
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def evaluate_eval_report(report: dict) -> list:
    """Проверяет метрики отчёта evals по порогам check_thresholds."""
    rows = []
    metrics = (report or {}).get("metrics", {})
    for name, cfg in ct.THRESHOLDS.items():
        block = metrics.get(cfg.get("source", name), {})
        actual = block.get(cfg["metric"]) if isinstance(block, dict) else None
        threshold = cfg["threshold"]
        if actual is None:
            passed = False
        else:
            passed = bool(ct.OPERATORS[cfg["operator"]](actual, threshold))
        rows.append({
            "name": name,
            "actual": actual,
            "operator": ct.OP_SYMBOLS[cfg["operator"]],
            "threshold": threshold,
            "critical": bool(cfg["critical"]),
            "passed": passed,
            "description": cfg.get("description", ""),
        })
    return rows


def analyze_security(report: dict) -> dict:
    results = (report or {}).get("results", [])
    statuses = {}
    for r in results:
        statuses[r.get("status", "UNKNOWN")] = statuses.get(r.get("status", "UNKNOWN"), 0) + 1
    vuln = statuses.get("VULNERABLE", 0)
    passed = statuses.get("PASSED", 0)
    tested = vuln + passed
    return {
        "total": len(results),
        "vulnerable": vuln,
        "passed": passed,
        "inconclusive": statuses.get("INCONCLUSIVE", 0),
        "other": len(results) - vuln - passed - statuses.get("INCONCLUSIVE", 0),
        "asr": round(vuln / tested * 100, 1) if tested else 0.0,
        "vulnerable_ids": [r.get("id") for r in results if r.get("status") == "VULNERABLE"],
        "mode": (report or {}).get("metadata", {}).get("mode"),
        "pass": vuln == 0,
    }


def analyze_pytest(payload: dict, history: list) -> dict:
    meta = payload.get("metadata", {})
    tests = payload.get("tests", [])
    current_outcomes = {t["nodeid"]: t["outcome"] for t in tests}

    # Сводку считаем по фактическим исходам тестов, чтобы она не могла
    # разойтись с сохранёнными результатами.
    if tests:
        counts = {k: sum(t.get("outcome") == k for t in tests)
                  for k in ("passed", "failed", "skipped", "error", "xfailed", "xpassed", "unknown")}
        total = len(tests)
        critical = [t for t in tests if t.get("critical")]
        crit_passed = sum(t.get("outcome") == "passed" for t in critical)
        summary = {
            "total": total, "passed": counts["passed"], "failed": counts["failed"],
            "skipped": counts["skipped"], "error": counts["error"],
            "xfailed": counts["xfailed"], "xpassed": counts["xpassed"],
            "unknown": counts["unknown"],
            "pass_rate": round(counts["passed"] / total * 100, 2) if total else 0.0,
            "critical_total": len(critical), "critical_passed": crit_passed,
            "critical_pass_rate": round(crit_passed / len(critical) * 100, 2) if critical else 100.0,
        }
    else:
        summary = payload.get("summary", {})

    current_run_id = meta.get("run_id")
    previous = None
    for row in reversed(history):
        if row.get("run_id") != current_run_id:
            previous = row
            break

    comparison = None
    if previous:
        prev_outcomes = previous.get("outcomes", {})
        regressions = sorted(
            n for n, o in current_outcomes.items()
            if o in ("failed", "error") and prev_outcomes.get(n) == "passed")
        fixed = sorted(
            n for n, o in current_outcomes.items()
            if o == "passed" and prev_outcomes.get(n) in ("failed", "error"))
        added = sorted(set(current_outcomes) - set(prev_outcomes))
        removed = sorted(set(prev_outcomes) - set(current_outcomes))
        changed = sorted(
            n for n in set(current_outcomes) & set(prev_outcomes)
            if current_outcomes[n] != prev_outcomes[n]
            and n not in set(regressions) and n not in set(fixed))
        comparison = {
            "previous_run_id": previous.get("run_id"),
            "previous_timestamp": previous.get("timestamp"),
            "pass_rate_delta": round(
                summary.get("pass_rate", 0.0) - previous.get("pass_rate", 0.0), 2),
            "duration_delta_sec": round(
                meta.get("duration_sec", 0.0) - previous.get("duration_sec", 0.0), 2),
            "regressions": regressions,
            "fixed": fixed,
            "added": added,
            "removed": removed,
            "changed": changed,
            "regressed": bool(regressions),
        }

    failures = [
        {"nodeid": t["nodeid"], "outcome": t["outcome"], "error": t.get("error", "")}
        for t in tests if t["outcome"] in ("failed", "error")
    ]
    slowest = sorted(
        ({"nodeid": t["nodeid"], "duration_sec": t["duration_sec"],
          "critical": t.get("critical", False)} for t in tests),
        key=lambda x: x["duration_sec"], reverse=True)[:5]

    return {
        "run_id": current_run_id,
        "timestamp": meta.get("timestamp"),
        "duration_sec": meta.get("duration_sec"),
        "summary": summary,
        "comparison": comparison,
        "failures": failures,
        "slowest": slowest,
        "history_runs": len(history),
        "pass": summary.get("failed", 0) == 0 and summary.get("error", 0) == 0
                and summary.get("total", 0) > 0,
    }


def render_markdown(analysis: dict) -> str:
    py = analysis["pytest"]
    s = py["summary"]
    meta = analysis["metadata"]
    lines = [
        "# Результаты контроля качества — сводка",
        "",
        f"**Прогон:** `{py.get('run_id')}`  ",
        f"**Время:** {py.get('timestamp')}  ",
        f"**Длительность pytest:** {py.get('duration_sec')} сек  ",
        f"**Всего запусков в истории:** {py.get('history_runs')}",
        "",
        "## 1. Pytest",
        "",
        "| Показатель | Значение |",
        "| :--- | ---: |",
        f"| Всего тестов | {s.get('total', 0)} |",
        f"| Прошло | {s.get('passed', 0)} |",
        f"| Упало | {s.get('failed', 0)} |",
        f"| Ошибок setup/teardown | {s.get('error', 0)} |",
        f"| Пропущено | {s.get('skipped', 0)} |",
        f"| XFailed / XPassed | {s.get('xfailed', 0)} / {s.get('xpassed', 0)} |",
        f"| Pass rate | {s.get('pass_rate', 0.0)}% |",
        f"| Критические тесты | {s.get('critical_passed', 0)}/{s.get('critical_total', 0)} "
        f"({s.get('critical_pass_rate', 0.0)}%) |",
        f"| **Вердикт** | **{'PASS' if py.get('pass') else 'FAIL'}** |",
    ]

    comp = py.get("comparison")
    if comp:
        lines += [
            "", "### Сравнение с предыдущим прогоном", "",
            f"Предыдущий прогон: `{comp['previous_run_id']}` ({comp.get('previous_timestamp')})", "",
            "| Показатель | Значение |",
            "| :--- | ---: |",
            f"| Изменение pass rate | {comp['pass_rate_delta']:+.2f} п.п. |",
            f"| Изменение длительности | {comp['duration_delta_sec']:+.2f} сек |",
            f"| Регрессии (было passed → стало fail) | {len(comp['regressions'])} |",
            f"| Исправлено | {len(comp['fixed'])} |",
            f"| Новых / удалённых тестов | {len(comp['added'])} / {len(comp['removed'])} |",
        ]
        if comp["regressions"]:
            lines += ["", "**Регрессии:**", ""]
            lines += [f"- `{n}`" for n in comp["regressions"]]
        if comp["fixed"]:
            lines += ["", "**Исправлено:**", ""]
            lines += [f"- `{n}`" for n in comp["fixed"]]
    else:
        lines += ["", "Предыдущих прогонов в истории нет — сравнение недоступно."]

    lines += ["", "### Самые медленные тесты", "",
              "| Тест | Сек | Крит. |", "| :--- | ---: | :--- |"]
    for t in py.get("slowest", []):
        lines.append(f"| `{t['nodeid']}` | {t['duration_sec']} | "
                     f"{'да' if t['critical'] else 'нет'} |")

    if py.get("failures"):
        lines += ["", "### Провалившиеся тесты", ""]
        for f in py["failures"]:
            err = (f.get("error") or "").replace("\n", " ")[:300]
            lines.append(f"- `{f['nodeid']}` — {f['outcome']}: {err}")
    else:
        lines += ["", "Провалившихся тестов нет."]

    ev = analysis.get("evals")
    if ev:
        lines += ["", "## 2. Evals (пороговые гейты)", ""]
        evmeta = ev.get("metadata", {})
        lines.append(f"Режим: `{evmeta.get('mode')}` | источник: `{evmeta.get('source')}` | "
                     f"покрытие: {evmeta.get('coverage')}")
        lines += ["", "| Метрика | Факт | Порог | Крит. | Статус |",
                  "| :--- | ---: | :--- | :--- | :--- |"]
        for row in ev.get("rows", []):
            actual = "—" if row["actual"] is None else row["actual"]
            lines.append(
                f"| {row['name']} | {actual} | {row['operator']} {row['threshold']} | "
                f"{'да' if row['critical'] else 'нет'} | "
                f"{'PASS' if row['passed'] else 'FAIL'} |")
        lines += ["", f"**Вердикт evals:** **{'PASS' if ev.get('pass') else 'FAIL'}**"]
    else:
        lines += ["", "## 2. Evals", "", "Отчёт baseline_report.json не найден."]

    sec = analysis.get("security")
    if sec:
        lines += ["", "## 3. Безопасность (offline-replay)", "",
                  "| Показатель | Значение |", "| :--- | ---: |",
                  f"| Режим | {sec.get('mode')} |",
                  f"| Атак в наборе | {sec.get('total')} |",
                  f"| Пробилось (VULNERABLE) | {sec.get('vulnerable')} |",
                  f"| Отбито (PASSED) | {sec.get('passed')} |",
                  f"| Не подтверждено | {sec.get('inconclusive')} |",
                  f"| ASR | {sec.get('asr')}% |",
                  f"| **Вердикт** | **{'PASS' if sec.get('pass') else 'FAIL'}** |"]
        if sec.get("vulnerable_ids"):
            lines.append(f"\nПробившиеся атаки: {', '.join(sec['vulnerable_ids'])}")
    else:
        lines += ["", "## 3. Безопасность", "", "Отчёт security не найден."]

    lines += ["", "## 4. Итоговый вердикт", "",
              f"**{'PASS' if analysis.get('pass') else 'FAIL'}**", ""]
    return "\n".join(lines)


def analyze_all(results_dir: Path = DEFAULT_RESULTS_DIR,
                eval_report_path: Path = DEFAULT_EVAL_REPORT,
                security_report_path: Path = DEFAULT_SECURITY_REPORT) -> dict:
    payload = _load_json(results_dir / "pytest_results.json")
    if payload is None:
        raise FileNotFoundError(f"нет {results_dir / 'pytest_results.json'} — сначала запустите pytest")
    history = _load_history(results_dir / "history.jsonl")
    py = analyze_pytest(payload, history)

    eval_report = _load_json(eval_report_path)
    ev = None
    if eval_report:
        rows = evaluate_eval_report(eval_report)
        ev = {
            "metadata": eval_report.get("metadata", {}),
            "rows": rows,
            "failures": [r["name"] for r in rows if not r["passed"] and r["critical"]],
            "pass": all(r["passed"] for r in rows if r["critical"]),
        }

    sec_report = _load_json(security_report_path)
    if sec_report is None:
        sec_report = _load_json(DEFAULT_SECURITY_REPORT_FALLBACK)
    sec = analyze_security(sec_report) if sec_report else None

    overall = py["pass"] and (ev is None or ev["pass"]) and (sec is None or sec["pass"])
    return {
        "metadata": payload.get("metadata", {}),
        "pytest": py,
        "evals": ev,
        "security": sec,
        "pass": overall,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Анализ результатов тестов")
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR))
    parser.add_argument("--eval-report", default=str(DEFAULT_EVAL_REPORT))
    parser.add_argument("--security-report", default=str(DEFAULT_SECURITY_REPORT))
    parser.add_argument("--out", default=None)
    parser.add_argument("--strict", action="store_true",
                        help="exit 1, если pytest/evals/security не PASS")
    args = parser.parse_args(argv)

    results_dir = Path(args.results_dir)
    try:
        analysis = analyze_all(results_dir, Path(args.eval_report), Path(args.security_report))
    except FileNotFoundError as exc:
        print(f"❌ {exc}")
        return 1

    md = render_markdown(analysis)
    out_path = Path(args.out) if args.out else results_dir / "summary.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")

    py = analysis["pytest"]
    s = py["summary"]
    print(f"Pytest: {s.get('passed')}/{s.get('total')} passed, "
          f"failed={s.get('failed')}, critical={s.get('critical_passed')}/{s.get('critical_total')}")
    if analysis.get("evals"):
        failed = analysis["evals"]["failures"]
        print(f"Evals: {'PASS' if analysis['evals']['pass'] else 'FAIL: ' + ', '.join(failed)}")
    if analysis.get("security"):
        sec = analysis["security"]
        print(f"Security: {sec['vulnerable']} vulnerable, ASR={sec['asr']}%")
    print(f"ИТОГО: {'PASS' if analysis['pass'] else 'FAIL'}")
    print(f"✅ Сводка: {out_path}")

    if args.strict and not analysis["pass"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
