from datetime import date
from decimal import Decimal

import pytest

from backend.guards.actions import GuardDenied, authorize_action, authorize_caller
from backend.limits.service import (
    TOKEN_COST_USD,
    TOKEN_RESERVATION_PER_IMAGE,
    UsageLimitExceeded,
    add_usage_tokens,
    reserve_usage,
    token_usage_ratio,
)


class Cursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class MemoryDatabase:
    def __init__(self):
        self.daily = {}
        self.monthly = {}

    def connect(self, *_args, **_kwargs):
        return MemoryConnection(self)


class MemoryConnection:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, parameters):
        if "INSERT INTO daily_usage" in query:
            user, period = parameters[:2]
            self.database.daily.setdefault((user, period), [0, 0])
            return Cursor()
        if "INSERT INTO monthly_usage" in query:
            user, period = parameters[:2]
            self.database.monthly.setdefault((user, period), Decimal(0))
            return Cursor()
        if "SELECT request_count, token_count" in query:
            user, period = parameters[:2]
            return Cursor(self.database.daily[(user, period)].copy())
        if "SELECT estimated_cost_usd" in query:
            user, period = parameters[:2]
            return Cursor([self.database.monthly[(user, period)]])
        if "SELECT token_count" in query:
            user, period = parameters[:2]
            value = self.database.daily.get((user, period))
            return Cursor([value[1]] if value else None)
        if "UPDATE daily_usage" in query:
            user = parameters[-2]
            row = self.database.daily[(user, parameters[-1])]
            if "request_count = request_count + 1" in query:
                row[0] += 1
                row[1] += parameters[0]
            else:
                row[1] += parameters[0]
            return Cursor()
        if "UPDATE monthly_usage" in query:
            user = parameters[-2]
            key = (user, parameters[-1])
            self.database.monthly[key] += parameters[0]
            return Cursor()
        raise AssertionError(f"Unrecognized query: {query}")


@pytest.fixture
def usage_db(monkeypatch):
    import backend.database as database_module

    memory_database = MemoryDatabase()
    monkeypatch.setattr(database_module.psycopg, "connect", memory_database.connect)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setenv("DAILY_REQUEST_LIMIT", "2")
    monkeypatch.setenv("DAILY_TOKEN_LIMIT", "20")
    monkeypatch.setenv("MONTHLY_BUDGET_USD", "10")
    return memory_database


def test_daily_request_limit_is_enforced(usage_db):
    today = date(2026, 11, 17)
    reserve_usage("user-1", 1, today=today)
    reserve_usage("user-1", 1, today=today)

    with pytest.raises(UsageLimitExceeded, match="лимит запросов"):
        reserve_usage("user-1", 1, today=today)


def test_daily_token_limit_and_new_day_reset(usage_db):
    first_day = date(2026, 11, 17)
    next_day = date(2026, 11, 18)
    reserve_usage("user-1", 15, today=first_day)

    with pytest.raises(UsageLimitExceeded, match="лимит токенов"):
        reserve_usage("user-1", 6, today=first_day)

    reserve_usage("user-1", 15, today=next_day)
    assert token_usage_ratio("user-1", today=next_day) == 0.75


def test_baseline_usage_reconciles_reservation_to_zero(usage_db, monkeypatch):
    import io

    from PIL import Image

    from backend.providers import BaselineProvider

    monkeypatch.setenv("DAILY_TOKEN_LIMIT", "100000")
    monkeypatch.setenv("MONTHLY_BUDGET_USD", "0")
    today = date(2026, 11, 17)
    photo = io.BytesIO()
    Image.new("RGB", (32, 32), (180, 180, 180)).save(photo, format="PNG")
    assessment = BaselineProvider().analyze(photo.getvalue())
    assert assessment.tokens_used == 0

    reserve_usage("baseline-user", 0, budget_reservation=0, today=today)

    add_usage_tokens(
        "baseline-user",
        0,
        assessment.tokens_used,
        budget_reservation=0,
        today=today,
    )

    assert usage_db.daily[("baseline-user", today)] == [1, 0]
    assert usage_db.monthly[("baseline-user", today.replace(day=1))] == Decimal(0)
    assert TOKEN_COST_USD * usage_db.daily[("baseline-user", today)][1] == Decimal(0)


