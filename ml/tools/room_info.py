"""
Инструмент модели: получение информации о номере.

Контракт:
  Вход:  room_id (str) — идентификатор номера
  Выход: dict с полями:
         - room_type (str): bedroom/bathroom/general
         - floor (int): этаж
         - last_cleaned_at (str): ISO-время последней уборки
         - maid_id (str): ID горничной
         - expected_checklist (list): ожидаемые пункты проверки
  Ошибки:
         - {"error": "NOT_FOUND"} — номер не найден
         - {"error": "UNAUTHORIZED"} — нет прав доступа
         - {"error": "TIMEOUT"} — инструмент не ответил за 5 секунд

Права: только чтение. Проверка авторизации — в коде, не в промпте.
Таймаут: 5 секунд (имитация запроса к БД).
"""

import time
import threading
from typing import Dict, Any, Optional


# Имитация базы данных номеров
ROOMS_DB = {
    "room-101": {
        "room_type": "bedroom",
        "floor": 1,
        "last_cleaned_at": "2026-12-10T08:30:00",
        "maid_id": "maid-001",
        "expected_checklist": ["trash", "stains", "bed_made"],
    },
    "room-202": {
        "room_type": "bathroom",
        "floor": 2,
        "last_cleaned_at": "2026-12-10T09:15:00",
        "maid_id": "maid-002",
        "expected_checklist": ["trash", "stains", "bathroom_clean"],
    },
    "room-303": {
        "room_type": "general",
        "floor": 3,
        "last_cleaned_at": "2026-12-10T10:00:00",
        "maid_id": "maid-003",
        "expected_checklist": ["trash", "stains", "bed_made", "bathroom_clean"],
    },
}

TOOL_TIMEOUT_SECONDS = 5


def _fetch_room_info(room_id: str) -> Optional[Dict[str, Any]]:
    """Имитация запроса к БД (с задержкой)."""
    time.sleep(0.1)  # имитация задержки БД
    return ROOMS_DB.get(room_id)


def get_room_info(room_id: str, authorized: bool = True) -> Dict[str, Any]:
    """
    Получить информацию о номере.

    Args:
        room_id: идентификатор номера (например, "room-101")
        authorized: флаг авторизации (проверка прав в коде)

    Returns:
        dict с информацией о номере или dict с ошибкой

    Raises:
        Не вызывает исключений — все ошибки возвращаются как dict.
    """
    # Проверка прав в коде (не в промпте!)
    if not authorized:
        return {"error": "UNAUTHORIZED", "message": "Нет прав доступа к информации о номере"}

    # Вызов с таймаутом
    result_container = {"value": None, "error": None}

    def worker():
        try:
            result_container["value"] = _fetch_room_info(room_id)
        except Exception as e:
            result_container["error"] = str(e)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=TOOL_TIMEOUT_SECONDS)

    if thread.is_alive():
        return {"error": "TIMEOUT", "message": f"Инструмент не ответил за {TOOL_TIMEOUT_SECONDS} секунд"}

    if result_container["error"]:
        return {"error": "INTERNAL", "message": result_container["error"]}

    if result_container["value"] is None:
        return {"error": "NOT_FOUND", "message": f"Номер {room_id} не найден"}

    return result_container["value"]


# Описание контракта для модели (передается в промпт)
TOOL_DESCRIPTION = """
Доступный инструмент: get_room_info
Назначение: получить информацию о номере из базы данных.
Параметры:
  - room_id (string, обязательный): идентификатор номера, например "room-101"
  - authorized (boolean, необязательный, по умолчанию true): флаг авторизации
Возвращает: JSON с полями room_type, floor, last_cleaned_at, maid_id, expected_checklist
Или ошибку: {"error": "NOT_FOUND"|"UNAUTHORIZED"|"TIMEOUT"}
"""


if __name__ == "__main__":
    # Демонстрация работы инструмента
    print("=== Демонстрация инструмента get_room_info ===\n")

    print("1. Успешный запрос (room-101):")
    result = get_room_info("room-101")
    print(f"   Результат: {result}\n")

    print("2. Номер не найден (room-999):")
    result = get_room_info("room-999")
    print(f"   Результат: {result}\n")

    print("3. Нет прав доступа:")
    result = get_room_info("room-101", authorized=False)
    print(f"   Результат: {result}\n")

    print("4. Описание инструмента для модели:")
    print(TOOL_DESCRIPTION)