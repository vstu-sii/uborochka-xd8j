"""Живой замер вклада кэша: два одинаковых запроса (холодный и повторный).

Кэш пишется во временный каталог, `ml/cache_store` не изменяется.
Тратит один запрос в GigaChat (второй берётся из кэша).
Запуск из корня проекта:
    python ml/evals/cache_bench.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ml.models.baseline import BaselineModel  # noqa: E402
from ml.prompts_v2.prompts import STRICT_INSPECTOR_V3  # noqa: E402
import cache as response_cache  # noqa: E402

PRICE_PER_1K_RUB = 0.65
PHOTO = "test.jpg"
ROOM_TYPE = "bedroom"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        response_cache.CACHE_DIR = Path(tmp)
        model = BaselineModel(use_cache=True)
        model.prompt = STRICT_INSPECTOR_V3

        rows = []
        for call in (1, 2):
            t0 = time.time()
            res = model.analyze_photo(PHOTO, room_type=ROOM_TYPE)
            wall_ms = int((time.time() - t0) * 1000)
            r = res["result"]
            total = r.get("total_tokens") or 0
            row = {
                "call": call,
                "cache_hit": r.get("cache_hit", False),
                "latency_ms": r.get("processing_time_ms", wall_ms),
                "tokens_in": r.get("tokens_in"),
                "tokens_out": r.get("tokens_out"),
                "total_tokens": total,
                "cost_rub": round(total * PRICE_PER_1K_RUB / 1000, 4),
                "score": r.get("score"),
                "violations": r.get("violations", []),
            }
            rows.append(row)
            print(row, flush=True)

    cold, warm = rows
    report = {
        "timestamp": datetime.now().isoformat(),
        "experiment": "Lab5 ablation: кэш (два одинаковых запроса подряд)",
        "model": model.model_name,
        "prompt": "STRICT_INSPECTOR_V3",
        "prompt_chars": len(model.prompt),
        "photo": PHOTO,
        "room_type": ROOM_TYPE,
        "price_per_1k_rub": PRICE_PER_1K_RUB,
        "results": rows,
        "delta": {
            "latency_ms": warm["latency_ms"] - cold["latency_ms"],
            "total_tokens": warm["total_tokens"] - cold["total_tokens"],
            "cost_rub": round(warm["cost_rub"] - cold["cost_rub"], 4),
        },
    }
    out = PROJECT_ROOT / "docs/experiments/lab5_ablation_cache.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved:", out)
    print("delta:", report["delta"])


if __name__ == "__main__":
    main()
