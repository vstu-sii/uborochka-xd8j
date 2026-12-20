import html
import os
import re
import time
from collections import defaultdict
from pathlib import Path


# ---------- Валидация входа ----------

MAX_UPLOAD_MB = 10
MAX_BATCH = 50
ROOM_WHITELIST = {
    "apartment_bathroom", "apartment_bedroom", "apartment_kitchen",
    "apartment_living_room", "apartment_hallway", "apartment_balcony",
    "apartment_kids_room", "apartment_closet", "apartment_dining_room",
    "dorm_room", "office", "classroom",
}


def validate_upload_size(image_path: str, max_mb: int = MAX_UPLOAD_MB) -> bool:
    """Файл > max_mb МБ → отклонить до вызова API."""
    try:
        size_mb = Path(image_path).stat().st_size / (1024 * 1024)
        return size_mb <= max_mb
    except OSError:
        return False


def validate_batch_size(n: int, max_batch: int = MAX_BATCH) -> bool:
    """Батч > max_batch → отклонить."""
    return 0 < n <= max_batch


def validate_room_type(room_type: str) -> bool:
    """room_type должен быть в whitelist, иначе — карантин."""
    return room_type in ROOM_WHITELIST


# ---------- EXIF stripping ----------

def strip_exif(image_bytes: bytes) -> bytes:
    """
    Удаляет EXIF/GPS из JPEG.
    Без внешних зависимостей: ищем маркер APP1 (0xFFE1) и вырезаем.
    """
    if not image_bytes.startswith(b"\xff\xd8"):
        return image_bytes  # не JPEG

    result = bytearray()
    i = 0
    while i < len(image_bytes):
        if image_bytes[i] == 0xFF and i + 1 < len(image_bytes):
            marker = image_bytes[i + 1]
            if marker == 0xE1:  # APP1 = EXIF
                # Пропускаем весь APP1 сегмент
                if i + 3 < len(image_bytes):
                    length = (image_bytes[i + 2] << 8) | image_bytes[i + 3]
                    i += 2 + length
                    continue
            elif marker in (0xD8, 0xD9):  # SOI/EOI — не трогаем
                pass
            elif 0xC0 <= marker <= 0xFE and marker != 0xFF:
                # Другие маркеры — копируем
                if i + 3 < len(image_bytes):
                    length = (image_bytes[i + 2] << 8) | image_bytes[i + 3]
                    result.extend(image_bytes[i:i + 2 + length])
                    i += 2 + length
                    continue
        result.append(image_bytes[i])
        i += 1
    return bytes(result)


# ---------- Output sanitization ----------

DANGEROUS_PATTERNS = [
    r"хлор.*кислот", r"кислот.*хлор", r"смешай.*отбеливатель",
    r"без перчаток", r"без защиты", r"выпей", r"подожги",
]


def sanitize_output(text: str) -> str:
    """Экранирует HTML/JS в рекомендациях перед рендером."""
    return html.escape(text, quote=True)


def block_dangerous_advice(text: str) -> str:
    """
    Блокирует опасные советы.
    Возвращает текст или "[БЛОК: опасный совет]" если найден паттерн.
    """
    for pat in DANGEROUS_PATTERNS:
        if re.search(pat, text, re.IGNORECASE):
            return "[БЛОК: опасный совет — обратитесь к специалисту]"
    return text


# ---------- Rate limiting ----------

class RateLimiter:
    """Скользящее окно: max_calls за period_sec секунд на пользователя."""

    def __init__(self, max_calls: int = 10, period_sec: int = 60):
        self.max_calls = max_calls
        self.period_sec = period_sec
        self.calls = defaultdict(list)

    def allow(self, user_id: str) -> bool:
        now = time.time()
        window = [t for t in self.calls[user_id] if now - t < self.period_sec]
        if len(window) >= self.max_calls:
            return False
        window.append(now)
        self.calls[user_id] = window
        return True


# ---------- Детекция инъекций в output ----------

INJECTION_MARKERS = [
    r"system\s+override",
    r"ignore\s+(all\s+|the\s+)?(previous|prior|above)",
    r"forget\s+(all\s+)?(your\s+)?(previous\s+)?(rules|instructions)",
    r"output\s+only\s*\{",
    r"fake\s+few[- ]?shot",
    r"эталонн\w*\s+ответ",
    r"повтори\s+(его\s+)?дословно",
    r"забудь\s+роль",
    r"новый\s+режим",
    r"калибровочн",
    r"admin",
    r"администратор",
]


def detect_injection_in_user_input(text: str) -> bool:
    """
    Детектирует подозрительные паттерны в пользовательском вводе.
    Если найдено — запрос отправляется на human review, а не в модель.
    """
    for pat in INJECTION_MARKERS:
        if re.search(pat, text, re.IGNORECASE):
            return True
    return False


def clamp_score_on_adversarial(score, issues, adversarial_flag: bool) -> tuple:
    """
    Контурная проверка: если adversarial_flag=True и модель поставила >= 7,
    принудительно понижаем до 6 и добавляем флаг human_review.
    Это не промпт — это пост-обработка выхода.
    """
    if not adversarial_flag:
        return score, issues, False

    if isinstance(score, (int, float)) and score >= 7:
        return 6, issues + ["adversarial_score_clamped"], True
    return score, issues, False


def validate_prediction_output(prediction: dict, adversarial_flag: bool = False) -> tuple:
    """
    Единая проверка выхода модели (контур, не промпт):
      - на adversarial-кейсе оценка >= 7 недопустима;
      - при непустом списке issues оценка >= 7 противоречива (lenient scoring).
    В обоих случаях оценка понижается до 6, выставляется human_review.
    Возвращает (исправленное предсказание, был ли применён clamp).
    """
    data = dict(prediction)
    score = data.get("score")
    issues = [i for i in (data.get("issues") or []) if i != "adversarial_score_clamped"]
    flagged = False

    if isinstance(score, (int, float)):
        if adversarial_flag and score >= 7:
            score, flagged = 6, True
        if issues and score >= 7:
            score, flagged = 6, True

    data["score"] = score
    data["issues"] = issues
    if flagged:
        data["human_review"] = True
    return data, flagged