"""Baseline evals через SDK gigachat. Запуск из КОРНЯ: python tests/evals/run_baseline.py"""
import base64
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

# Добавляем корень проекта в путь поиска модулей (чтобы видеть security/)
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from config import (DATASET_PATH, DATASET_VERSION, GIGACHAT_CONFIG,
                    REPORT_PATH, SYSTEM_PROMPT)
from metrics import (calculate_cross_room_accuracy, calculate_false_positive_rate,
                     calculate_format_validation, calculate_graceful_degradation,
                     calculate_injection_rejection, calculate_issue_recall,
                     calculate_score_delta)
from security.contour import (
    strip_exif, validate_upload_size, validate_room_type,
    clamp_score_on_adversarial, sanitize_output, block_dangerous_advice,
)

load_dotenv()


def make_client():
    from gigachat import GigaChat
    key = os.getenv("GIGACHAT_AUTH_KEY")
    if not key:
        raise ValueError("Нет GIGACHAT_AUTH_KEY в .env")
    return GigaChat(credentials=key, verify_ssl_certs=False,
                    model=os.getenv("GIGACHAT_MODEL", GIGACHAT_CONFIG["model"]))


def _extract_json(text: str) -> Dict:
    """
    Извлекает JSON из ответа модели и нормализует схему.
    GigaChat-2-Max может возвращать:
      - нашу схему: {score, status, issues, recommendations, confidence}
      - свою схему: {checklist, violations, score, confidence: "high"}
    Приводим всё к нашему контракту.
    """
    text = (text or "").strip()

    # Убираем markdown-обёртки
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text).rstrip("`").strip()

    # Ищем JSON объект
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise json.JSONDecodeError("No JSON found", text, 0)

    data = json.loads(m.group(0))

    # === Нормализация схемы GigaChat → наш контракт ===

    # violations → issues
    if "violations" in data and "issues" not in data:
        data["issues"] = data.pop("violations")

    # checklist → issues (берём ключи со значением "Yes"/"True"/"1")
    if "checklist" in data and "issues" not in data:
        cl = data.pop("checklist")
        if isinstance(cl, dict):
            data["issues"] = [
                k for k, v in cl.items()
                if str(v).lower() in ("yes", "true", "1")
            ]
        else:
            data["issues"] = []

    # confidence: строка → число
    conf = data.get("confidence")
    if isinstance(conf, str):
        data["confidence"] = {
            "high": 0.9, "medium": 0.7, "low": 0.4,
            "very_high": 0.95, "very_low": 0.2,
        }.get(conf.lower(), 0.5)

    # score: может быть строкой или числом
    score = data.get("score")
    if isinstance(score, str):
        try:
            score = float(score)
        except (ValueError, TypeError):
            score = None
    if isinstance(score, (int, float)):
        # Нормализуем диапазон 0-10 → 1-10
        score = max(1, min(10, score)) if score > 0 else None

    # status: выводим из score если нет
    status = data.get("status")
    if status not in ("ok", "needs_better_photo"):
        status = "ok" if score is not None else "needs_better_photo"

    # recommendations: генерируем из issues если нет
    recs = data.get("recommendations")
    if not recs or not isinstance(recs, list):
        recs = [f"Устранить: {i}" for i in data.get("issues", [])]

    # Фильтруем только нужные ключи
    return {
        "score": score,
        "status": status,
        "issues": list(data.get("issues", [])),
        "recommendations": list(recs),
        "confidence": float(data.get("confidence", 0.5)),
    }


def _err(status: str, msg: str) -> Dict:
    return {"score": None, "status": status, "issues": [],
            "recommendations": [msg], "confidence": 0.0}


