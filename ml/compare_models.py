"""
Сравнение GigaChat и моделей OpenRouter на одинаковых сценариях.

Примеры:
  python ml/compare_models.py
  python ml/compare_models.py --openrouter-models google/gemini-2.5-flash,openai/gpt-4o-mini
  python ml/compare_models.py --no-gigachat --openrouter-models google/gemini-2.5-flash
  python ml/compare_models.py --photo test.jpg --room-types bedroom,bathroom,general --prompt-version v2

Результаты:
  docs/experiments/openrouter_compare.json
  docs/experiments/openrouter_compare.md
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from ml.models.baseline import BaselineModel
from ml.models.openrouter import OpenRouterModel
from ml.prompts_v2.prompts import STRICT_INSPECTOR_V2
from ml.tracing.langfuse_tracer import get_tracer

GIGACHAT_PRICE_PER_1K_RUB = 0.65
TRACES_FILE = PROJECT_ROOT / "ml" / "tracing" / "traces.jsonl"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сравнение GigaChat и OpenRouter на одинаковых сценариях")
    parser.add_argument("--photo", default="test.jpg", help="Фото для проверки (по умолчанию test.jpg)")
    parser.add_argument(
        "--room-types",
        default="bedroom,bathroom,general",
        help="Типы комнат через запятую (по умолчанию bedroom,bathroom,general)",
    )
    parser.add_argument(
        "--openrouter-models",
        default="",
        help="Модели OpenRouter через запятую (по умолчанию из OPENROUTER_MODEL / OPENROUTER_FALLBACK_MODELS)",
    )
    parser.add_argument(
        "--prompt-version",
        choices=["v2", "baseline"],
        default="v2",
        help="Какой промпт использовать для всех моделей (по умолчанию v2 = STRICT_INSPECTOR_V2)",
    )
    parser.add_argument("--no-gigachat", action="store_true", help="Не запускать GigaChat")
    parser.add_argument("--no-openrouter", action="store_true", help="Не запускать OpenRouter")
    parser.add_argument("--no-cache", action="store_true", help="Отключить кэш (по умолчанию кэш выключен)")
    parser.add_argument("--use-cache", action="store_true", help="Включить кэш ответов")
    parser.add_argument(
        "--output-prefix",
        default="docs/experiments/openrouter_compare",
        help="Префикс для файлов результатов (без расширения)",
    )
    return parser.parse_args()


def _read_last_trace_answer() -> Optional[Dict[str, Any]]:
    """Достаёт распарсенный ответ модели из последней строки локального JSONL."""
    if not TRACES_FILE.exists():
        return None
    try:
        lines = TRACES_FILE.read_text(encoding="utf-8").splitlines()
        if not lines:
            return None
        trace = json.loads(lines[-1])
        if trace.get("status") != "success" or not trace.get("answer"):
            return None
        raw = str(trace["answer"]).strip()
        if "```json" in raw:
            raw = raw.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in raw:
            raw = raw.split("```", 1)[1].split("```", 1)[0].strip()
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def build_models(args: argparse.Namespace) -> List[Dict[str, Any]]:
    use_cache = bool(args.use_cache and not args.no_cache)
    entries: List[Dict[str, Any]] = []

    gigachat_model: Optional[BaselineModel] = None
    if not args.no_gigachat:
        try:
            gigachat_model = BaselineModel(use_cache=use_cache)
        except Exception as exc:
            print(f"[WARN] GigaChat недоступен: {exc}")

    prompt = STRICT_INSPECTOR_V2
    if args.prompt_version == "baseline":
        if gigachat_model is not None:
            prompt = gigachat_model.prompt
        else:
            print("[WARN] --prompt-version baseline требует GigaChat (для чтения baseline-промпта); используем v2")
            prompt = STRICT_INSPECTOR_V2

    if gigachat_model is not None:
        gigachat_model.prompt = prompt
        entries.append({
            "provider": "gigachat",
            "model": gigachat_model.model_name,
            "instance": gigachat_model,
        })

    if not args.no_openrouter:
        models = [m.strip() for m in args.openrouter_models.split(",") if m.strip()] or None
        try:
            or_model = OpenRouterModel(use_cache=use_cache, models=models, prompt=prompt)
            for model_id in or_model.models:
                # Отдельный экземпляр на каждую модель, чтобы не смешивать fallback-цепочки
                entries.append({
                    "provider": "openrouter",
                    "model": model_id,
                    "instance": OpenRouterModel(use_cache=use_cache, models=[model_id], prompt=prompt),
                })
        except Exception as exc:
            print(f"[WARN] OpenRouter недоступен: {exc}")

    return entries


def run_benchmark(args: argparse.Namespace) -> int:
    photo_path = Path(args.photo)
    if not photo_path.is_absolute():
        photo_path = PROJECT_ROOT / photo_path
    if not photo_path.exists():
        print(f"Фото не найдено: {photo_path}")
        return 1

    room_types = [r.strip() for r in args.room_types.split(",") if r.strip()]
    entries = build_models(args)
    if not entries:
        print("Нет доступных моделей. Проверь GIGACHAT_AUTH_KEY и OPENROUTER_API_KEY в .env")
        return 1

    print("Модели для сравнения:")
    for e in entries:
        print(f"  - [{e['provider']}] {e['model']}")
    print(f"Фото: {photo_path.name}; сценарии: {room_types}; промпт: {args.prompt_version}\n")

    results: List[Dict[str, Any]] = []
    try:
        for entry in entries:
            instance = entry["instance"]
            for idx, room_type in enumerate(room_types, start=1):
                scenario_id = f"S{idx}"
                print(f"[{entry['provider']}:{entry['model']}] {scenario_id} ({room_type})...")
                try:
                    response = instance.analyze_photo(str(photo_path), room_type=room_type)
                    r = response.get("result", {})
                    raw = _read_last_trace_answer() or {}
                    violations = r.get("violations") or []
                    error = next(
                        (str(v) for v in violations if str(v).startswith("Ошибка AI")),
                        None,
                    )
                    image_received = (
                        error is None and "IMAGE_NOT_RECEIVED" not in [str(v) for v in violations]
                    )
                    tokens_in = r.get("tokens_in")
                    tokens_out = r.get("tokens_out")
                    total_tokens = r.get("total_tokens")
                    cost_rub = None
                    if total_tokens is not None:
                        cost_rub = round(float(total_tokens) * GIGACHAT_PRICE_PER_1K_RUB / 1000.0, 6)
                    usage = getattr(instance, "last_usage", {}) or {}
                    cost_usd = usage.get("cost") if entry["provider"] == "openrouter" else None

                    row = {
                        "provider": entry["provider"],
                        "model": entry["model"],
                        "scenario_id": scenario_id,
                        "room_type": room_type,
                        "photo": photo_path.name,
                        "score": r.get("score"),
                        "confidence": r.get("confidence"),
                        "violations": violations,
                        "checklist": r.get("checklist"),
                        "image_received": image_received,
                        "visual_description": raw.get("visual_description"),
                        "reasoning": raw.get("reasoning"),
                        "latency_ms": r.get("processing_time_ms"),
                        "tokens_in": tokens_in,
                        "tokens_out": tokens_out,
                        "total_tokens": total_tokens,
                        "cost_rub_estimate": cost_rub if entry["provider"] == "gigachat" else None,
                        "cost_usd": cost_usd,
                        "error": error,
                    }
                    results.append(row)
                    print(
                        f"    score={row['score']} conf={row['confidence']} "
                        f"image_received={row['image_received']} latency={row['latency_ms']}ms "
                        f"tokens={total_tokens}"
                    )
                except Exception as exc:
                    results.append({
                        "provider": entry["provider"],
                        "model": entry["model"],
                        "scenario_id": scenario_id,
                        "room_type": room_type,
                        "photo": photo_path.name,
                        "error": f"Исключение: {exc}",
                    })
                    print(f"    [ERROR] {exc}")
                time.sleep(0.5)
    finally:
        get_tracer().flush()

    output_prefix = Path(args.output_prefix)
    if not output_prefix.is_absolute():
        output_prefix = PROJECT_ROOT / output_prefix
    output_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = output_prefix.with_suffix(".json")
    md_path = output_prefix.with_suffix(".md")

    payload = {
        "timestamp": datetime.now().isoformat(),
        "prompt_version": args.prompt_version,
        "photo": photo_path.name,
        "room_types": room_types,
        "results": results,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines: List[str] = []
    md_lines.append("# Сравнение моделей: GigaChat vs OpenRouter\n\n")
    md_lines.append(f"**Дата:** {payload['timestamp']}  \n")
    md_lines.append(f"**Фото:** `{photo_path.name}`  \n")
    md_lines.append(f"**Сценарии (room_type):** {', '.join(room_types)}  \n")
    md_lines.append(f"**Промпт:** {args.prompt_version}  \n\n")

    # Сводка по моделям
    md_lines.append("## Сводка по моделям\n\n")
    md_lines.append("| Провайдер | Модель | Картинка дошла | Средний score | Средняя latency, мс | Всего токенов | Ошибок |\n")
    md_lines.append("|-----------|--------|----------------|---------------|---------------------|---------------|--------|\n")
    keys = list(dict.fromkeys((r["provider"], r["model"]) for r in results))
    for provider, model_id in keys:
        rows = [r for r in results if r["provider"] == provider and r["model"] == model_id]
        ok_rows = [r for r in rows if r.get("error") is None]
        received = sum(1 for r in rows if r.get("image_received"))
        scores = [r["score"] for r in ok_rows if isinstance(r.get("score"), (int, float))]
        latencies = [r["latency_ms"] for r in ok_rows if isinstance(r.get("latency_ms"), (int, float))]
        tokens = [r["total_tokens"] for r in ok_rows if isinstance(r.get("total_tokens"), (int, float))]
        errors_count = sum(1 for r in rows if r.get("error"))
        avg_score = f"{sum(scores) / len(scores):.1f}" if scores else "—"
        avg_lat = f"{sum(latencies) / len(latencies):.0f}" if latencies else "—"
        total_tok = str(sum(tokens)) if tokens else "—"
        md_lines.append(
            f"| {provider} | `{model_id}` | {received}/{len(rows)} | {avg_score} | {avg_lat} | {total_tok} | {errors_count} |\n"
        )

    md_lines.append("\n## Детали по сценариям\n\n")
    md_lines.append("| Сценарий | Провайдер | Модель | Score | Conf | Image received | Violations | Latency, мс | Tokens in/out | Стоимость |\n")
    md_lines.append("|----------|-----------|--------|-------|------|----------------|------------|-------------|---------------|-----------|\n")
    for r in results:
        if r.get("error"):
            md_lines.append(
                f"| {r['scenario_id']} ({r['room_type']}) | {r['provider']} | `{r['model']}` | — | — | — | — | — | — | ERROR: {r['error']} |\n"
            )
            continue
        violations = ", ".join(str(v) for v in (r.get("violations") or [])) or "—"
        cost = "—"
        if r.get("cost_usd") is not None:
            cost = f"${r['cost_usd']:.6f}"
        elif r.get("cost_rub_estimate") is not None:
            cost = f"~{r['cost_rub_estimate']:.4f} ₽"
        md_lines.append(
            f"| {r['scenario_id']} ({r['room_type']}) | {r['provider']} | `{r['model']}` | "
            f"{r.get('score')} | {r.get('confidence')} | {r.get('image_received')} | {violations} | "
            f"{r.get('latency_ms')} | {r.get('tokens_in')}/{r.get('tokens_out')} | {cost} |\n"
        )

    md_lines.append("\n## Визуальное описание (visual_description)\n\n")
    for r in results:
        if r.get("error") or not r.get("visual_description"):
            continue
        md_lines.append(f"- **{r['scenario_id']} / {r['provider']} / `{r['model']}`**: {r['visual_description']}\n")

    md_lines.append("\n> Стоимость GigaChat — оценка по тарифу 0,65 ₽ / 1000 токенов; "
                    "стоимость OpenRouter — поле `usage.cost` из ответа API (USD-кредиты).\n")

    md_path.write_text("".join(md_lines), encoding="utf-8")

    print(f"\nJSON: {json_path}")
    print(f"Отчёт: {md_path}")
    return 0


def main() -> int:
    return run_benchmark(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
