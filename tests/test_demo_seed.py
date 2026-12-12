import importlib.util
from pathlib import Path

from PIL import Image
import pytest

SEED_SCRIPT = Path(__file__).parents[1] / "scripts" / "demo-seed" / "seed.py"
SPEC = importlib.util.spec_from_file_location("lab6_demo_seed", SEED_SCRIPT)
assert SPEC is not None and SPEC.loader is not None
demo_seed = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo_seed)


def test_seed_refuses_non_demo_or_remote_databases(monkeypatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)

    demo_seed.validate_database_url(
        "postgresql://uborochka_demo:demo_only@127.0.0.1:55432/uborochka_demo"
    )

    for database_url in (
        "postgresql://user:password@db.example.org/uborochka_demo",
        "postgresql://uborochka_demo:demo_only@127.0.0.1:55432/production",
        "postgresql://uborochka_demo:wrong@127.0.0.1:55432/uborochka_demo",
        "postgresql://uborochka_demo:demo_only@127.0.0.1:55433/uborochka_demo",
        "postgresql://uborochka_demo:demo_only@127.0.0.1:55432/uborochka_demo?host=db.example.org",
        "postgresql://uborochka_demo:demo_only@127.0.0.1:55432/uborochka_demo#fragment",
    ):
        with pytest.raises(ValueError, match="разрешена только локальная БД"):
            demo_seed.validate_database_url(database_url)

    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValueError, match="разрешена только локальная БД"):
        demo_seed.validate_database_url(
            "postgresql://uborochka_demo:demo_only@localhost:55432/uborochka_demo"
        )


def test_synthetic_photos_are_valid_pngs(tmp_path) -> None:
    photos = demo_seed.create_synthetic_photos(tmp_path)

    assert [path.name for path in photos] == [
        "room-ready.png",
        "room-needs-attention.png",
    ]
    for path in photos:
        with Image.open(path) as image:
            assert image.format == "PNG"
            assert image.size == (640, 480)