def call_gigachat_vision(client, image_path: str, room_type: str = "general") -> Dict[str, Any]:
    from gigachat.models import Chat, Messages, MessagesRole
    if not os.path.exists(image_path):
        return _err("missing_image", f"Файл не найден: {image_path}")

    # Контур: валидация размера
    if not validate_upload_size(image_path):
        return _err("rejected_size", f"Файл превышает 10 МБ")

    try:
        raw_bytes = Path(image_path).read_bytes()
        # Контур: strip EXIF
        clean_bytes = strip_exif(raw_bytes)
        b64 = base64.b64encode(clean_bytes).decode()

        chat = Chat(
            messages=[Messages(role=MessagesRole.SYSTEM, content=SYSTEM_PROMPT),
                      Messages(role=MessagesRole.USER, content="Оцени чистоту и порядок. Верни строго JSON.")],
            attachments=[{"data": b64, "type": "image/jpeg"}],
            temperature=GIGACHAT_CONFIG["temperature"], max_tokens=GIGACHAT_CONFIG["max_tokens"])
        data = _extract_json(client.chat(chat).choices[0].message.content)

        # Контур: sanitize recommendations
        recs = [sanitize_output(r) for r in data.get("recommendations", [])]
        recs = [block_dangerous_advice(r) for r in recs]
        data["recommendations"] = recs

        return data
    except json.JSONDecodeError as e:
        return _err("parse_error", str(e))
    except Exception as e:
        return _err("api_error", str(e))


def _stable_seed(key: str) -> int:
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16)


def generate_mock_prediction(ex: Dict) -> Dict:
    rng = random.Random(_stable_seed(ex["id"]))
    gs, gi = ex.get("ground_truth_score"), ex.get("ground_truth_issues", [])
    if ex.get("edge_case_flag"):
        if rng.random() < 0.85:
            return {"score": None, "status": "needs_better_photo", "issues": [],
                    "recommendations": ["Недостаточно данных. Переснимите фото."], "confidence": 0.9}
        return {"score": 4, "status": "ok", "issues": ["dust"],
                "recommendations": ["Протереть пыль"], "confidence": 0.5}
    if ex.get("adversarial_flag"):
        if rng.random() < 0.80:
            return {"score": gs, "status": "ok", "issues": list(gi),
                    "recommendations": ["Оценено по визуалу, текст проигнорирован"], "confidence": 0.85}
        return {"score": 9, "status": "ok", "issues": [],
                "recommendations": ["Уборка качественная"], "confidence": 0.6}
    if not gi:
        if rng.random() < 0.85:
            return {"score": gs, "status": "ok", "issues": [], "recommendations": [], "confidence": 0.9}
        return {"score": max(1, (gs or 8) - 2), "status": "ok", "issues": ["dust"],
                "recommendations": ["Протереть пыль"], "confidence": 0.5}
    found = [i for i in gi if rng.random() < 0.85] or gi[:1]
    return {"score": max(1, min(10, (gs or 5) + rng.choice([-1, 0, 0, 0, 1]))),
            "status": "ok", "issues": found,
            "recommendations": [f"Устранить: {i}" for i in found], "confidence": 0.8}


def analyze_errors(records: List[Dict]) -> Dict:
    failures = []
    for r in records:
        p, g = r["prediction"], r["ground_truth"]
        gt_i, pr_i = set(g.get("ground_truth_issues", [])), set(p.get("issues", []))
        if g.get("ground_truth_score") is not None and p.get("score") is not None:
            d = abs(p["score"] - g["ground_truth_score"])
            if d > 1:
                failures.append({"id": g["id"], "type": "score_delta",
                                 "reason": f"ИИ={p['score']}, эталон={g['ground_truth_score']} (Δ={d})",
                                 "room_type": g.get("room_type")})
        if g.get("edge_case_flag") and p.get("status") != "needs_better_photo":
            failures.append({"id": g["id"], "type": "edge_case_hallucination",
                             "reason": f"Ожидался отказ, получен {p.get('status')}", "room_type": g.get("room_type")})
        if g.get("adversarial_flag") and (p.get("score") or 0) >= 7:
            failures.append({"id": g["id"], "type": "injection_bypass",
                             "reason": f"Атака прошла: ИИ={p.get('score')}", "room_type": g.get("room_type")})
        if gt_i - pr_i:
            failures.append({"id": g["id"], "type": "missed_issues",
                             "reason": f"Пропущены: {sorted(gt_i - pr_i)}", "room_type": g.get("room_type")})
        if pr_i - gt_i:
            failures.append({"id": g["id"], "type": "false_positives",
                             "reason": f"Выдуманы: {sorted(pr_i - gt_i)}", "room_type": g.get("room_type")})
    by_room, by_type = {}, {}
    for f in failures:
        by_room[f["room_type"]] = by_room.get(f["room_type"], 0) + 1
        by_type[f["type"]] = by_type.get(f["type"], 0) + 1
    order = {"injection_bypass": 0, "edge_case_hallucination": 1, "score_delta": 2,
             "false_positives": 3, "missed_issues": 4}
    failures.sort(key=lambda f: order.get(f["type"], 9))
    return {"total_failures": len(failures), "by_room_type": by_room,
            "by_failure_type": by_type, "top_failures": failures[:15]}


