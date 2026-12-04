from pathlib import Path

import pytest

from app.core.config import DEFAULT_GROQ_MODEL, Feature, load_settings
from app.core.exceptions import ConfigurationError

pytestmark = pytest.mark.unit

ENV_VARS = (
    "SUPABASE_URL",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_DB_URL",
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "PEXELS_API_KEY",
)
SECRET = "sb_secret_TOPSECRETVALUE123"  # noqa: S105 - fake value used to test redaction
DB_URL = "postgresql://postgres.ref:pw-SECRET@aws-0-x.pooler.supabase.com:5432/postgres"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate every test from the developer's real environment."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def test_nothing_configured_disables_every_feature() -> None:
    settings = load_settings(env_file=None)
    assert not any(settings.features.values())
    assert settings.groq_model == DEFAULT_GROQ_MODEL


def test_full_configuration_enables_every_feature(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", SECRET)
    monkeypatch.setenv("SUPABASE_DB_URL", DB_URL)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-x")
    monkeypatch.setenv("OPENROUTER_MODEL", "vendor/model:free")
    monkeypatch.setenv("PEXELS_API_KEY", "px")
    settings = load_settings(env_file=None)
    assert all(settings.features.values())


def test_partial_database_config_keeps_feature_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", SECRET)
    assert load_settings(env_file=None).features[Feature.DATABASE] is False


def test_fallback_needs_key_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-x")
    assert load_settings(env_file=None).features[Feature.LLM_FALLBACK] is False


def test_empty_values_are_treated_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")
    settings = load_settings(env_file=None)
    assert settings.groq_api_key is None
    assert settings.features[Feature.LLM_PRIMARY] is False


def test_reads_dotenv_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_API_KEY=gsk_from_file\nGROQ_MODEL=openai/gpt-oss-20b\n")
    settings = load_settings(env_file=env_file)
    assert settings.groq_api_key is not None
    assert settings.groq_api_key.get_secret_value() == "gsk_from_file"
    assert settings.groq_model == "openai/gpt-oss-20b"


def test_secrets_never_appear_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_SECRET_KEY", SECRET)
    monkeypatch.setenv("SUPABASE_DB_URL", DB_URL)
    settings = load_settings(env_file=None)
    rendered = f"{settings!r} {settings!s} {settings.model_dump()}"
    assert SECRET not in rendered
    assert "pw-SECRET" not in rendered


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("SUPABASE_SECRET_KEY", "sb_publishable_LEAKED_VALUE", "secret key"),
        ("SUPABASE_DB_URL", "mysql://user:LEAKED_VALUE@host/db", "postgresql"),
        ("SUPABASE_URL", "http://abc.supabase.co", "https"),
        ("OPENROUTER_MODEL", "vendor/paid-model-LEAKED_VALUE", ":free"),
    ],
)
def test_invalid_values_raise_without_leaking_input(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, reason: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(env_file=None)
    message = str(excinfo.value)
    assert name in message
    assert reason in message
    assert "LEAKED_VALUE" not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
