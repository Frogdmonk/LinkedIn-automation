"""Centralised, environment-based configuration (plan.md §16, CLAUDE.md §11).

Values come from environment variables, which is how GitHub Actions and Streamlit secrets
supply them, and from a local `.env` file during development. Every credential is
optional at load time. A missing credential disables its feature rather than crashing the
app, and code that needs a feature checks `Settings.features`.

Add a field only together with the code that reads it (CLAUDE.md §3).
"""

from enum import StrEnum
from pathlib import Path

from pydantic import HttpUrl, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.exceptions import ConfigurationError

DEFAULT_ENV_FILE = Path(".env")
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"  # D-008
# D-006: new key format. This is a public prefix used for validation, not a credential.
SUPABASE_SECRET_KEY_PREFIX = "sb_secret_"  # noqa: S105
OPENROUTER_FREE_SUFFIX = ":free"  # D-008: fallback must never incur cost
_POSTGRES_SCHEMES = ("postgresql://", "postgres://")


class Feature(StrEnum):
    DATABASE = "database"
    LLM_PRIMARY = "llm_primary"
    LLM_FALLBACK = "llm_fallback"
    IMAGES = "images"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        frozen=True,
    )

    supabase_url: HttpUrl | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_db_url: SecretStr | None = None

    groq_api_key: SecretStr | None = None
    groq_model: str = DEFAULT_GROQ_MODEL

    openrouter_api_key: SecretStr | None = None
    openrouter_model: str | None = None

    pexels_api_key: SecretStr | None = None

    @field_validator("supabase_url")
    @classmethod
    def _require_https(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and value.scheme != "https":
            raise ValueError("must use https")
        return value

    @field_validator("supabase_secret_key")
    @classmethod
    def _require_secret_key_format(cls, value: SecretStr | None) -> SecretStr | None:
        # Catches the common mistake of pasting the publishable key here.
        if value is not None and not value.get_secret_value().startswith(
            SUPABASE_SECRET_KEY_PREFIX
        ):
            raise ValueError(f"must be a Supabase secret key ({SUPABASE_SECRET_KEY_PREFIX}…)")
        return value

    @field_validator("supabase_db_url")
    @classmethod
    def _require_postgres_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(_POSTGRES_SCHEMES):
            raise ValueError("must be a postgresql:// connection string")
        return value

    @field_validator("openrouter_model")
    @classmethod
    def _require_free_model(cls, value: str | None) -> str | None:
        if value is not None and not value.endswith(OPENROUTER_FREE_SUFFIX):
            raise ValueError(f"must be a free model ID ending in {OPENROUTER_FREE_SUFFIX!r}")
        return value

    @property
    def features(self) -> dict[Feature, bool]:
        """Which features have every credential they need."""
        return {
            Feature.DATABASE: all(
                (self.supabase_url, self.supabase_secret_key, self.supabase_db_url)
            ),
            Feature.LLM_PRIMARY: self.groq_api_key is not None,
            Feature.LLM_FALLBACK: all((self.openrouter_api_key, self.openrouter_model)),
            Feature.IMAGES: self.pexels_api_key is not None,
        }


def load_settings(env_file: Path | None = DEFAULT_ENV_FILE) -> Settings:
    """Load settings, turning validation failures into a secret-free `ConfigurationError`.

    Args:
        env_file: Dotenv file to read in addition to the environment. Pass `None` to use
            only real environment variables (CI, tests).
    """
    try:
        return Settings(_env_file=env_file)
    except ValidationError as exc:
        # Pydantic's own error text includes the offending input value, which for a
        # credential is the secret itself. Keep only field names and reasons, and drop the
        # original exception (`from None`) so the secret can't reach a traceback.
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']).upper()}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise ConfigurationError(f"Invalid configuration: {problems}") from None
