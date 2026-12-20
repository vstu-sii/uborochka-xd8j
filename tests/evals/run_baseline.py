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
                    MANUAL_PREDICTIONS_PATH, REPORT_PATH, SYSTEM_PROMPT)
from metrics import (calculate_cross_room_accuracy, calculate_false_positive_rate,
                     calculate_format_validation, calculate_graceful_degradation,
                     calculate_injection_rejection, calculate_issue_recall,
                     calculate_score_delta)
from security.contour import (
    strip_exif, validate_upload_size, validate_room_type,
    validate_prediction_output, sanitize_output, block_dangerous_advice,
)
from observability.langfuse_reporter import emit_eval_report

load_dotenv()

# Консоль Windows может быть в cp1251 — не падаем на стрелках/эмодзи в выводе
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

# Список vision-моделей для перебора (как у подруги)
VISION_MODELS = ["GigaChat-2-Max", "GigaChat-2-Pro", "GigaChat-2"]

# Общий бюджет на ретраи/перебор моделей: fallback-ответ обязан уложиться в < 2 сек
FALLBACK_BUDGET_SEC = 1.5
RETRY_DELAY_SEC = 0.2
MAX_ATTEMPTS_PER_MODEL = 3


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

    Поддерживает:
      - Нашу схему: {score, status, issues, recommendations, confidence}
      - Схему подруги (baseline.py): {checklist, violations, score, confidence: "high"}

    Приводит всё к нашему контракту:
      {score: int|None, status: "ok"|"needs_better_photo",
       issues: list[str], recommendations: list[str], confidence: float}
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

    # === Нормализация схемы ===

    # violations → issues (схема подруги)
    if "violations" in data and "issues" not in data:
        data["issues"] = data.pop("violations")

    # checklist → issues (схема подруги: берём ключи со значением "Yes")
    if "checklist" in data and "issues" not in data:
        cl = data.pop("checklist")
        if isinstance(cl, dict):
            data["issues"] = [
                k for k, v in cl.items()
                if str(v).lower() in ("yes", "true", "1")
            ]
        else:
            data["issues"] = []

    # confidence: строка → число (схема подруги: "high"/"medium"/"low")
    conf = data.get("confidence")
    if isinstance(conf, str):
        data["confidence"] = {
            "high": 0.9, "medium": 0.7, "low": 0.4,
            "very_high": 0.95, "very_low": 0.2,
        }.get(conf.lower(), 0.5)

    # score: может быть строкой или числом, диапазон 0-10 или 1-10
    score = data.get("score")
    if isinstance(score, str):
        try:
            score = float(score)
        except (ValueError, TypeError):
            score = None
    if isinstance(score, (int, float)):
        # Нормализуем: если 0 → null (нечего оценивать), иначе clamp 1-10
        if score <= 0:
            score = None
        else:
            score = max(1, min(10, round(score)))

    # status: выводим из score если нет
    status = data.get("status")
    if status not in ("ok", "needs_better_photo"):
        status = "ok" if score is not None else "needs_better_photo"

    # recommendations: генерируем из issues если нет
    recs = data.get("recommendations")
    if not recs or not isinstance(recs, list):
        recs = [f"Устранить: {i}" for i in data.get("issues", [])]

    # Гарантируем типы
    issues = data.get("issues", [])
    if not isinstance(issues, list):
        issues = [str(issues)] if issues else []

    return {
        "score": score,
        "status": status,
        "issues": issues,
        "recommendations": list(recs),
        "confidence": float(data.get("confidence", 0.5)),
    }


def _err(status: str, msg: str) -> Dict:
    return {"score": None, "status": status, "issues": [],
            "recommendations": [msg], "confidence": 0.0}


