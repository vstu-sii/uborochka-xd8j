import io
import logging
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from gigachat.exceptions import AuthenticationError, RateLimitError, ServerError
from prometheus_client import generate_latest
from PIL import Image

import backend.database as database
import backend.providers as providers
from backend.database import connect_database
from backend.providers import (
    ModelAnalysisUnavailable,
    ProviderUnavailable,
    analyze_with_degradation,
)
from src.main import app
from src.vision.analyze import CleaningAssessment


client = TestClient(app)


def make_png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 32), (120, 130, 140)).save(output, format="PNG")
    return output.getvalue()


def make_response(
    content: str = (
        '{"checklist":{"trash":"No"},"violations":["Clean"],'
        '"score":8,"confidence":"high"}'
    ),
) -> SimpleNamespace:
    return SimpleNamespace(
        model="GigaChat-2-Max",
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(total_tokens=37),
    )


class MockSDKClient:
    def __init__(self, *, chat_results, options):
        self.chat_results = list(chat_results)
        self.options = options
        self.chat_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def upload_file(self, **_kwargs):
        return SimpleNamespace(id_="mock-upload-id")

    def chat(self, _request):
        self.chat_calls += 1
        result = self.chat_results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    def delete_file(self, _file_id):
        return None


def install_sdk_mock(monkeypatch, chat_results):
    import gigachat

    state = {}

    def make_client(**options):
        state["client"] = MockSDKClient(chat_results=chat_results, options=options)
        return state["client"]

    monkeypatch.setattr(gigachat, "GigaChat", make_client)
    return state


def response_error(error_type, status, headers=None):
    return error_type(
        "https://provider.invalid/chat/completions",
        status,
        b"provider response body must not enter logs",
        httpx.Headers(headers or {}),
    )


def test_gigachat_sdk_uses_bounded_timeout_and_disables_sdk_retries(monkeypatch):
    state = install_sdk_mock(monkeypatch, [make_response()])
    monkeypatch.setenv("GIGACHAT_TIMEOUT_SECONDS", "1.5")
    monkeypatch.setenv("GIGACHAT_MAX_RETRIES", "1")

    assessment = providers.GigaChatProvider("test-secret").analyze(make_png())

    assert assessment.tokens_used == 37
    assert state["client"].options["timeout"] == 1.5
    assert state["client"].options["max_retries"] == 0
    assert state["client"].options["verify_ssl_certs"] is True
    assert state["client"].chat_calls == 1


@pytest.mark.parametrize(
    ("failure", "retry_after", "expected_delay"),
    [
        (ServerError, None, 0.12),
        (RateLimitError, "0.2", 0.2),
        (httpx.ConnectError, None, 0.12),
        (httpx.ConnectTimeout, None, 0.12),
    ],
)
def test_transient_gigachat_failures_retry_once_with_bounded_backoff(
    monkeypatch, failure, retry_after, expected_delay
):
    error = (
        response_error(failure, 429, {"Retry-After": retry_after})
        if failure is RateLimitError
        else (
            response_error(failure, 503)
            if failure is ServerError
            else failure("connection failed")
        )
    )
    state = install_sdk_mock(monkeypatch, [error, make_response()])
    delays = []
    monkeypatch.setattr(providers.time, "sleep", delays.append)
    monkeypatch.setattr(providers.random, "uniform", lambda *_args: 0.02)

    assessment = providers.GigaChatProvider("test-secret").analyze(make_png())

    assert assessment.score == 8
    assert state["client"].chat_calls == 2
    assert delays == pytest.approx([expected_delay])


def test_retry_backoff_increases_and_stays_within_total_wait_budget(monkeypatch):
    monkeypatch.setenv("GIGACHAT_MAX_RETRIES", "2")
    settings = providers._gigachat_runtime_settings()
    state = install_sdk_mock(
        monkeypatch,
        [
            response_error(ServerError, 503),
            response_error(ServerError, 503),
            make_response(),
        ],
    )
    delays = []
    monkeypatch.setattr(providers.time, "sleep", delays.append)
    monkeypatch.setattr(providers.random, "uniform", lambda *_args: 0.02)

    providers.GigaChatProvider("test-secret").analyze(make_png())

    assert state["client"].chat_calls == 3
    assert delays == pytest.approx([0.12, 0.22])
    assert sum(delays) <= settings[3]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (response_error(ServerError, 500), "http_500"),
        (response_error(AuthenticationError, 401), "http_401"),
        (httpx.ReadTimeout("response timed out"), "timeout"),
        (
            response_error(RateLimitError, 429, {"Retry-After": "0.6"}),
            "http_429",
        ),
    ],
)
def test_permanent_or_over_budget_gigachat_failures_are_not_retried(
    monkeypatch, error, reason
):
    state = install_sdk_mock(monkeypatch, [error])
    delays = []
    monkeypatch.setattr(providers.time, "sleep", delays.append)

    with pytest.raises(ProviderUnavailable) as raised:
        providers.GigaChatProvider("test-secret").analyze(make_png())

    assert raised.value.reason == reason
    assert state["client"].chat_calls == 1
    assert delays == []


