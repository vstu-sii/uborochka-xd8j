"""Seed or reset isolated Lab 6 demo data and create synthetic test photos."""

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import psycopg
from PIL import Image, ImageDraw, ImageFilter

DEMO_DATABASE = "uborochka_demo"
DEMO_USER = "uborochka_demo"
DEMO_PASSWORD = "demo_only"
DEMO_PORT = 55432
DEMO_PREFIX = "demo-lab6:"
PHOTO_DIR = Path(__file__).resolve().parent / "photos"

DEMO_USERS = (
    {
        "external_id": f"{DEMO_PREFIX}anna",
        "username": "anna_demo",
        "full_name": "Анна — старшая смены",
    },
    {
        "external_id": f"{DEMO_PREFIX}igor",
        "username": "igor_demo",
        "full_name": "Игорь — сотрудник уборки",
    },
)

DEMO_ASSESSMENTS = (
    {
        "external_id": f"{DEMO_PREFIX}anna",
        "room_id": "номер-204",
        "image_name": "room-ready.png",
        "score": 9,
        "confidence": "high",
        "model_used": "baseline-heuristic-v1",
        "days_ago": 1,
        "recommendations": (
            "Проверить пространство под кроватью.",
            "Протереть верхнюю поверхность тумбы.",
        ),
    },
    {
        "external_id": f"{DEMO_PREFIX}igor",
        "room_id": "номер-118",
        "image_name": "room-needs-attention.png",
        "score": 5,
        "confidence": "medium",
        "model_used": "baseline-heuristic-v1",
        "days_ago": 0,
        "recommendations": (
            "Убрать полотенце с пола.",
            "Повторно проверить чистоту пола у кровати.",
        ),
    },
)


def validate_database_url(database_url: str) -> None:
    """Only allow the named demo database on a local loopback address."""
    parsed = urlsplit(database_url)
    hostname = (parsed.hostname or "").lower()
    database = unquote(parsed.path.lstrip("/"))
    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")

    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.port != DEMO_PORT
        or database != DEMO_DATABASE
        or username != DEMO_USER
        or password != DEMO_PASSWORD
        or parsed.query
        or parsed.fragment
        or os.getenv("APP_ENV", "").lower() == "production"
    ):
        raise ValueError(
            "Seed защищён: разрешена только локальная БД "
            f"{DEMO_DATABASE} пользователем {DEMO_USER}."
        )


def create_synthetic_photos(output_dir: Path = PHOTO_DIR) -> list[Path]:
    """Render two clearly synthetic room illustrations as API test images."""
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = [
        output_dir / "room-ready.png",
        output_dir / "room-needs-attention.png",
    ]

    for path, cluttered in zip(paths, (False, True), strict=True):
        image = _draw_room(cluttered=cluttered)
        image.save(path, format="PNG", optimize=True)

    return paths


def _draw_room(*, cluttered: bool) -> Image.Image:
    width, height = 640, 480
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for y in range(height):
        if y < 300:
            blend = y / 300
            start = (205, 218, 215)
            end = (238, 226, 204)
            color = tuple(int(a + (b - a) * blend) for a, b in zip(start, end))
        else:
            blend = (y - 300) / 180
            start = (155, 125, 94)
            end = (191, 157, 117)
            color = tuple(int(a + (b - a) * blend) for a, b in zip(start, end))
        for x in range(width):
            pixels[x, y] = color

    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 286, width, 302), fill=(242, 235, 219))
    draw.rectangle((62, 54, 222, 205), fill=(116, 150, 158))
    draw.rectangle((72, 64, 212, 195), fill=(185, 211, 210))
    draw.line((142, 64, 142, 195), fill=(244, 241, 228), width=7)
    draw.line((72, 128, 212, 128), fill=(244, 241, 228), width=7)

    draw.polygon(((243, 311), (535, 311), (604, 412), (182, 412)), fill=(96, 123, 123))
    draw.polygon(((253, 318), (525, 318), (578, 400), (205, 400)), fill=(177, 190, 174))
    draw.rectangle((410, 241, 520, 285), fill=(110, 82, 61))
    draw.rectangle((419, 248, 512, 281), fill=(148, 112, 80))
    draw.ellipse((432, 222, 485, 260), fill=(244, 222, 169))
    draw.rectangle((455, 205, 463, 238), fill=(119, 96, 74))
    draw.ellipse((443, 196, 475, 215), fill=(224, 193, 139))

    draw.polygon(((228, 230), (500, 230), (557, 310), (184, 310)), fill=(115, 82, 64))
    draw.polygon(((205, 219), (498, 219), (546, 286), (179, 286)), fill=(246, 241, 228))
    draw.polygon(((205, 219), (310, 219), (324, 254), (191, 254)), fill=(229, 224, 212))
    draw.polygon(((333, 219), (498, 219), (522, 257), (326, 257)), fill=(235, 230, 219))
    draw.polygon(((180, 277), (543, 277), (550, 292), (183, 292)), fill=(184, 194, 183))
    draw.line((186, 295, 182, 337), fill=(91, 67, 55), width=10)
    draw.line((535, 294, 554, 337), fill=(91, 67, 55), width=10)

    if cluttered:
        draw.polygon(
            ((114, 343), (173, 337), (191, 360), (161, 374), (126, 367)),
            fill=(83, 107, 145),
        )
        draw.polygon(
            ((435, 351), (479, 342), (494, 370), (471, 384), (438, 374)),
            fill=(214, 208, 190),
        )
        draw.ellipse((283, 342, 291, 350), fill=(91, 69, 49))
        draw.ellipse((304, 355, 313, 364), fill=(91, 69, 49))

    return image.filter(ImageFilter.GaussianBlur(radius=0.25))


