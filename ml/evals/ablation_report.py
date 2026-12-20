"""Замер вклада решений ablation по сохранённым прогонам (лаба 5, шаг 2).

Читает JSON-прогоны `ml/evals/run_eval.py`, считает Exact Match по эталонным
тегам и печатает две вещи:
1. сводную таблицу метрик по всем вариантам;
2. вклад каждого решения (пара «с решением» / «без него»).

Токены GigaChat не тратит. Запуск из корня проекта:
    python ml/evals/ablation_report.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ml.evals.run_eval import load_dataset, norm_set  # noqa: E402

EXP = PROJECT_ROOT / "docs/experiments"
DATASET = PROJECT_ROOT / "data/golden/golden_v2.jsonl"

# (ключ, подпись, файл, как получен вариант)
VARIANTS: List[Tuple[str, str, str, str]] = [
    ("base", "v3 + фото (база)", "lab5_final_v3.json", "финальная конфигурация"),
    ("no_image", "v3 без фото", "lab5_ablation_v3_no_image.json", "GIGACHAT_SKIP_IMAGE=1"),
    ("v2", "v2 + фото", "lab5_final_metrics.json", "промпт v3 выключен: --prompt v2"),
    ("v1", "v1 + фото", "lab5_ablation_prompt_v1.json", "промпты v3 и v2 выключены: --prompt v1"),
    ("no_image_v2", "v2 без фото (справочно)", "lab5_ablation_no_image.json", "GIGACHAT_SKIP_IMAGE=1 + --prompt v2"),
    ("v3_1", "v3.1 + фото (не сработало)", "lab5_final_v3_1.json", "попытка: --prompt v3_1"),
    ("compact", "compact + фото (не сработало)", "lab5_ablation_compact.json", "попытка: --prompt compact"),
]

# Пары «с решением» / «без него» для замера вклада.
# (название, ключ «с», ключ «без», что это за решение)
CONTRIBUTIONS: List[Tuple[str, str, str]] = [
    ("Доставка фото (upload_file + file_id)", "base", "no_image"),
    ("Промпт v3 (канонические теги, шкала, анти-инъекции)", "base", "v2"),
    ("Промпт v2 (IMAGE_NOT_RECEIVED, запрет 10 при нарушениях)", "v2", "v1"),
    ("v3.1 (усиленный отказ на плохих фото)", "v3_1", "base"),
    ("compact (экономный промпт вместо v2)", "compact", "v2"),
]


def compute_em(run: Dict[str, Any], rows: List[Dict[str, Any]]) -> Tuple[int, int]:
    """Exact Match по множеству тегов на non-edge кейсах (как в lab5.md)."""
    by_id = {r["id"]: r for r in rows}
    ok = total = 0
    for item in run["runs"][0]["results"]:
        g = by_id[item["id"]]
        if g.get("edge_case_flag"):
            continue
        total += 1
        if norm_set(g.get("ground_truth_issues")) == norm_set(item["prediction"].get("issues")):
            ok += 1
    return ok, total


def variant_metrics(path: Path, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    d = json.loads(path.read_text(encoding="utf-8"))
    m = d["metrics"]
    e = m["engineering"]
    em_ok, em_total = compute_em(d, rows)
    return {
        "file": path.name,
        "prompt_variant": d.get("prompt_variant"),
        "prompt_chars": d.get("prompt_chars"),
        "mae": m["score_delta"]["mae"],
        "within_1": m["score_delta"]["within_1_pct"],
        "em": round(em_ok / em_total * 100) if em_total else None,
        "em_raw": f"{em_ok}/{em_total}",
        "recall": m["issue_recall"]["recall"],
        "fpr": m["false_positive_rate"]["fp_rate"],
        "injection": m["injection_rejection"]["rate"],
        "graceful": m["graceful_degradation"]["rate"],
        "format": m["format_validation"]["rate"],
        "image_received": m["image_received"]["rate"],
        "lat_avg": e["latency_ms_avg"],
        "lat_p95": e["latency_ms_p95"],
        "tokens_avg": e["tokens_total_avg"],
        "cost_avg": e["cost_rub_avg"],
        "errors": e["errors"],
    }


def fmt(v: Any) -> str:
    return "—" if v is None else str(v)


def main() -> None:
    rows = load_dataset(str(DATASET))
    metrics: Dict[str, Dict[str, Any]] = {}
    print("## Сводная таблица\n")
    header = ("| Вариант | Как получен | MAE | Δ≤1, % | EM, % | Recall, % | FPR, % | Injection, % "
              "| Graceful, % | Format, % | IMG, % | Lat avg / p95, мс | Токены avg | Стоимость avg, ₽ |")
    print(header)
    print("|" + "---|" * 14)
    for key, label, filename, how in VARIANTS:
        path = EXP / filename
        if not path.exists():
            print(f"| {label} | {how} | нет файла {filename} |" + " |" * 11)
            continue
        vm = variant_metrics(path, rows)
        metrics[key] = vm
        print(
            f"| {label} | {how} | {fmt(vm['mae'])} | {fmt(vm['within_1'])} | {fmt(vm['em'])} ({vm['em_raw']}) "
            f"| {fmt(vm['recall'])} | {fmt(vm['fpr'])} | {fmt(vm['injection'])} | {fmt(vm['graceful'])} "
            f"| {fmt(vm['format'])} | {fmt(vm['image_received'])} | {vm['lat_avg']} / {vm['lat_p95']} "
            f"| {fmt(vm['tokens_avg'])} | {fmt(vm['cost_avg'])} |"
        )

    print("\n## Вклад решений (с решением → без него; Δ = с − без)\n")
    for title, with_key, without_key in CONTRIBUTIONS:
        a, b = metrics.get(with_key), metrics.get(without_key)
        if not a or not b:
            continue

        def delta(field: str, digits: int = 2) -> str:
            va, vb = a[field], b[field]
            if va is None or vb is None:
                return "—"
            diff = round(va - vb, digits)
            return f"{diff:+.{digits}f}"

        print(f"### {title}\n")
        print(f"- MAE: {a['mae']} → {b['mae']} (Δ {delta('mae')})")
        print(f"- Δ≤1, %: {a['within_1']} → {b['within_1']} (Δ {delta('within_1', 1)} п.п.)")
        print(f"- EM, %: {a['em']} → {b['em']} (Δ {delta('em', 1)} п.п.)")
        print(f"- Recall, %: {a['recall']} → {b['recall']} (Δ {delta('recall', 1)} п.п.)")
        print(f"- FPR, %: {a['fpr']} → {b['fpr']} (Δ {delta('fpr', 1)} п.п.)")
        print(f"- Injection, %: {a['injection']} → {b['injection']} (Δ {delta('injection', 1)} п.п.)")
        print(f"- Graceful, %: {a['graceful']} → {b['graceful']} (Δ {delta('graceful', 1)} п.п.)")
        print(f"- Latency avg, мс: {a['lat_avg']} → {b['lat_avg']} (Δ {delta('lat_avg', 0)})")
        print(f"- Токены avg: {a['tokens_avg']} → {b['tokens_avg']} (Δ {delta('tokens_avg', 1)})")
        print(f"- Стоимость avg, ₽: {a['cost_avg']} → {b['cost_avg']} (Δ {delta('cost_avg', 4)})")
        print()


if __name__ == "__main__":
    main()