@pytest.mark.parametrize(
    "content",
    [
        "not-json",
        '{"score":99,"confidence":"unrecognized"}',
    ],
)
def test_invalid_gigachat_responses_fail_without_retry(monkeypatch, content):
    state = install_sdk_mock(monkeypatch, [make_response(content)])

    with pytest.raises(ProviderUnavailable) as raised:
        providers.GigaChatProvider("test-secret").analyze(make_png())

    assert raised.value.reason == "invalid_response"
    assert state["client"].chat_calls == 1


class FailingPrimary:
    name = "gigachat"
    model = "GigaChat-2-Max"

    def __init__(self, *_args, **_kwargs):
        pass

    def analyze(self, _photo):
        raise ProviderUnavailable("sensitive provider body", reason="http_503")


class FailingFallback:
    name = "baseline"
    model = "baseline-heuristic-v1"

    def analyze(self, _photo):
        raise ProviderUnavailable("sensitive fallback body", reason="fallback_error")


class SpySpan:
    def __init__(self):
        self.attributes = {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def set_attribute(self, name, value):
        self.attributes[name] = value


class SpyTracer:
    def __init__(self):
        self.spans = []

    @contextmanager
    def start_as_current_span(self, _name):
        span = SpySpan()
        self.spans.append(span)
        yield span


def test_primary_failure_degrades_and_emits_safe_logs_metrics_and_spans(
    monkeypatch, caplog
):
    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "never-log-this-secret")
    monkeypatch.setattr(providers, "GigaChatProvider", FailingPrimary)
    tracer = SpyTracer()
    monkeypatch.setattr(providers, "tracer", tracer)
    caplog.set_level(logging.WARNING)

    assessment, degraded, _, provider_name = analyze_with_degradation(make_png())

    assert provider_name == "baseline"
    assert degraded is True
    assert assessment.model_used == "baseline-heuristic-v1"
    assert assessment.degraded is True
    assert "model_degraded_to_fallback" in caplog.text
    assert "never-log-this-secret" not in caplog.text
    assert "sensitive provider body" not in caplog.text
    assert any(
        getattr(record, "failure_reason", None) == "http_503"
        for record in caplog.records
    )
    assert b"model_provider_failures_total" in generate_latest()
    assert any(
        span.attributes.get("provider") == "gigachat"
        and span.attributes.get("failure_reason") == "http_503"
        and span.attributes.get("degraded") is True
        for span in tracer.spans
    )
    assert any(
        span.attributes.get("provider") == "baseline"
        and span.attributes.get("degraded") is True
        for span in tracer.spans
    )


def test_both_model_providers_unavailable_raise_controlled_error(monkeypatch, caplog):
    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-secret")
    monkeypatch.setattr(providers, "GigaChatProvider", FailingPrimary)
    monkeypatch.setattr(providers, "BaselineProvider", FailingFallback)
    caplog.set_level(logging.ERROR)

    with pytest.raises(ModelAnalysisUnavailable):
        analyze_with_degradation(make_png())

    assert "model_fallback_unavailable" in caplog.text
    assert "sensitive fallback body" not in caplog.text


def test_primary_is_retried_on_later_request_after_recovery(monkeypatch):
    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-secret")
    state = {"calls": 0}

    class RecoveringPrimary:
        name = "gigachat"
        model = "GigaChat-2-Max"

        def __init__(self, *_args, **_kwargs):
            pass

        def analyze(self, _photo):
            state["calls"] += 1
            if state["calls"] == 1:
                raise ProviderUnavailable(reason="connect_error")
            return CleaningAssessment(8, ["Recovered"], "high", self.model, False, 5)

    monkeypatch.setattr(providers, "GigaChatProvider", RecoveringPrimary)

    first, first_degraded, _, first_provider = analyze_with_degradation(make_png())
    second, second_degraded, _, second_provider = analyze_with_degradation(make_png())

    assert (first_provider, first_degraded, first.degraded) == ("baseline", True, True)
    assert (second_provider, second_degraded, second.degraded) == (
        "gigachat",
        False,
        False,
    )
    assert state["calls"] == 2


