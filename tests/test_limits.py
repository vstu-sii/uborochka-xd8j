"""
Лимиты и деградация.
Реализованное проверяем assert'ом. Нереализованное — strict xfail со ссылкой на SEC-задачу.
"""
import pytest
from config import GIGACHAT_CONFIG

MAX_UPLOAD_MB = 10
MAX_BATCH = 50


def test_temperature_zero_for_reproducibility():
    assert GIGACHAT_CONFIG["temperature"] == 0.0


def test_max_tokens_bounded():
    assert 0 < GIGACHAT_CONFIG["max_tokens"] <= 1024, "иначе рост стоимости и латентности"


def test_timeout_configured():
    assert 0 < GIGACHAT_CONFIG["timeout"] <= 120


@pytest.mark.critical
def test_upload_size_limit(fake_client, tmp_path):
    """Контур: файл > 10 МБ → status='rejected_size', API не вызывается."""
    import run_baseline as rb
    big = tmp_path / "big.jpg"
    big.write_bytes(b"\x00" * (MAX_UPLOAD_MB * 1024 * 1024 + 1))
    c = fake_client(['{"score":7,"status":"ok","issues":[]}'])
    out = rb.call_gigachat_vision(c, str(big))
    assert out["status"] == "rejected_size"
    assert c.calls == 0


@pytest.mark.critical
def test_batch_size_limit():
    from security.contour import validate_batch_size
    assert validate_batch_size(1000) is False
    assert validate_batch_size(MAX_BATCH) is True


@pytest.mark.xfail(strict=True, reason="SEC: rate limiting не интегрирован в run_baseline.py — Шаг 5")
def test_rate_limit():
    from security.contour import RateLimiter
    rl = RateLimiter(max_calls=2, period_sec=60)
    assert rl.allow("user-1") and rl.allow("user-1")
    assert rl.allow("user-1") is False


@pytest.mark.critical
def test_exif_stripped_before_upload():
    from security.contour import strip_exif
    test = b"\xff\xd8\xff\xe1\x00\x10EXIF\x00\x00data\xff\xd9"
    assert b"EXIF" not in strip_exif(test)


@pytest.mark.critical
def test_output_sanitized():
    from security.contour import sanitize_output
    assert "<script>" not in sanitize_output("<script>alert(1)</script>")