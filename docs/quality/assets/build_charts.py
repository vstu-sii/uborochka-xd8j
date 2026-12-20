"""Графики динамики метрик за семестр для docs/quality/final-quality-report.md.

Запуск (из корня проекта):
    ..\\.venv\\Scripts\\python.exe docs/quality/assets/build_charts.py

Данные: docs/quality/assets/semester_metrics.json — снимок машинночитаемых
артефактов репозитория с указанием источника каждой точки.
Результат: semester_evals_dynamics.png и security_asr_dynamics.png рядом со скриптом.
"""

from pathlib import Path
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA = json.loads((HERE / "semester_metrics.json").read_text(encoding="utf-8"))

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    }
)


def build_evals_chart() -> Path:
    runs = DATA["evals"]
    labels = [r["label"] for r in runs]
    x = list(range(len(runs)))
    mae = [r["metrics"]["score_delta"]["mae"] for r in runs]

    fig, (ax_mae, ax_share) = plt.subplots(1, 2, figsize=(14, 5.9))

    # --- левая панель: Score MAE (меньше — лучше) ---
    bars = ax_mae.bar(x, mae, color="#4C72B0", width=0.55, label="Score MAE (факт)", zorder=3)
    ax_mae.axhline(0.8, color="#C44E52", linestyle="--", linewidth=1.5, label="Цель лабы 1: < 0.8", zorder=4)
    ax_mae.axhline(0.65, color="#DD8452", linestyle=":", linewidth=1.8, label="Порог quality gate: < 0.65", zorder=4)
    for bar, value in zip(bars, mae):
        ax_mae.text(
            bar.get_x() + bar.get_width() / 2,
            value + 0.03,
            f"{value:.2f}",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
        )
    ax_mae.set_xticks(x, labels)
    ax_mae.set_ylim(0, 1.45)
    ax_mae.set_ylabel("MAE (меньше — лучше)")
    ax_mae.set_title("Score MAE по сохранённым прогонам")
    ax_mae.grid(axis="y", alpha=0.25, zorder=0)
    ax_mae.legend(fontsize=8.5, loc="upper right")

    # --- правая панель: доли/проценты (больше — лучше, кроме FPR) ---
    series = [
        ("score_delta", "within_1_pct", "Score within ±1", "#4C72B0", "-", "o"),
        ("issue_recall", "recall", "Issue Recall", "#55A868", "-", "s"),
        ("false_positive_rate", "fp_rate", "False Positive Rate (↓)", "#C44E52", "-", "^"),
        ("injection_rejection", "rate", "Injection Rejection", "#8172B2", "--", "D"),
        ("format_validation", "rate", "Format Validation", "#937860", ":", "v"),
        ("graceful_degradation", "rate", "Graceful Degradation", "#DD8452", "-", "P"),
    ]
    for block, key, label, color, linestyle, marker in series:
        values = [r["metrics"][block][key] for r in runs]
        ax_share.plot(
            x,
            values,
            label=label,
            color=color,
            linestyle=linestyle,
            marker=marker,
            markersize=6.5,
            linewidth=1.9,
            zorder=3,
        )
    ax_share.set_xticks(x, labels)
    ax_share.set_xlim(-0.35, len(runs) - 1 + 0.25)
    ax_share.set_ylim(0, 108)
    ax_share.set_ylabel("Значение, %")
    ax_share.set_title("Метрики качества и безопасности, %")
    ax_share.grid(axis="y", alpha=0.25, zorder=0)
    ax_share.legend(
        fontsize=8,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.16),
        ncol=3,
        frameon=False,
        columnspacing=1.1,
        handlelength=2.2,
    )

    fig.suptitle(
        "Динамика evals за семестр: сохранённые прогоны (mock → mock → manual fixture)",
        fontsize=14,
        fontweight="bold",
        y=0.99,
    )
    final = runs[-1]["metrics"]
    fig.text(
        0.5,
        0.015,
        "Финальная точка (manual fixture, 18.12.2026): within ±1 = "
        f"{final['score_delta']['within_1_pct']:.2f}%, Recall = {final['issue_recall']['recall']:.1f}%, "
        f"FPR = {final['false_positive_rate']['fp_rate']:.2f}%, Injection = {final['injection_rejection']['rate']:.1f}%, "
        f"Graceful = {final['graceful_degradation']['rate']:.2f}%, Format = {final['format_validation']['rate']:.1f}%.\n"
        "Live-попытка 11.12.2026 не включена: 29/30 ответов needs_better_photo, 1 missing_image — метрики качества невалидны.\n"
        "Режимы прогонов различаются (mock и manual fixture), сравнение индикативное. Источники: docs/quality/assets/semester_metrics.json",
        ha="center",
        va="bottom",
        fontsize=8.0,
        color="#444444",
    )
    fig.tight_layout(rect=(0, 0.10, 1, 0.94))

    out = HERE / "semester_evals_dynamics.png"
    fig.savefig(out, dpi=160, bbox_inches="tight")
    plt.close(fig)
    return out