def test_default_token_limit_accepts_fixed_image_reservation(usage_db, monkeypatch):
    monkeypatch.delenv("DAILY_TOKEN_LIMIT")
    reserve_usage(
        "large-photo-user",
        TOKEN_RESERVATION_PER_IMAGE,
        budget_reservation=TOKEN_RESERVATION_PER_IMAGE,
    )

    assert usage_db.daily[("large-photo-user", date.today())][1] == 1000


def test_guard_allows_only_declared_application_actions():
    authorize_action("assessment.create", user_id="user-1")

    with pytest.raises(GuardDenied):
        authorize_action("database.drop", user_id="user-1")


def test_caller_guard_checks_secret_and_user_allow_list(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INSPECTION_API_KEY", "local-test-secret")
    monkeypatch.setenv("AUTHORIZED_USER_IDS", "maid-001")

    authorize_caller("local-test-secret", user_id="maid-001")
    with pytest.raises(GuardDenied):
        authorize_caller("wrong", user_id="maid-001")
    with pytest.raises(GuardDenied):
        authorize_caller("local-test-secret", user_id="maid-002")


def test_enabled_gigachat_provider_uses_mock_without_network(monkeypatch):
    import backend.providers as providers
    from backend.observability import MODEL_TOKENS_TOTAL
    from prometheus_client import generate_latest
    from src.vision.analyze import CleaningAssessment

    calls = []

    class MockGigaChatProvider:
        name = "gigachat"
        model = "GigaChat-2-Max"

        def __init__(self, auth_key):
            assert auth_key == "test-auth-key"

        def analyze(self, photo):
            calls.append(photo)
            return CleaningAssessment(8, ["ok"], "high", self.model, False, 9)

    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-auth-key")
    monkeypatch.setattr(providers, "GigaChatProvider", MockGigaChatProvider)
    tokens_before = MODEL_TOKENS_TOTAL.labels(
        provider="gigachat", model="GigaChat-2-Max"
    )._value.get()

    assessment, degraded, _, provider = providers.analyze_with_degradation(b"photo")

    assert provider == "gigachat"
    assert degraded is False
    assert assessment.tokens_used == 9
    assert calls == [b"photo"]
    metrics = generate_latest().decode()
    assert any(
        line.startswith("model_calls_total{")
        and 'provider="gigachat"' in line
        and 'model="GigaChat-2-Max"' in line
        and 'degraded="false"' in line
        for line in metrics.splitlines()
    )
    assert (
        MODEL_TOKENS_TOTAL.labels(
            provider="gigachat", model="GigaChat-2-Max"
        )._value.get()
        == tokens_before + 9
    )
    assert "model_tokens_total" in metrics


def test_provider_failure_calls_baseline_fallback(monkeypatch):
    import backend.providers as providers
    from src.vision.analyze import CleaningAssessment

    class FailingGigaChatProvider:
        name = "gigachat"
        model = "GigaChat-2-Max"

        def __init__(self, auth_key):
            pass

        def analyze(self, _photo):
            raise providers.ProviderUnavailable("mocked outage")

    class MockBaselineProvider:
        name = "baseline"
        model = "baseline-heuristic-v1"

        def analyze(self, _photo):
            return CleaningAssessment(7, ["ok"], "medium", self.model, False)

    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-auth-key")
    monkeypatch.setattr(providers, "GigaChatProvider", FailingGigaChatProvider)
    monkeypatch.setattr(providers, "BaselineProvider", MockBaselineProvider)

    assessment, degraded, _, provider = providers.analyze_with_degradation(b"photo")

    assert provider == "baseline"
    assert degraded is True
    assert assessment.degraded is True


def test_primary_without_gigachat_auth_key_uses_baseline(monkeypatch):
    import backend.providers as providers
    from src.vision.analyze import CleaningAssessment

    class MockBaselineProvider:
        name = "baseline"
        model = "baseline-heuristic-v1"

        def analyze(self, _photo):
            return CleaningAssessment(7, ["ok"], "medium", self.model, False)

    monkeypatch.delenv("GIGACHAT_AUTH_KEY", raising=False)
    monkeypatch.setattr(providers, "BaselineProvider", MockBaselineProvider)

    assert providers.primary_provider_enabled() is False
    assessment, degraded, _, provider = providers.analyze_with_degradation(b"photo")
    assert provider == "baseline"
    assert degraded is False
    assert assessment.degraded is False


def test_requested_degradation_skips_primary_and_marks_baseline(monkeypatch):
    import backend.providers as providers
    from src.vision.analyze import CleaningAssessment

    class MockBaselineProvider:
        name = "baseline"
        model = "baseline-heuristic-v1"

        def analyze(self, _photo):
            return CleaningAssessment(7, ["ok"], "medium", self.model, False)

    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-auth-key")
    monkeypatch.setattr(
        providers,
        "GigaChatProvider",
        lambda **_kwargs: pytest.fail("primary must be skipped when degraded"),
    )
    monkeypatch.setattr(providers, "BaselineProvider", MockBaselineProvider)

    assessment, degraded, _, provider = providers.analyze_with_degradation(
        b"photo", use_fallback=True
    )

    assert provider == "baseline"
    assert degraded is True
    assert assessment.degraded is True


def test_gigachat_uploads_jpeg_and_parses_assessment(monkeypatch):
    import io
    from types import SimpleNamespace

    import gigachat
    from gigachat.models import Chat, MessagesRole
    from PIL import Image

    from backend.providers import (
        DEFAULT_GIGACHAT_MODEL,
        GIGACHAT_PROMPT,
        GigaChatProvider,
    )

    response = SimpleNamespace(
        model="GigaChat-2-Max",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=(
                        '{"checklist":{"trash":"No"},"violations":["Убрано"],'
                        '"score":9,"confidence":"high"}'
                    )
                )
            )
        ],
        usage=SimpleNamespace(total_tokens=37),
    )
    calls = {}

    class Client:
        def __init__(self, **kwargs):
            calls["client_options"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def upload_file(self, *, file, purpose):
            filename, image_file, mime_type = file
            calls["upload"] = {
                "filename": filename,
                "bytes": image_file.read(),
                "mime_type": mime_type,
                "purpose": purpose,
            }
            return SimpleNamespace(id_="uploaded-image-id")

        def chat(self, request):
            calls["request"] = request
            return response

        def delete_file(self, file_id):
            calls["deleted_file_id"] = file_id

    monkeypatch.setattr(gigachat, "GigaChat", Client)
    monkeypatch.delenv("GIGACHAT_MODEL", raising=False)
    image = io.BytesIO()
    Image.new("RGB", (16, 16), (120, 120, 120)).save(image, format="PNG")

    assessment = GigaChatProvider(auth_key="test-auth-key").analyze(image.getvalue())

    assert assessment.score == 9
    assert assessment.recommendations == ["Убрано"]
    assert assessment.confidence == "high"
    assert assessment.tokens_used == 37
    assert assessment.model_used == DEFAULT_GIGACHAT_MODEL == "GigaChat-2-Max"
    assert calls["client_options"]["credentials"] == "test-auth-key"
    assert calls["client_options"]["verify_ssl_certs"] is True
    assert calls["upload"]["filename"] == "inspection.jpg"
    assert calls["upload"]["mime_type"] == "image/jpeg"
    assert calls["upload"]["purpose"] == "general"
    with Image.open(io.BytesIO(calls["upload"]["bytes"])) as uploaded_image:
        assert uploaded_image.format == "JPEG"
    request = calls["request"]
    assert isinstance(request, Chat)
    assert request.model == DEFAULT_GIGACHAT_MODEL
    assert request.messages[0].role == MessagesRole.SYSTEM
    assert request.messages[0].content == GIGACHAT_PROMPT
    assert request.messages[1].attachments == ["uploaded-image-id"]
    assert calls["deleted_file_id"] == "uploaded-image-id"


def test_gigachat_model_can_be_configured_from_environment(monkeypatch):
    from backend.providers import GigaChatProvider

    monkeypatch.setenv("GIGACHAT_MODEL", "custom-gigachat-model")

    assert GigaChatProvider(auth_key="test-auth-key").model == "custom-gigachat-model"


def test_gigachat_sdk_error_is_converted_to_provider_unavailable(monkeypatch):
    import io
    from types import SimpleNamespace

    import gigachat
    from gigachat.exceptions import GigaChatException
    from PIL import Image

    from backend.providers import GigaChatProvider, ProviderUnavailable

    class Client:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def upload_file(self, **_kwargs):
            return SimpleNamespace(id_="uploaded-image-id")

        def chat(self, _request):
            raise GigaChatException("mocked provider outage")

        def delete_file(self, _file_id):
            pass

    monkeypatch.setattr(gigachat, "GigaChat", Client)
    image = io.BytesIO()
    Image.new("RGB", (16, 16), (120, 120, 120)).save(image, format="PNG")

    with pytest.raises(ProviderUnavailable, match="GigaChat request failed"):
        GigaChatProvider(auth_key="test-auth-key").analyze(image.getvalue())
