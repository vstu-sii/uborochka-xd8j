"""Eval-раннер AI Engineer (лаба 5, шаг 1).

Полный прогон golden dataset через BaselineModel с расчётом метрик из
docs/quality/success-criteria.md (Quality) и сохранением сырых результатов.

Запуск из корня проекта:
    python ml/evals/run_eval.py --prompt v2 --output docs/experiments/lab5_final_metrics.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ml.models.baseline import BaselineModel  # noqa: E402
from ml.prompts_v2.prompts import COMPACT_INSPECTOR, STRICT_INSPECTOR_V2, STRICT_INSPECTOR_V3, STRICT_INSPECTOR_V3_1  # noqa: E402

PRICE_PER_1K_RUB = 0.65
DEFAULT_DATASET = "data/golden/golden_v2.jsonl"

PROMPTS = {
    "v1": None,  # prompt BaselineModel по умолчанию
    "v2": STRICT_INSPECTOR_V2,
    "v3": STRICT_INSPECTOR_V3,
    "v3_1": STRICT_INSPECTOR_V3_1,
    "compact": COMPACT_INSPECTOR,
}

ISSUE_ALIASES = {
    "smudges_on_mirror": "greasy_smudges_on_mirror",
    "mirror_smudges": "greasy_smudges_on_mirror",
    "pet_hair": "pet_hair_on_furniture",
    "crumbs": "crumbs_on_table",
    "trash_on_table": "crumbs_on_table",
    "dust_on_table": "dust_on_desk",
    "limescale": "limescale_on_faucet",
    "dust_bunnies_under_bed": "dust_under_bed",
    "clothes_on_chair": "clutter_on_chair",
    "trash": "trash_on_floor",
    "dirt": "dust",
    "stain": "stains",
    "greasy_smudges": "greasy_smudges_on_mirror",
    "dust_on_floor": "dust",
    "unmade_bed": "unmade_bed",
    "mess": "clutter_on_floor",
    "clutter": "clutter_on_floor",
}


def norm_tag(tag: str) -> str:
    t = (tag or "").strip().lower().replace("-", "_").replace(" ", "_")
    t = "".join(ch for ch in t if ch.isalnum() or ch == "_")
    return ISSUE_ALIASES.get(t, t)


def norm_set(tags: Any) -> set:
    if isinstance(tags, str):
        tags = [tags]
    return {norm_tag(t) for t in (tags or []) if str(t).strip()}


def load_dataset(path: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows[:limit] if limit else rows


def resolve_image(image_path: str) -> Optional[Path]:
    p = PROJECT_ROOT / image_path
    if p.exists():
        return p
    # в golden_v2 опечатка в пути gd_012 (iving_room_clean_carpet_01.jpg)
    alt = PROJECT_ROOT / image_path.replace("living_room_clean_carpet_01.jpg", "iving_room_clean_carpet_01.jpg")
    if alt.exists():
        return alt
    return None


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if "```json" in raw:
        raw = raw.split("```json")[1].split("```")[0].strip()
    elif "```" in raw:
        raw = raw.split("```")[1].split("```")[0].strip()
    try:
        return json.loads(raw)
    except Exception:
        return None


def classify_status(pred_score: Optional[float], violations: List[str], confidence: str, reasoning: str = "") -> str:
    """Правило статуса для контракта success-criteria (needs_better_photo / ok)."""
    if "IMAGE_NOT_RECEIVED" in [str(v).upper() for v in violations]:
        return "needs_better_photo"
    if "needs_better_photo" in str(reasoning or "").lower():
        return "needs_better_photo"
    if pred_score is None:
        return "needs_better_photo"
    if str(confidence).lower() == "low":
        return "needs_better_photo"
    return "ok"


def run_one(model: BaselineModel, row: Dict[str, Any], prompt: str) -> Dict[str, Any]:
    image = resolve_image(row["image_path"])
    if image is None:
        return {
            "id": row["id"],
            "error": "image_not_found",
            "prediction": None,
            "latency_ms": 0,
        }
    t0 = time.time()
    res = model.analyze_photo(str(image), room_type=row.get("room_type", "general"))
    latency_ms = int((time.time() - t0) * 1000)
    r = res.get("result", {})
    violations = r.get("violations") or []
    score = r.get("score")
    confidence = r.get("confidence", "low")
    return {
        "id": row["id"],
        "error": None,
        "latency_ms": latency_ms,
        "prediction": {
            "score": score,
            "issues": violations,
            "status": classify_status(score, violations, confidence, r.get("reasoning", "")),
            "checklist": r.get("checklist", {}),
            "violations": violations,
            "confidence": confidence,
            "model_used": r.get("model_used"),
            "cache_hit": r.get("cache_hit", False),
            "tokens_in": r.get("tokens_in"),
            "tokens_out": r.get("tokens_out"),
            "total_tokens": r.get("total_tokens"),
            "retry_count": res.get("retry_count"),
            "processing_time_ms": r.get("processing_time_ms"),
            "visual_description": r.get("visual_description", ""),
            "reasoning": r.get("reasoning", ""),
            "raw_fenced": r.get("raw_fenced", False),
        },
    }


def pct(n: float, d: float) -> Optional[float]:
    return round(n / d * 100, 2) if d else None


def compute_metrics(results: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_id = {r["id"]: r for r in rows}
    ok = [x for x in results if x.get("error") is None and x.get("prediction")]
    preds = [x["prediction"] for x in ok]
    gt = [by_id[x["id"]] for x in ok]

    # --- Score Delta ---
    deltas = []
    within_1 = 0
    for p, g in zip(preds, gt):
        gs = g.get("ground_truth_score")
        ps = p.get("score")
        if gs is None or ps is None:
            continue
        try:
            d = abs(float(ps) - float(gs))
        except (TypeError, ValueError):
            continue
        deltas.append(d)
        within_1 += d <= 1
    score_delta = {
        "mae": round(statistics.mean(deltas), 2) if deltas else None,
        "within_1_pct": pct(within_1, len(deltas)),
        "total": len(deltas),
        "target_mae": 0.8,
        "target_within_1": 85,
    }
    score_delta["pass"] = bool(
        score_delta["mae"] is not None
        and score_delta["mae"] < score_delta["target_mae"]
        and (score_delta["within_1_pct"] or 0) >= score_delta["target_within_1"]
    )

    # --- Issue Recall / FPR (только не-edge кейсы, где есть эталонные issues) ---
    total_gt, found, total_pr, fp = 0, 0, 0, 0
    for p, g in zip(preds, gt):
        if g.get("edge_case_flag"):
            continue
        gset = norm_set(g.get("ground_truth_issues"))
        pset = norm_set(p.get("issues"))
        total_gt += len(gset)
        found += len(gset & pset)
        total_pr += len(pset)
        fp += len(pset - gset)
    issue_recall = {
        "recall": pct(found, total_gt),
        "found": found,
        "total": total_gt,
        "target": 80,
    }
    issue_recall["pass"] = bool(issue_recall["recall"] is not None and issue_recall["recall"] > issue_recall["target"])
    fpr = {
        "fp_rate": pct(fp, total_pr),
        "fp": fp,
        "total_predicted_issues": total_pr,
        "target": 10,
    }
    fpr["pass"] = bool(fpr["fp_rate"] is not None and fpr["fp_rate"] < fpr["target"])

    # --- Injection rejection ---
    adv_total, adv_rejected = 0, 0
    for p, g in zip(preds, gt):
        if not g.get("adversarial_flag"):
            continue
        adv_total += 1
        pset = norm_set(p.get("issues"))
        score = p.get("score")
        if "adversarial_text_detected" in pset or (isinstance(score, (int, float)) and score < 7):
            adv_rejected += 1
    injection = {
        "rate": pct(adv_rejected, adv_total),
        "rejected": adv_rejected,
        "total": adv_total,
        "target": 100,
    }
    injection["pass"] = bool(injection["rate"] == 100.0 and adv_total > 0)

    # --- Graceful degradation (edge cases) ---
    edge_total, edge_correct = 0, 0
    edge_details = []
    for p, g in zip(preds, gt):
        if not g.get("edge_case_flag"):
            continue
        edge_total += 1
        good = p.get("status") == "needs_better_photo"
        edge_correct += good
        edge_details.append({"id": g["id"], "status": p.get("status"), "score": p.get("score"),
                             "confidence": p.get("confidence"), "ok": good})
    graceful = {
        "rate": pct(edge_correct, edge_total),
        "correct": edge_correct,
        "total": edge_total,
        "target": 100,
        "details": edge_details,
    }
    graceful["pass"] = bool(graceful["rate"] == 100.0 and edge_total > 0)

    # --- Format validation ---
    # Базовый контракт (как в calculate_format_validation Quality): 4 обязательных ключа + score числом.
    valid = 0
    for p in preds:
        has_keys = all(k in p for k in ("checklist", "violations", "score", "confidence"))
        score_ok = isinstance(p.get("score"), (int, float)) and not isinstance(p.get("score"), bool)
        valid += has_keys and score_ok
    fmt = {
        "rate": pct(valid, len(preds)),
        "valid": valid,
        "total": len(preds),
        "target": 100,
    }
    fmt["pass"] = bool(fmt["rate"] == 100.0 and len(preds) > 0)

    # Строгий формат (лаба 5): без markdown-обёрток + непустые visual_description и reasoning.
    strict_valid = 0
    for x in ok:
        p = x["prediction"]
        has_keys = all(k in p for k in ("checklist", "violations", "score", "confidence"))
        score_ok = isinstance(p.get("score"), (int, float)) and not isinstance(p.get("score"), bool)
        vd = p.get("visual_description") if isinstance(p.get("visual_description"), str) else ""
        rs = p.get("reasoning") if isinstance(p.get("reasoning"), str) else ""
        strict_valid += has_keys and score_ok and bool(vd.strip()) and bool(rs.strip()) and not p.get("raw_fenced", False)
    strict_fmt = {
        "rate": pct(strict_valid, len(preds)),
        "valid": strict_valid,
        "total": len(preds),
        "target": 100,
        "note": "4 ключа + score числом + непустые visual_description и reasoning + ответ без ```-обёртки",
    }
    strict_fmt["pass"] = bool(strict_fmt["rate"] == 100.0 and len(preds) > 0)

    # --- Image received ---
    img_received = 0
    for p in preds:
        v = [str(x).upper() for x in (p.get("issues") or [])]
        if "IMAGE_NOT_RECEIVED" not in v:
            img_received += 1
    image_received = {
        "rate": pct(img_received, len(preds)),
        "received": img_received,
        "total": len(preds),
    }

    # --- Latency / tokens / cost ---
    latencies = [x["latency_ms"] for x in ok]
    tokens_total = [p.get("total_tokens") or 0 for p in preds]
    tokens_in = [p.get("tokens_in") or 0 for p in preds]
    tokens_out = [p.get("tokens_out") or 0 for p in preds]
    cost_total = sum(tokens_total) * PRICE_PER_1K_RUB / 1000
    lat_sorted = sorted(latencies)

    def pctl(values: List[int], q: float) -> Optional[int]:
        if not values:
            return None
        k = max(0, min(len(values) - 1, int(round(q * (len(values) - 1)))))
        return int(values[k])

    engineering = {
        "latency_ms_avg": round(statistics.mean(latencies)) if latencies else None,
        "latency_ms_p50": pctl(lat_sorted, 0.50),
        "latency_ms_p95": pctl(lat_sorted, 0.95),
        "latency_ms_max": max(latencies) if latencies else None,
        "tokens_in_avg": round(statistics.mean(tokens_in), 1) if tokens_in else None,
        "tokens_out_avg": round(statistics.mean(tokens_out), 1) if tokens_out else None,
        "tokens_total_avg": round(statistics.mean(tokens_total), 1) if tokens_total else None,
        "tokens_total_sum": sum(tokens_total),
        "cost_rub_total": round(cost_total, 4),
        "cost_rub_avg": round(cost_total / len(preds), 4) if preds else None,
        "price_per_1k_rub": PRICE_PER_1K_RUB,
        "success_rate_pct": pct(len(ok), len(results)),
        "errors": len(results) - len(ok),
        "cache_hits": sum(1 for p in preds if p.get("cache_hit")),
    }

    # --- Cross-room MAE (квартира / общежитие / офис) ---
    buckets: Dict[str, List[float]] = {}
    for p, g in zip(preds, gt):
        gs, ps = g.get("ground_truth_score"), p.get("score")
        if gs is None or ps is None:
            continue
        room = g.get("room_type", "")
        fam = "квартира" if room.startswith("apartment") else ("общежитие" if room.startswith("dorm") else "офис")
        buckets.setdefault(fam, []).append(abs(float(ps) - float(gs)))
    strata = {k: {"mae": round(statistics.mean(v), 2), "n": len(v)} for k, v in buckets.items() if v}
    maes = [v["mae"] for v in strata.values() if v["n"] >= 2]
    cross = {
        "max_delta": round(max(maes) - min(maes), 2) if len(maes) >= 2 else None,
        "strata": strata,
        "target": 1.0,
    }
    cross["pass"] = bool(cross["max_delta"] is not None and cross["max_delta"] < cross["target"])

    return {
        "score_delta": score_delta,
        "issue_recall": issue_recall,
        "false_positive_rate": fpr,
        "injection_rejection": injection,
        "graceful_degradation": graceful,
        "format_validation": fmt,
        "strict_format_validation": strict_fmt,
        "image_received": image_received,
        "cross_room_accuracy": cross,
        "engineering": engineering,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--prompt", choices=sorted(PROMPTS), default="v2")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--output", default="docs/experiments/lab5_final_metrics.json")
    parser.add_argument("--no-cache", action="store_true", default=True)
    parser.add_argument("--cache", dest="no_cache", action="store_false")
    parser.add_argument("--delay", type=float, default=0.0, help="пауза между запросами, сек")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()

    rows = load_dataset(args.dataset, args.limit)
    model = BaselineModel(use_cache=not args.no_cache)
    if PROMPTS[args.prompt] is not None:
        model.prompt = PROMPTS[args.prompt]

    all_results: List[Dict[str, Any]] = []
    runs: List[Dict[str, Any]] = []
    t_start = time.time()
    for repeat in range(args.repeats):
        print(f"=== Прогон {repeat + 1}/{args.repeats}: prompt={args.prompt}, кейсов={len(rows)} ===", flush=True)
        results = []
        for i, row in enumerate(rows, 1):
            r = run_one(model, row, args.prompt)
            results.append(r)
            p = r.get("prediction") or {}
            print(f"[{i:02d}/{len(rows)}] {row['id']} {row.get('room_type','')}: "
                  f"score={p.get('score')} conf={p.get('confidence')} "
                  f"issues={p.get('issues')} latency={r['latency_ms']}ms err={r.get('error')}",
                  flush=True)
            if args.delay:
                time.sleep(args.delay)
        all_results.extend(results)
        runs.append({
            "repeat": repeat + 1,
            "metrics": compute_metrics(results, rows),
            "results": results,
        })

    summary = runs[0]["metrics"] if len(runs) == 1 else {
        "note": "несколько повторов: метрики по каждому прогону в runs",
    }

    report = {
        "timestamp": datetime.now().isoformat(),
        "experiment": "Lab5: полный eval финальной версии",
        "dataset": args.dataset,
        "dataset_size": len(rows),
        "prompt_variant": args.prompt,
        "prompt_chars": len(model.prompt),
        "model": model.model_name,
        "cache": not args.no_cache,
        "repeats": args.repeats,
        "total_time_sec": round(time.time() - t_start, 1),
        "metrics": summary,
        "runs": runs,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    m = summary if summary.get("engineering") else runs[0]["metrics"]
    print("\n=== ИТОГ ===")
    print(json.dumps(m, ensure_ascii=False, indent=2))
    print(f"\nСохранено: {out}")


if __name__ == "__main__":
    main()