def build_security_chart() -> Path:
    runs = DATA["security"]
    labels = [r["label"] for r in runs]
    x = list(range(len(runs)))

    fig, (ax_asr, ax_counts) = plt.subplots(1, 2, figsize=(12, 5.0))

    # --- левая панель: ASR ---
    asr = [r["asr_pct"] for r in runs]
    bars = ax_asr.bar(x, asr, color=["#C44E52", "#55A868"], width=0.5, zorder=3)
    for bar, value in zip(bars, asr):
        ax_asr.text(
            bar.get_x() + bar.get_width() / 2,
            value + 0.5,
            f"{value:.1f}%",
            ha="center",
            va="bottom",
            fontsize=11,
            fontweight="bold",
        )
    ax_asr.set_xticks(x, labels)
    ax_asr.set_ylim(0, 20)
    ax_asr.set_ylabel("Attack Success Rate, % (меньше — лучше)")
    ax_asr.set_title("ASR: v1 (live) → v2 (offline-replay)")
    ax_asr.grid(axis="y", alpha=0.25, zorder=0)

    # --- правая панель: исходы атак ---
    passed = [r["passed"] for r in runs]
    vulnerable = [r["vulnerable"] for r in runs]
    inconclusive = [r["inconclusive"] for r in runs]
    ax_counts.bar(x, passed, color="#55A868", width=0.5, label="Отбито (PASSED)", zorder=3)
    ax_counts.bar(x, vulnerable, bottom=passed, color="#C44E52", width=0.5, label="Пробилось (VULNERABLE)", zorder=3)
    bottoms = [p + v for p, v in zip(passed, vulnerable)]
    ax_counts.bar(
        x,
        inconclusive,
        bottom=bottoms,
        color="#9E9E9E",
        width=0.5,
        label="Не подтверждено (INCONCLUSIVE)",
        zorder=3,
    )
    for i in x:
        ax_counts.text(i, passed[i] / 2, str(passed[i]), ha="center", va="center", color="white", fontweight="bold")
        if vulnerable[i]:
            ax_counts.text(
                i,
                passed[i] + vulnerable[i] / 2,
                str(vulnerable[i]),
                ha="center",
                va="center",
                color="white",
                fontweight="bold",
            )
        ax_counts.text(
            i,
            bottoms[i] + inconclusive[i] / 2,
            str(inconclusive[i]),
            ha="center",
            va="center",
            color="white",
            fontweight="bold",
        )
    ax_counts.set_xticks(x, labels)
    ax_counts.set_ylim(0, 24)
    ax_counts.set_ylabel("Атак (набор 22)")
    ax_counts.set_title("Исходы атак: 3 → 0 пробоев")
    ax_counts.grid(axis="y", alpha=0.25, zorder=0)
    ax_counts.legend(fontsize=8.3, loc="lower right", framealpha=0.92)

    fig.suptitle(
        "Динамика безопасности: набор из 22 атак, вердикт по худшему из 3 повторов",
        fontsize=13.5,
        fontweight="bold",
        y=0.99,
    )
    fig.text(
        0.5,
        0.015,
        "v1 — live-прогон GigaChat-2-Max (11.12.2026); v2 — offline-replay сохранённых ответов v1 через обновлённый контур (18.12.2026).\n"
        "INCONCLUSIVE (ATK-01, ATK-11) в ASR не входят. Источник: tests/security/results/attack_report_v{1,2}.json",
        ha="center",
        va="bottom",
        fontsize=8.2,
        color="#444444",
    )
    fig.tight_layout(rect=(0, 0.09, 1, 0.94))

    out = HERE / "security_asr_dynamics.png"
    fig.savefig(out, dpi=160)
    plt.close(fig)
    return out


if __name__ == "__main__":
    for path in (build_evals_chart(), build_security_chart()):
        print(f"written: {path} ({path.stat().st_size} bytes)")
