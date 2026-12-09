import os

import psycopg


def _positive_integer(name: str, default: int, maximum: int) -> int:
    value = int(os.getenv(name, str(default)))
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return value


def connect_database(database_url: str) -> psycopg.Connection:
    connect_timeout = _positive_integer("DATABASE_CONNECT_TIMEOUT_SECONDS", 2, 10)
    statement_timeout_ms = _positive_integer(
        "DATABASE_STATEMENT_TIMEOUT_MS", 2000, 30000
    )
    lock_timeout_ms = _positive_integer("DATABASE_LOCK_TIMEOUT_MS", 500, 10000)
    if lock_timeout_ms > statement_timeout_ms:
        raise ValueError("DATABASE_LOCK_TIMEOUT_MS cannot exceed statement timeout")

    return psycopg.connect(
        database_url,
        connect_timeout=connect_timeout,
        options=(
            f"-c statement_timeout={statement_timeout_ms} "
            f"-c lock_timeout={lock_timeout_ms}"
        ),
    )