def prepare_api_request(monkeypatch):
    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-secret")
    monkeypatch.setattr("src.main.token_usage_ratio", lambda *_args: 0)
    monkeypatch.setattr("src.main.reserve_usage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("src.main.add_usage_tokens", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("src.main.create_assessment", lambda **_kwargs: {"id": 71})
    monkeypatch.setattr("src.main.primary_provider_enabled", lambda: True)


def post_test_image(user="failure-test"):
    return client.post(
        "/inspection",
        data={"room_id": "failure-room", "maid_id": user},
        files={"photo": ("synthetic.png", make_png(), "image/png")},
    )


def test_inspection_returns_degraded_result_after_primary_failure(monkeypatch):
    prepare_api_request(monkeypatch)
    monkeypatch.setattr(providers, "GigaChatProvider", FailingPrimary)

    response = post_test_image()

    assert response.status_code == 200
    assert response.json()["result"]["provider"] == "baseline"
    assert response.json()["result"]["degraded"] is True


def test_inspection_returns_503_if_both_providers_fail(monkeypatch):
    prepare_api_request(monkeypatch)
    monkeypatch.setattr(providers, "GigaChatProvider", FailingPrimary)
    monkeypatch.setattr(providers, "BaselineProvider", FailingFallback)

    response = post_test_image()

    assert response.status_code == 503
    assert (
        response.json()["detail"] == "Сейчас не удалось оценить фото. Попробуйте позже."
    )


def test_usage_limit_and_guard_prevent_model_call_during_degradation(monkeypatch):
    from backend.guards.actions import GuardDenied
    from backend.limits.service import UsageLimitExceeded

    prepare_api_request(monkeypatch)
    analyzed = []
    monkeypatch.setattr(
        "src.main.analyze_with_degradation",
        lambda *_args, **_kwargs: analyzed.append(True),
    )
    monkeypatch.setattr(
        "src.main.reserve_usage",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            UsageLimitExceeded("daily_requests", "Достигнут дневной лимит запросов.")
        ),
    )
    limited = post_test_image()
    assert limited.status_code == 429
    assert not analyzed

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("INSPECTION_API_KEY", raising=False)
    monkeypatch.setattr(
        "src.main.authorize_caller",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(GuardDenied("denied")),
    )
    denied = post_test_image()
    assert denied.status_code == 401
    assert not analyzed


def test_health_is_database_readiness_and_live_is_process_liveness(monkeypatch):
    monkeypatch.setattr(
        "src.main.check_database",
        lambda: (_ for _ in ()).throw(psycopg.OperationalError("database down")),
    )

    readiness = client.get("/health")
    liveness = client.get("/live")

    assert readiness.status_code == 503
    assert readiness.json()["detail"] == "База данных временно недоступна."
    assert liveness.status_code == 200
    assert liveness.json() == {"status": "alive"}
    assert b'database_errors_total{operation="health"}' in generate_latest()


def test_database_connections_use_bounded_timeouts(monkeypatch):
    calls = {}

    def fake_connect(url, **kwargs):
        calls["url"] = url
        calls.update(kwargs)
        return object()

    monkeypatch.setattr(database.psycopg, "connect", fake_connect)
    monkeypatch.setenv("DATABASE_CONNECT_TIMEOUT_SECONDS", "3")
    monkeypatch.setenv("DATABASE_STATEMENT_TIMEOUT_MS", "1500")
    monkeypatch.setenv("DATABASE_LOCK_TIMEOUT_MS", "300")

    connection = connect_database("postgresql://test")

    assert connection is not None
    assert calls["connect_timeout"] == 3
    assert calls["options"] == "-c statement_timeout=1500 -c lock_timeout=300"


def test_postgres_query_failure_returns_503_without_false_success(monkeypatch, caplog):
    prepare_api_request(monkeypatch)
    monkeypatch.setattr(
        "src.main.create_assessment",
        lambda **_kwargs: (_ for _ in ()).throw(
            psycopg.OperationalError("secret dsn must not be logged")
        ),
    )
    caplog.set_level(logging.WARNING)

    response = post_test_image()

    assert response.status_code == 503
    assert "request_id" not in response.json()
    assert "scored" not in response.json().values()
    assert "database_unavailable" in caplog.text
    assert "secret dsn" not in caplog.text


def test_database_transaction_errors_propagate_instead_of_reporting_success(
    monkeypatch,
):
    import src.storage as storage

    state = {"exit_exception": None}

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, *_args):
            state["exit_exception"] = exc_type
            return False

        def execute(self, query, _parameters):
            if "INSERT INTO users" in query:
                return SimpleNamespace(fetchone=lambda: (1,))
            if "INSERT INTO assessments" in query:
                return SimpleNamespace(fetchone=lambda: (2,))
            raise psycopg.ProgrammingError("forced transaction failure")

        def cursor(self):
            return self

        def executemany(self, *_args):
            raise psycopg.ProgrammingError("forced transaction failure")

    monkeypatch.setattr(storage, "connect_database", lambda _url: FakeConnection())
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    assessment = CleaningAssessment(8, ["Clean"], "high", "baseline", False)

    with pytest.raises(psycopg.ProgrammingError):
        storage.create_assessment(
            maid_id="transaction-test",
            room_id="transaction-room",
            image_name="test.png",
            assessment=assessment,
        )

    assert state["exit_exception"] is psycopg.ProgrammingError
