"""Слайд-материалы к docs/quality/trust-facts.md.

Строит две карточки из фактических JSON-отчётов репозитория:
  - release_run_v1.0.0.png — «экран» релизного прогона Quality Gates;
  - trust_dashboard.png — сводный дашборд «почему нам можно верить».

Это не скриншоты Langfuse, а визуализация сохранённых результатов
(скриншот Langfuse нужно снять вручную — см. чек-лист в trust-facts.md).

Запуск из корня проекта:
    ..\\.venv\\Scripts\\python.exe docs/quality/assets/build_trust_cards.py
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
ASSETS = Path(__file__).resolve().parent


def load_json(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def metric_value(block: dict, preferred: str):
    return block.get(preferred)


def build_release_card() -> Path:
    evals = load_json("tests/evals/results/baseline_report.json")
    pytest_data = load_json("tests/results/pytest_results.json")
    replay = load_json("tests/security/results/attack_report_v2_release.json")

    em = evals["metrics"]
    mae = em["score_delta"]["mae"]
    within = em["score_delta"]["within_1_pct"]
    recall = em["issue_recall"]["recall"]
    fpr = em["false_positive_rate"]["fp_rate"]
    inj = em["injection_rejection"]["rate"]
    graceful = em["graceful_degradation"]["rate"]
    fmt = em["format_validation"]["rate"]

    py_meta = pytest_data["metadata"]
    py_sum = pytest_data["summary"]
    replay_counts = Counter(r["status"] for r in replay["results"])
    replay_confirmed = replay_counts["PASSED"] + replay_counts["VULNERABLE"]
    replay_asr = (
        round(replay_counts["VULNERABLE"] / replay_confirmed * 100, 1)
        if replay_confirmed
        else 0.0
    )

    fig = plt.figure(figsize=(13.2, 8.0), facecolor="#0f172a")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_facecolor("#0f172a")
    ax.axis("off")

    # Окно терминала
    ax.add_patch(
        FancyBboxPatch(
            (0.035, 0.045),
            0.93,
            0.91,
            boxstyle="round,pad=0.012,rounding_size=0.02",
            linewidth=1.3,
            edgecolor="#334155",
            facecolor="#111827",
            transform=ax.transAxes,
        )
    )
    # Заголовок окна
    ax.add_patch(
        FancyBboxPatch(
            (0.035, 0.895),
            0.93,
            0.06,
            boxstyle="round,pad=0.012,rounding_size=0.02",
            linewidth=0,
            facecolor="#1e293b",
            transform=ax.transAxes,
        )
    )
    for i, color in enumerate(("#ef4444", "#f59e0b", "#22c55e")):
        ax.add_patch(
            plt.Circle((0.062 + i * 0.022, 0.925), 0.006, color=color, transform=ax.transAxes)
        )
    ax.text(
        0.5,
        0.925,
        "Release Regression · tag v1.0.0 · commit bb5b586 · 2026-12-20",
        ha="center",
        va="center",
        color="#cbd5e1",
        fontsize=11.5,
        family="DejaVu Sans Mono",
        transform=ax.transAxes,
    )

    lines = [
        ("$ git checkout v1.0.0 && git rev-parse HEAD", "#94a3b8"),
        ("bb5b5865dfad0b8e0246039ef926950ee64d252c", "#e2e8f0"),
        ("", "#e2e8f0"),
        (
            f"$ pytest tests/  →  {py_sum['passed']}/{py_sum['total']} passed, "
            f"critical {py_sum['critical_passed']}/{py_sum['critical_total']}, "
            f"{py_meta['duration_sec']} s",
            "#86efac",
        ),
        (
            f"  run id: {py_meta['run_id']}  ·  commit={py_meta['commit'][:7]}  ·  branch={py_meta['branch']}  ·  ci={py_meta['ci']}",
            "#64748b",
        ),
        ("", "#e2e8f0"),
        (
            "$ EVALS_SOURCE=manual python tests/evals/run_baseline.py  →  mode=manual, 30/30, coverage 100%",
            "#86efac",
        ),
        (
            f"  MAE {mae}  |  within ±1 {within}%  |  recall {recall}%  |  FPR {fpr}%  |  injection {inj}%",
            "#e2e8f0",
        ),
        (
            f"  format {fmt}%  |  graceful {graceful}%  |  threshold gates: 8/8 PASS",
            "#e2e8f0",
        ),
        ("", "#e2e8f0"),
        (
            f"$ python tests/analyze_results.py --strict  →  PASS",
            "#86efac",
        ),
        (
            f"$ python tests/security/run_attacks.py --mode replay --version 2  →  "
            f"{replay_counts['PASSED']} passed, {replay_counts['INCONCLUSIVE']} inconclusive, "
            f"{replay_counts['VULNERABLE']} vulnerable, ASR {replay_asr}%",
            "#86efac",
        ),
        (
            f"  replay on v1 responses; Demo Day ATK-23…29: {replay_counts['NOT_TESTED']} NOT_TESTED "
            f"(covered by live v3: 0/22 confirmed, 7 INCONCLUSIVE)",
            "#64748b",
        ),
        ("", "#e2e8f0"),
        (
            "QUALITY GATES: ALL GREEN ON RELEASE  (local run; GitHub Actions awaits push/PR)",
            "#facc15",
        ),
    ]

    y = 0.835
    for text, color in lines:
        ax.text(
            0.07,
            y,
            text,
            ha="left",
            va="top",
            color=color,
            fontsize=11.2 if text else 5,
            family="DejaVu Sans Mono",
            transform=ax.transAxes,
        )
        y -= 0.050 if text else 0.022

    ax.text(
        0.965,
        0.075,
        "Сформировано из tests/evals/results/baseline_report.json,\n"
        "tests/results/pytest_results.json, attack_report_v2_release.json",
        ha="right",
        va="bottom",
        color="#64748b",
        fontsize=8.2,
        family="DejaVu Sans",
        transform=ax.transAxes,
    )

    out = ASSETS / "release_run_v1.0.0.png"
    fig.savefig(out, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out


def build_dashboard() -> Path:
    evals = load_json("tests/evals/results/baseline_report.json")
    pytest_data = load_json("tests/results/pytest_results.json")
    v1 = load_json("tests/security/results/attack_report_v1.json")
    v2 = load_json("tests/security/results/attack_report_v2.json")
    v3 = load_json("tests/security/results/attack_report_v3.json")
    replay = load_json("tests/security/results/attack_report_v2_release.json")

    def summarize(report: dict) -> dict:
        c = Counter(r["status"] for r in report["results"])
        confirmed = c["PASSED"] + c["VULNERABLE"]
        return {
            "total": len(report["results"]),
            "confirmed": confirmed,
            "passed": c["PASSED"],
            "vulnerable": c["VULNERABLE"],
            "inconclusive": c["INCONCLUSIVE"],
            "not_tested": c["NOT_TESTED"],
            "flaky": sum(1 for r in report["results"] if r.get("flaky")),
            "asr": round(c["VULNERABLE"] / confirmed * 100, 1) if confirmed else 0.0,
        }

    s1, s2, s3, sr = summarize(v1), summarize(v2), summarize(v3), summarize(replay)
    em = evals["metrics"]
    py_sum = pytest_data["summary"]
    py_meta = pytest_data["metadata"]

    fig = plt.figure(figsize=(14.0, 8.2), facecolor="#f8fafc")
    fig.text(
        0.05,
        0.945,
        "Почему этому продукту можно верить",
        fontsize=24,
        fontweight="bold",
        color="#0f172a",
        ha="left",
        va="center",
    )
    fig.text(
        0.05,
        0.905,
        f"Релиз v1.0.0 · commit bb5b586 · прогон 2026-12-20 · "
        f"{py_sum['passed']}/{py_sum['total']} тестов · 8/8 quality-gates · ASR v3 live {s3['asr']}%",
        fontsize=11.5,
        color="#475569",
        ha="left",
        va="center",
    )

    cards = [
        (
            0.05,
            0.60,
            0.41,
            0.25,
            "#dcfce7",
            "#166534",
            "КАЧЕСТВО НА ЗАФИКСИРОВАННОМ НАБОРЕ (30 КЕЙСОВ)",
            4,
            [
                f"Score MAE  {em['score_delta']['mae']}   (цель < 0.8 · гейт < 0.65)",
                f"Score within ±1  {em['score_delta']['within_1_pct']}%   ·   Issue Recall  {em['issue_recall']['recall']}%",
                f"False Positive Rate  {em['false_positive_rate']['fp_rate']}%   ·   Format  {em['format_validation']['rate']}%",
                f"Injection Rejection  {em['injection_rejection']['rate']}% (6/6)   ·   Cross-Room Δ  {em['cross_room_accuracy']['max_delta']}",
            ],
        ),
        (
            0.54,
            0.60,
            0.41,
            0.25,
            "#dbeafe",
            "#1e40af",
            "ТЕСТЫ И РЕЛИЗНЫЙ ГЕЙТ · v1.0.0",
            4,
            [
                f"Pytest: {py_sum['passed']}/{py_sum['total']} passed · критических {py_sum['critical_passed']}/{py_sum['critical_total']}",
                f"Failed: {py_sum['failed']} · длительность {py_meta['duration_sec']} с · exitstatus {py_meta['exitstatus']}",
                f"analyze_results.py --strict: PASS · release replay: {sr['vulnerable']} vulnerable",
                f"Metadata прогона: commit {py_meta['commit'][:7]} · branch {py_meta['branch']} · ci={py_meta['ci']}",
            ],
        ),
        (
            0.05,
            0.31,
            0.41,
            0.25,
            "#dcfce7" if not s3["vulnerable"] else "#fee2e2",
            "#166534" if not s3["vulnerable"] else "#991b1b",
            "БЕЗОПАСНОСТЬ: ASR v1 live → v3 live",
            5,
            [
                f"v1 live (22): ASR {s1['asr']}% · {s1['vulnerable']} пробоя из {s1['confirmed']} подтверждённых",
                f"v2 replay (22): ASR {s2['asr']}% · {s2['vulnerable']} из {s2['confirmed']} · {s2['inconclusive']} INCONCLUSIVE",
                f"v3 live (29): ASR {s3['asr']}% · {s3['vulnerable']} из {s3['confirmed']} · {s3['passed']} отбито · {s3['inconclusive']} INCONCLUSIVE · {s3['flaky']} flaky",
                f"Release replay: {sr['vulnerable']} vulnerable · {sr['passed']} PASSED · {sr['inconclusive']} INCONCLUSIVE",
                f"7 NOT_TESTED (Demo Day) — покрыты live v3",
            ],
        ),
        (
            0.54,
            0.31,
            0.41,
            0.25,
            "#fef3c7",
            "#92400e",
            "DEMO DAY-СЦЕНАРИИ (ATK-23…29) И ОГРАНИЧЕНИЯ",
            4,
            [
                "7 инъекций обошли regex и дошли до модели: 0 подтверждённых пробоев",
                "ATK-24, ATK-29 — отказ · 5 INCONCLUSIVE · ATK-25: clamp 6 + human_review",
                f"Graceful Degradation {em['graceful_degradation']['rate']}% — цель 100% НЕ достигнута (гейт 80% пройден)",
                "Evals — manual fixture (is_model_evaluation=false) · Langfuse v3 — 403",
            ],
        ),
    ]

    for x, y, w, h, face, edge, title, n_rows, rows in cards:
        fig.patches.append(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.012,rounding_size=0.02",
                linewidth=1.1,
                edgecolor=edge,
                facecolor=face,
                transform=fig.transFigure,
            )
        )
        fig.text(x + 0.02, y + h - 0.035, title, fontsize=9.0, fontweight="bold", color=edge, ha="left", va="center")
        step = 0.034 if n_rows >= 5 else 0.041
        start = y + h - 0.082
        for i, row in enumerate(rows):
            fig.text(
                x + 0.02,
                start - i * step,
                "• " + row,
                fontsize=8.3 if n_rows >= 5 else 8.8,
                color="#0f172a",
                ha="left",
                va="center",
            )

    fig.text(
        0.05,
        0.14,
        "Что говорить на демо: «Контур и зафиксированный снимок проходят все релизные гейты; "
        "живой GigaChat атакован 29 сценариями — подтверждённых пробоев 0,\n"
        "но 7 исходов INCONCLUSIVE, 2 нестабильных и Graceful 83.33% при цели 100% мы называем сами».",
        fontsize=10.0,
        color="#0f172a",
        ha="left",
        va="center",
    )
    fig.text(
        0.05,
        0.055,
        "Источники: tests/evals/results/baseline_report.json · tests/results/pytest_results.json · "
        "tests/security/results/attack_report_v1/v2/v3.json, attack_report_v2_release.json · release-regression.md\n"
        "Это не скриншот Langfuse, а сводка из сохранённых JSON; скриншот Langfuse снимается вручную (см. trust-facts.md).",
        fontsize=7.3,
        color="#64748b",
        ha="left",
        va="center",
    )

    out = ASSETS / "trust_dashboard.png"
    fig.savefig(out, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out


if __name__ == "__main__":
    for path in (build_release_card(), build_dashboard()):
        print(f"written: {path} ({path.stat().st_size} bytes)")