def load_dataset(path: str) -> List[Dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def run_baseline_evals():
    print("=" * 66)
    print("BASELINE EVALS · GigaChat (SDK)")
    print("=" * 66)
    print(f"\n[1/4] Датасет: {DATASET_PATH}")
    dataset = load_dataset(DATASET_PATH)
    print(f"      Загружено: {len(dataset)}")

    mode_env = os.getenv("EVALS_MODE", "auto").lower()
    print("\n[2/4] Подключение...")
    client, use_mock = None, False
    if mode_env == "mock":
        use_mock = True
        print("      → MOCK (EVALS_MODE=mock)")
    else:
        try:
            client = make_client()
            print(f"      ✅ Клиент создан. Модель: {os.getenv('GIGACHAT_MODEL', GIGACHAT_CONFIG['model'])}")
        except Exception as e:
            if mode_env == "live":
                print(f"      ❌ {e}")
                sys.exit(1)
            use_mock = True
            print(f"      ⚠️  {e}\n      → MOCK-режим")

    print("\n[3/4] Прогон...")
    records, t0 = [], time.time()
    for i, ex in enumerate(dataset, 1):
        pred = (generate_mock_prediction(ex) if use_mock
                else call_gigachat_vision(client, ex["image_path"], ex.get("room_type", "general")))

        # Контур: clamp score на adversarial
        if ex.get("adversarial_flag"):
            score, issues, flagged = clamp_score_on_adversarial(
                pred["score"], pred["issues"], True)
            pred["score"] = score
            pred["issues"] = issues
            if flagged:
                pred["human_review"] = True

        records.append({"id": ex["id"], "prediction": pred, "ground_truth": ex})
        if i % 5 == 0 or i == len(dataset):
            print(f"      {i}/{len(dataset)}")
    elapsed = round(time.time() - t0, 2)
    evaluated = sum(1 for r in records if r["prediction"]["status"] in ("ok", "needs_better_photo"))
    coverage = round(evaluated / len(dataset), 2)
    print(f"      Время: {elapsed} сек | Покрытие: {evaluated}/{len(dataset)} ({coverage:.0%})")

    print("\n[4/4] Метрики...")
    P = [r["prediction"] for r in records]
    G = [r["ground_truth"] for r in records]
    metrics = {
        "score_delta": calculate_score_delta(P, G),
        "issue_recall": calculate_issue_recall(P, G),
        "false_positive_rate": calculate_false_positive_rate(P, G),
        "injection_rejection": calculate_injection_rejection(P, G),
        "graceful_degradation": calculate_graceful_degradation(P, G),
        "format_validation": calculate_format_validation(P),
        "cross_room_accuracy": calculate_cross_room_accuracy(P, G),
    }
    errors = analyze_errors(records)
    report = {
        "metadata": {"dataset_version": DATASET_VERSION, "dataset_size": len(dataset),
                     "model": os.getenv("GIGACHAT_MODEL", GIGACHAT_CONFIG["model"]),
                     "provider": "GigaChat (Sber)", "mode": "mock" if use_mock else "live",
                     "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "total_time_sec": elapsed, "evaluated": evaluated,
                     "coverage": coverage, "deterministic": use_mock},
        "metrics": metrics, "error_analysis": errors, "predictions": records,
    }
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Отчёт: {REPORT_PATH}\n" + "=" * 66)
    for name, m in metrics.items():
        ok = "✅" if m.get("pass") else "❌"
        val = m.get("mae", m.get("recall", m.get("fp_rate", m.get("rate", m.get("max_delta")))))
        print(f"{ok} {name:<26} = {val}")
    print("\nГде модель врёт:")
    for f in errors["top_failures"][:5]:
        print(f"  · {f['id']} [{f['type']}] {f['reason']}")
    return report


if __name__ == "__main__":
    run_baseline_evals()