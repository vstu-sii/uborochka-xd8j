"""
Кэш ответов модели на диске.
Ключ = sha256(фото + room_type + промпт).
Повторный запрос с теми же данными не тратит токены.
"""

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

CACHE_DIR = Path(__file__).resolve().parent / "cache_store"
CACHE_TTL_SECONDS = 24 * 3600  # сутки


def make_key(photo_path: str, room_type: str, prompt: str) -> str:
    photo_hash = hashlib.sha256(Path(photo_path).read_bytes()).hexdigest()
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    raw = f"{photo_hash}|{room_type}|{prompt_hash}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def get(key: str) -> Optional[Dict[str, Any]]:
    path = CACHE_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if time.time() - entry.get("stored_at", 0) > CACHE_TTL_SECONDS:
        path.unlink(missing_ok=True)
        return None
    return entry.get("value")


def put(key: str, value: Dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{key}.json"
    path.write_text(
        json.dumps({"stored_at": time.time(), "value": value}, ensure_ascii=False),
        encoding="utf-8",
    )


def clear() -> int:
    if not CACHE_DIR.exists():
        return 0
    n = 0
    for p in CACHE_DIR.glob("*.json"):
        p.unlink()
        n += 1
    return n