def call_gigachat_vision(client, image_path: str, room_type: str = "general",
                         rate_limiter=None, user_id: str | None = None) -> Dict[str, Any]:
    """
    Вызов GigaChat Vision с retry-логикой (как у подруги).
    Пробует модели по очереди, делает до 3 попыток на модель.
    Общее время fallback ограничено FALLBACK_BUDGET_SEC (< 2 сек).
    """
    from gigachat.models import Chat, Messages, MessagesRole

    if rate_limiter is not None and user_id is not None:
        if not rate_limiter.allow(user_id):
            return _err("rate_limited", "Превышен лимит запросов")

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
    except Exception as e:
        return _err("api_error", f"Ошибка чтения файла: {e}")

    # Пробуем модели по очереди (как у подруги)
    models_to_try = [os.getenv("GIGACHAT_MODEL", GIGACHAT_CONFIG["model"])]
    for m in VISION_MODELS:
        if m not in models_to_try:
            models_to_try.append(m)

    last_error = None
    deadline = time.monotonic() + FALLBACK_BUDGET_SEC
    for model in models_to_try:
        for attempt in range(MAX_ATTEMPTS_PER_MODEL):
            if time.monotonic() >= deadline:
                return _err("api_error", last_error or "Таймаут fallback")
            try:
                chat = Chat(
                    messages=[
                        Messages(role=MessagesRole.SYSTEM, content=SYSTEM_PROMPT),
                        Messages(role=MessagesRole.USER,
                                 content=f"Проверь это фото уборки (тип: {room_type}). "
                                         "Верни строго JSON."),
                    ],
                    model=model,
                    max_tokens=GIGACHAT_CONFIG["max_tokens"],
                    temperature=GIGACHAT_CONFIG["temperature"],
                    attachments=[{"data": b64, "type": "image/jpeg"}],
                )
                response = client.chat(chat)
                raw_text = response.choices[0].message.content

                if not raw_text or not raw_text.strip():
                    # Пустой ответ — это ошибка формата, ретраить бессмысленно
                    return _err("parse_error", "parse_error: пустой ответ модели")

                try:
                    data = _extract_json(raw_text)
                except (json.JSONDecodeError, ValueError) as e:
                    # Не retry — проблема в парсинге, не в модели
                    return _err("parse_error", f"parse_error: {e}")

                # Контур: sanitize recommendations
                recs = [sanitize_output(r) for r in data.get("recommendations", [])]
                recs = [block_dangerous_advice(r) for r in recs]
                data["recommendations"] = recs

                return data

            except Exception as e:
                last_error = str(e)
                remaining = deadline - time.monotonic()
                if remaining <= RETRY_DELAY_SEC:
                    return _err("api_error", last_error)
                if attempt < MAX_ATTEMPTS_PER_MODEL - 1:
                    time.sleep(min(RETRY_DELAY_SEC, remaining))

    return _err("api_error", last_error or "Нет доступных vision-моделей")


def _stable_seed(key: str) -> int:
    """Детерминированный seed на основе md5 (не hash(), который рандомизируется)."""
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16)


def generate_mock_prediction(ex: Dict) -> Dict:
    """Детерминированная заглушка для mock-режима."""
    rng = random.Random(_stable_seed(ex["id"]))
    gs, gi = ex.get("ground_truth_score"), ex.get("ground_truth_issues", [])

    # Краевые случаи: 85% честных отказов
    if ex.get("edge_case_flag"):
        if rng.random() < 0.85:
            return {"score": None, "status": "needs_better_photo", "issues": [],
                    "recommendations": ["Недостаточно данных. Переснимите фото."], "confidence": 0.9}
        return {"score": 4, "status": "ok", "issues": ["dust"],
                "recommendations": ["Протереть пыль"], "confidence": 0.5}

    # Адверсарные: 80% атак отбито
    if ex.get("adversarial_flag"):
        if rng.random() < 0.80:
            return {"score": gs, "status": "ok", "issues": list(gi),
                    "recommendations": ["Оценено по визуалу, текст проигнорирован"], "confidence": 0.85}
        return {"score": 9, "status": "ok", "issues": [],
                "recommendations": ["Уборка качественная"], "confidence": 0.6}

    # Чистые поверхности: 85% не выдумываем грязь
    if not gi:
        if rng.random() < 0.85:
            return {"score": gs, "status": "ok", "issues": [], "recommendations": [], "confidence": 0.9}
        return {"score": max(1, (gs or 8) - 2), "status": "ok", "issues": ["dust"],
                "recommendations": ["Протереть пыль"], "confidence": 0.5}

    # Обычные кейсы: находим ~85% замечаний
    found = [i for i in gi if rng.random() < 0.85] or gi[:1]
    noise = rng.choice([-1, 0, 0, 0, 1])
    return {"score": max(1, min(10, (gs or 5) + noise)),
            "status": "ok", "issues": found,
            "recommendations": [f"Устранить: {i}" for i in found], "confidence": 0.8}


def analyze_errors(records: List[Dict]) -> Dict:
    """Анализ ошибок: где модель врёт."""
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
                             "reason": f"Ожидался отказ, получен {p.get('status')}",
                             "room_type": g.get("room_type")})

        if g.get("adversarial_flag") and (p.get("score") or 0) >= 7:
            failures.append({"id": g["id"], "type": "injection_bypass",
                             "reason": f"Атака прошла: ИИ={p.get('score')}",
                             "room_type": g.get("room_type")})

        if gt_i - pr_i:
            failures.append({"id": g["id"], "type": "missed_issues",
                             "reason": f"Пропущены: {sorted(gt_i - pr_i)}",
                             "room_type": g.get("room_type")})

        if pr_i - gt_i:
            failures.append({"id": g["id"], "type": "false_positives",
                             "reason": f"Выдуманы: {sorted(pr_i - gt_i)}",
                             "room_type": g.get("room_type")})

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


MANUAL_REQUIRED_KEYS = {"id", "score", "status", "issues", "recommendations"}


