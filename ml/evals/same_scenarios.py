"""Сквозной замер тех же 3 сценариев, что в лабах 3 и 4, после фикса доставки фото."""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from ml.models.baseline import BaselineModel
from ml.prompts_v2.prompts import STRICT_INSPECTOR_V2

SCENARIOS = [
    {"id": "S1", "photo": "test.jpg", "room_type": "bedroom", "description": "Спальня"},
    {"id": "S2", "photo": "test.jpg", "room_type": "bathroom", "description": "Ванная"},
    {"id": "S3", "photo": "test.jpg", "room_type": "general", "description": "Общий план"},
]

model = BaselineModel(use_cache=False)
model.prompt = STRICT_INSPECTOR_V2

results = []
for sc in SCENARIOS:
    t0 = time.time()
    res = model.analyze_photo(sc["photo"], room_type=sc["room_type"])
    latency = int((time.time() - t0) * 1000)
    r = res["result"]
    row = {
        "scenario_id": sc["id"],
        "photo": sc["photo"],
        "room_type": sc["room_type"],
        "score": r.get("score"),
        "confidence": r.get("confidence"),
        "violations": r.get("violations", []),
        "latency_ms": latency,
        "tokens_in": r.get("tokens_in"),
        "tokens_out": r.get("tokens_out"),
        "total_tokens": r.get("total_tokens"),
        "cost_rub": round((r.get("total_tokens") or 0) * 0.65 / 1000, 4),
    }
    results.append(row)
    print(sc["id"], row, flush=True)

scores = [r["score"] for r in results]
lat = [r["latency_ms"] for r in results]
tok = [r["total_tokens"] for r in results]
out = {
    "timestamp": datetime.now().isoformat(),
    "experiment": "Lab5: те же 3 сценария лаб 3-4 после фикса attachments",
    "model": model.model_name,
    "prompt": "STRICT_INSPECTOR_V2",
    "results": results,
    "stats": {
        "avg_score": round(sum(scores) / len(scores), 2),
        "avg_latency_ms": round(sum(lat) / len(lat)),
        "avg_tokens_total": round(sum(tok) / len(tok), 1),
        "avg_cost_rub": round(sum(r["cost_rub"] for r in results) / len(results), 4),
        "image_not_received_count": sum(1 for r in results if "IMAGE_NOT_RECEIVED" in r["violations"]),
    },
}
out_path = PROJECT_ROOT / "docs/experiments/lab5_same_scenarios.json"
out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("saved:", out_path)
print("stats:", out["stats"])
