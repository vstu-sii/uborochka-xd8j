
import sys
import json
import time
from pathlib import Path
from datetime import datetime

sys.path.append(str(Path(__file__).resolve().parents[2]))

from ml.models.baseline import BaselineModel
from ml.prompts_v2.prompts import STRICT_INSPECTOR_V2

# === СЦЕНАРИИ СРАВНЕНИЯ ===
AB_SCENARIOS = [
    {"id": "S1", "photo": "test.jpg", "room_type": "bedroom", "description": "Спальня"},
    {"id": "S2", "photo": "test.jpg", "room_type": "bathroom", "description": "Ванная"},
    {"id": "S3", "photo": "test.jpg", "room_type": "general", "description": "Общий план"},
]


def run_variant(model, prompt, scenario):
    """Запускает один вариант промпта на одном сценарии."""
    original_prompt = model.prompt
    model.prompt = prompt

    start = time.time()
    result = model.analyze_photo(scenario["photo"], room_type=scenario["room_type"])
    latency = time.time() - start

    model.prompt = original_prompt

    return {
        "scenario_id": scenario["id"],
        "score": result["result"]["score"],
        "confidence": result["result"]["confidence"],
        "violations": result["result"]["violations"],
        "latency_ms": int(latency * 1000),
        "tokens_out": result["result"].get("tokens_out", 0),
        "visual_description": result["result"].get("visual_description", ""),
        "reasoning": result["result"].get("reasoning", ""),
    }


def run_ab_experiment():
    """Запускает A/B эксперимент: вариант A (baseline) vs вариант B (v2)."""

    print("A/B ЭКСПЕРИМЕНТ")
    print("Вариант A: Baseline (v1)")
    print("Вариант B: Strict Inspector (v2)")


    model = BaselineModel()
    baseline_prompt = model.prompt

    results_a = []
    results_b = []

    for scenario in AB_SCENARIOS:
        print(f"\nСценарий {scenario['id']}: {scenario['description']}")

        # Вариант A
        print("  [A] Baseline...")
        res_a = run_variant(model, baseline_prompt, scenario)
        results_a.append(res_a)
        print(f"      Score={res_a['score']}, Violations={res_a['violations']}")

        # Вариант B
        print("  [B] Strict Inspector v2...")
        res_b = run_variant(model, STRICT_INSPECTOR_V2, scenario)
        results_b.append(res_b)
        print(f"      Score={res_b['score']}, Violations={res_b['violations']}")

    # === СТАТИСТИКА ===
    def stats(results):
        scores = [r["score"] for r in results]
        latencies = [r["latency_ms"] for r in results]
        tokens = [r["tokens_out"] for r in results]
        return {
            "avg_score": sum(scores) / len(scores),
            "min_score": min(scores),
            "max_score": max(scores),
            "avg_latency_ms": sum(latencies) / len(latencies),
            "avg_tokens_out": sum(tokens) / len(tokens),
            "image_not_received_count": sum(1 for r in results if "IMAGE_NOT_RECEIVED" in r["violations"]),
        }

    stats_a = stats(results_a)
    stats_b = stats(results_b)

    print("РЕЗУЛЬТАТЫ A/B")


    print(f"\nВариант A (Baseline):")
    print(f"  Средний score: {stats_a['avg_score']:.1f}")
    print(f"  Средняя latency: {stats_a['avg_latency_ms']:.0f} мс")
    print(f"  Средние токены: {stats_a['avg_tokens_out']:.0f}")
    print(f"  IMAGE_NOT_RECEIVED: {stats_a['image_not_received_count']}/{len(results_a)}")

    print(f"\nВариант B (Strict Inspector v2):")
    print(f"  Средний score: {stats_b['avg_score']:.1f}")
    print(f"  Средняя latency: {stats_b['avg_latency_ms']:.0f} мс")
    print(f"  Средние токены: {stats_b['avg_tokens_out']:.0f}")
    print(f"  IMAGE_NOT_RECEIVED: {stats_b['image_not_received_count']}/{len(results_b)}")


    output = {
        "timestamp": datetime.now().isoformat(),
        "experiment": "A/B: Baseline vs Strict Inspector v2",
        "scenarios": AB_SCENARIOS,
        "variant_a": {"name": "Baseline (v1)", "results": results_a, "stats": stats_a},
        "variant_b": {"name": "Strict Inspector (v2)", "results": results_b, "stats": stats_b},
    }

    output_path = Path("docs/experiments/evals_v2.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"\n Результаты сохранены в: {output_path}")

    return output


if __name__ == "__main__":
    run_ab_experiment()