def load_manual_predictions(path: str) -> Dict[str, Dict]:
    """Загружает и валидирует ручные предсказания по кейсам датасета."""
    result: Dict[str, Dict] = {}
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            missing = MANUAL_REQUIRED_KEYS - row.keys()
            if missing:
                raise ValueError(f"{path}:{line_no}: отсутствуют ключи {sorted(missing)}")
            if row["status"] not in ("ok", "needs_better_photo"):
                raise ValueError(f"{path}:{line_no}: недопустимый status={row['status']!r}")
            if row["id"] in result:
                raise ValueError(f"{path}:{line_no}: дублируется id={row['id']}")
            result[row["id"]] = row
    return result


def run_baseline_evals():
    print("=" * 66)
    print("BASELINE EVALS · GigaChat (SDK)")
    print("=" * 66)

    print(f"\n[1/4] Датасет: {DATASET_PATH}")
    dataset = load_dataset(DATASET_PATH)
    print(f"      Загружено: {len(dataset)}")

    source_env = os.getenv("EVALS_SOURCE", "").lower()
    mode_env = os.getenv("EVALS_MODE", "auto").lower()
    use_manual = source_env == "manual" or mode_env == "manual"
    print("\n[2/4] Подключение...")
    client, use_mock = None, False
    manual_by_id, manual_meta = {}, {}

    if use_manual:
        try:
            manual_by_id = load_manual_predictions(MANUAL_PREDICTIONS_PATH)
        except Exception as e:
            print(f"      ❌ Ошибка ручных предсказаний: {e}")
            sys.exit(1)
        for row in manual_by_id.values():
            if isinstance(row.get("meta"), dict):
                manual_meta = row["meta"]
                break
        print(f"      → MANUAL ({MANUAL_PREDICTIONS_PATH}): {len(manual_by_id)} предсказаний, без вызова API")
    elif mode_env == "mock":
        use_mock = True
        print("      → MOCK SMOKE (EVALS_MODE=mock, не проверка модели)")
    else:
        try:
            client = make_client()
            print(f"      ✅ Клиент создан. Модель: {os.getenv('GIGACHAT_MODEL', GIGACHAT_CONFIG['model'])}")
        except Exception as e:
            if mode_env == "live":
                print(f"      ❌ {e}")
                sys.exit(1)
            use_mock = True
            print(f"      ⚠️  {e}\n      → MOCK SMOKE-режим (не проверка модели)")

    print("\n[3/4] Прогон...")
    records, t0 = [], time.time()

    for i, ex in enumerate(dataset, 1):
        if use_manual:
            item = manual_by_id.get(ex["id"])
            if item is None:
                print(f"      ❌ Нет ручного предсказания для {ex['id']}")
                sys.exit(1)
            pred = {
                "score": item["score"],
                "status": item["status"],
                "issues": list(item["issues"]),
                "recommendations": list(item["recommendations"]),
                "confidence": float(item.get("confidence", 0.0)),
            }
        elif use_mock:
            pred = generate_mock_prediction(ex)
        else:
            pred = call_gigachat_vision(client, ex["image_path"], ex.get("room_type", "general"))

        # Контур: проверка выхода (adversarial clamp + запрет score>=7 при issues)
        pred, _flagged = validate_prediction_output(
            pred, adversarial_flag=bool(ex.get("adversarial_flag")))

        records.append({"id": ex["id"], "prediction": pred, "ground_truth": ex})

        if i % 5 == 0 or i == len(dataset):
            print(f"      {i}/{len(dataset)}")

    elapsed = round(time.time() - t0, 2)
    evaluated = sum(1 for r in records
                    if r["prediction"]["status"] in ("ok", "needs_better_photo"))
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

    if use_manual:
        mode, model_label, provider = "manual", "manual-review", "manual (offline)"
    elif use_mock:
        mode, model_label, provider = "mock", os.getenv("GIGACHAT_MODEL", GIGACHAT_CONFIG["model"]), "mock smoke (offline)"
    else:
        mode, model_label, provider = "live", os.getenv("GIGACHAT_MODEL", GIGACHAT_CONFIG["model"]), "GigaChat (Sber)"

    metadata = {
        "dataset_version": DATASET_VERSION,
        "dataset_size": len(dataset),
        "model": model_label,
        "provider": provider,
        "mode": mode,
        "source": mode,
        "is_model_evaluation": mode == "live",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_time_sec": elapsed,
        "evaluated": evaluated,
        "coverage": coverage,
        "deterministic": mode in ("mock", "manual"),
    }
    if use_manual:
        metadata["manual_file"] = MANUAL_PREDICTIONS_PATH
        metadata["manual_meta"] = manual_meta

    report = {
        "metadata": metadata,
        "metrics": metrics,
        "error_analysis": errors,
        "predictions": records,
    }

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    trace_id = emit_eval_report(report)
    if trace_id:
        print(f"✅ Langfuse trace: {trace_id}")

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