def seed_database(database_url: str) -> int:
    """Idempotently replace only records in the dedicated Lab 6 namespace."""
    validate_database_url(database_url)
    create_synthetic_photos()

    with psycopg.connect(database_url) as connection:
        _delete_demo_records(connection)

        user_ids = {}
        for user in DEMO_USERS:
            user_id = connection.execute(
                """
                INSERT INTO users (external_id, username, full_name)
                VALUES (%s, %s, %s)
                RETURNING id
                """,
                (user["external_id"], user["username"], user["full_name"]),
            ).fetchone()[0]
            user_ids[user["external_id"]] = user_id

        for assessment in DEMO_ASSESSMENTS:
            scored_at = datetime.now(timezone.utc) - timedelta(
                days=assessment["days_ago"]
            )
            assessment_id = connection.execute(
                """
                INSERT INTO assessments (
                    user_id, room_id, maid_id, image_name, score, status,
                    confidence, model_used, is_demo, created_at, scored_at
                )
                VALUES (%s, %s, %s, %s, %s, 'scored', %s, %s, true, %s, %s)
                RETURNING id
                """,
                (
                    user_ids[assessment["external_id"]],
                    assessment["room_id"],
                    assessment["external_id"],
                    assessment["image_name"],
                    assessment["score"],
                    assessment["confidence"],
                    assessment["model_used"],
                    scored_at,
                    scored_at,
                ),
            ).fetchone()[0]
            connection.cursor().executemany(
                """
                INSERT INTO recommendations (assessment_id, text, position)
                VALUES (%s, %s, %s)
                """,
                [
                    (assessment_id, text, position)
                    for position, text in enumerate(assessment["recommendations"])
                ],
            )

    return len(DEMO_ASSESSMENTS)


def reset_database(database_url: str) -> int:
    """Delete only the explicitly namespaced demo users and their dependent rows."""
    validate_database_url(database_url)
    with psycopg.connect(database_url) as connection:
        return _delete_demo_records(connection)


def _delete_demo_records(connection: psycopg.Connection) -> int:
    prefix = f"{DEMO_PREFIX}%"
    connection.execute("DELETE FROM daily_usage WHERE user_key LIKE %s", (prefix,))
    connection.execute("DELETE FROM monthly_usage WHERE user_key LIKE %s", (prefix,))
    cursor = connection.execute(
        "DELETE FROM users WHERE external_id LIKE %s",
        (prefix,),
    )
    return cursor.rowcount


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "reset"))
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL"),
        help="Local dedicated demo PostgreSQL URL; otherwise DATABASE_URL is used.",
    )
    args = parser.parse_args()
    if not args.database_url:
        parser.error("Pass --database-url or set DATABASE_URL to the local demo DB.")

    try:
        if args.action == "seed":
            count = seed_database(args.database_url)
            print(f"Seeded {len(DEMO_USERS)} demo users and {count} assessments.")
            print(f"Synthetic API test photos: {PHOTO_DIR}")
        else:
            count = reset_database(args.database_url)
            print(f"Removed {count} demo users and their related records.")
    except (OSError, psycopg.Error, ValueError) as error:
        print(f"Demo seed failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
