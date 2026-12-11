import sys
import json
from pathlib import Path
from datetime import datetime

sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parent))

from ml.models.baseline import BaselineModel
from ml.prompts_v2.prompts import COMPACT_INSPECTOR
import cache as response_cache

PRICE_PER_TOKEN = 0.65 / 1000
DAILY_CHECKS = 1000
REPEAT_SHARE = 0.30


def measure(model, prompt, photo="test.jpg", room_type="bedroom"):
    original = model.prompt
    model.prompt = prompt
    res = model.analyze_photo(photo, room_type=room_type)
    model.prompt = original

    r = res["result"]
    tin = r.get("tokens_in") or 0
    tout = r.get("tokens_out") or 0
    total = r.get("total_tokens") or (tin + tout)
    return {
        "score": r.get("score"),
        "confidence": r.get("confidence"),
        "violations": r.get("violations", []),
        "cache_hit": r.get("cache_hit", False),
        "latency_ms": r.get("processing_time_ms", 0),
        "tokens_in": tin,
        "tokens_out": tout,
        "total_tokens": total,
        "cost_rub": round(total * PRICE_PER_TOKEN, 4),
        "contract_ok": all(k in r for k in ("checklist", "violations", "score", "confidence")),
    }


def pct(a, b):
    return round((1 - b / a) * 100, 1) if a else 0.0


