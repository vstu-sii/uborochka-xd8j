import io
from urllib.error import HTTPError
from unittest.mock import patch

from scripts.check_uptime import percentile, probe, safe_url


def test_percentile_uses_nearest_rank_and_handles_empty_values():
    assert percentile([], 0.95) == 0
    assert percentile([4, 1, 3, 2], 0.5) == 2
    assert percentile([4, 1, 3, 2], 0.95) == 4


def test_safe_url_removes_credentials_query_and_fragment():
    assert (
        safe_url("https://user:pass@example.test/health?token=private#section")
        == "https://example.test/health"
    )


def test_probe_records_http_error_without_response_body():
    error = HTTPError(
        "https://example.test/health",
        503,
        "Service unavailable",
        {},
        io.BytesIO(b"private response content"),
    )
    with patch("scripts.check_uptime.urlopen", side_effect=error):
        sample = probe("https://example.test/health", timeout_seconds=1)

    assert sample["status_code"] == 503
    assert sample["success"] is False
    assert sample["error_type"] == "HTTPError"
    assert sample["error_message"] == "HTTP status 503"