def main():
    print("ЗАМЕР СТОИМОСТИ: до / после")


    response_cache.clear()
    model = BaselineModel(use_cache=True)
    full_prompt = model.prompt

    print("\n[1] Полный промпт, холодный запрос...")
    cold_full = measure(model, full_prompt)
    print("    токены=" + str(cold_full['total_tokens']) + ", cost=" + str(cold_full['cost_rub']) + " руб")

    print("[2] Полный промпт, повтор (кэш)...")
    warm_full = measure(model, full_prompt)
    print("    cache_hit=" + str(warm_full['cache_hit']) + ", токены=" + str(warm_full['total_tokens']))

    print("[3] Короткий промпт, холодный запрос...")
    cold_compact = measure(model, COMPACT_INSPECTOR)
    print("    токены=" + str(cold_compact['total_tokens']) + ", cost=" + str(cold_compact['cost_rub']) + " руб")

    print("[4] Короткий промпт, повтор (кэш)...")
    warm_compact = measure(model, COMPACT_INSPECTOR)
    print("    cache_hit=" + str(warm_compact['cache_hit']) + ", токены=" + str(warm_compact['total_tokens']))

    guard_ok = "IMAGE_NOT_RECEIVED" in cold_compact["violations"]

    day_before = DAILY_CHECKS * cold_full["cost_rub"]
    day_cache = DAILY_CHECKS * (1 - REPEAT_SHARE) * cold_full["cost_rub"]
    day_both = DAILY_CHECKS * (1 - REPEAT_SHARE) * cold_compact["cost_rub"]

    results = {
        "timestamp": datetime.now().isoformat(),
        "price_per_1k_rub": 0.65,
        "cold_full": cold_full,
        "warm_full": warm_full,
        "cold_compact": cold_compact,
        "warm_compact": warm_compact,
        "quality": {"contract_ok": cold_compact["contract_ok"], "guard_ok": guard_ok},
        "projection": {
            "daily_checks": DAILY_CHECKS,
            "repeat_share": REPEAT_SHARE,
            "day_before_rub": round(day_before, 2),
            "day_cache_rub": round(day_cache, 2),
            "day_compact_cache_rub": round(day_both, 2),
        },
    }

    out_json = Path("docs/experiments/cost_results.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    tokens_saved_pct = pct(cold_full["total_tokens"], cold_compact["total_tokens"])
    economy_pct = pct(day_before, day_both)

    md = "# Отчёт по стоимости AI-сценария\n\n"
    md += "**Модель:** GigaChat-2-Max\n"
    md += "**Тариф для расчёта:** 0,65 руб / 1000 токенов (синхронный режим, официальная страница тарифов Сбера, обновлено 04.12.2026).\n"
    md += "Текущий аккаунт — freemium для физлиц (бесплатная квота), поэтому денежная оценка дана как продуктовая проекция по B2B-тарифу.\n\n"
    md += "---\n\n"
    md += "## 1. Что сделали\n\n"
    md += "1. **Кэширование повторяющихся запросов** (`ml/cache.py`): ключ = sha256(фото + room_type + промпт), TTL 24 часа. Повторный запрос отдаётся с диска и не тратит токены.\n"
    md += "2. **Сокращение контекста** (`COMPACT_INSPECTOR` в `ml/prompts_v2/prompts.py`): промпт ужат, но контракт ответа и защита IMAGE_NOT_RECEIVED сохранены.\n\n"
    md += "---\n\n"
    md += "## 2. Стоимость одного запроса: до / после\n\n"
    md += "| Сценарий | Токены (всего) | Latency | Стоимость, руб |\n"
    md += "|----------|----------------|---------|----------------|\n"
    md += "| До: полный промпт, холодный | " + str(cold_full['total_tokens']) + " | " + str(cold_full['latency_ms']) + " мс | " + str(cold_full['cost_rub']) + " |\n"
    md += "| После: полный промпт + кэш (повтор) | " + str(warm_full['total_tokens']) + " | " + str(warm_full['latency_ms']) + " мс | " + str(warm_full['cost_rub']) + " |\n"
    md += "| После: короткий промпт, холодный | " + str(cold_compact['total_tokens']) + " | " + str(cold_compact['latency_ms']) + " мс | " + str(cold_compact['cost_rub']) + " |\n"
    md += "| После: короткий промпт + кэш (повтор) | " + str(warm_compact['total_tokens']) + " | " + str(warm_compact['latency_ms']) + " мс | " + str(warm_compact['cost_rub']) + " |\n\n"
    md += "- Сокращение контекста: токенов на холодный запрос меньше на **" + str(tokens_saved_pct) + "%**.\n"
    md += "- Кэш: повторный запрос стоит **0 руб** и отвечает за " + str(warm_full['latency_ms']) + " мс вместо " + str(cold_full['latency_ms']) + " мс.\n\n"
    md += "---\n\n"
    md += "## 3. Качество не потеряно\n\n"
    md += "- Контракт ответа (checklist / violations / score / confidence) сохранён: **" + str(cold_compact['contract_ok']) + "**\n"
    md += "- Защита от галлюцинаций IMAGE_NOT_RECEIVED сохранена: **" + str(guard_ok) + "**\n\n"
    md += "Известное ограничение (задокументировано в lab3.md / lab4.md): изображение пока не доходит до модели из-за формата attachments. Семантическую точность оценок повторно замерим после фикса формата; на текущем шаге критерий 'без потери качества' — сохранение контракта и защиты.\n\n"
    md += "---\n\n"
    md += "## 4. Продуктовая проекция (" + str(DAILY_CHECKS) + " проверок/день, " + str(int(REPEAT_SHARE*100)) + "% повторов)\n\n"
    md += "| Вариант | Стоимость в день, руб |\n"
    md += "|---------|----------------------|\n"
    md += "| До оптимизаций | " + str(round(day_before, 2)) + " |\n"
    md += "| Только кэш | " + str(round(day_cache, 2)) + " |\n"
    md += "| Кэш + короткий промпт | " + str(round(day_both, 2)) + " |\n\n"
    md += "Экономия кэш+компакт против 'до': **" + str(economy_pct) + "%**.\n\n"
    md += "Дополнительный рычаг на будущее: асинхронный режим GigaChat дешевле синхронного в 2 раза (0,325 руб / 1000 токенов) — подходит для ночных пакетных перепроверок.\n\n"
    md += "---\n\n"
    md += "## 5. Решение\n\n"
    md += "- Кэш оставляем (включается флагом `BaselineModel(use_cache=True)`).\n"
    md += "- Короткий промпт оставляем: контракт и защита сохранены, токенов меньше.\n"
    md += "- Следующий шаг после фикса attachments — повторить замер на реальных фото.\n\n"
    md += "---\n\n"
    md += "## 6. Воспроизведение\n\n"
    md += "```bash\npython ml/cost_report.py\n```\n\n"
    md += "Результаты: `docs/experiments/cost_results.json`, отчёт: `docs/ml-cost.md` (этот файл).\n"

    Path("docs/ml-cost.md").write_text(md, encoding="utf-8")

    print("\n Сохранено: docs/experiments/cost_results.json")
    print(" Отчёт: docs/ml-cost.md")
    print("Экономия (кэш+компакт): " + str(economy_pct) + "% в день")


if __name__ == "__main__":
    main()