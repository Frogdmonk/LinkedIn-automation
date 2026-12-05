"""Centralised, environment-based configuration (plan.md §16, CLAUDE.md §11).

Values come from environment variables, which is how GitHub Actions and Streamlit secrets
supply them, and from a local `.env` file during development. Every credential is
optional at load time. A missing credential disables its feature rather than crashing the
app, and code that needs a feature checks `Settings.features`.

Add a field only together with the code that reads it (CLAUDE.md §3).
"""

import re
from enum import StrEnum
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    Field,
    HttpUrl,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.exceptions import ConfigurationError

DEFAULT_ENV_FILE = Path(".env")
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"  # D-008
# D-006: new key format. This is a public prefix used for validation, not a credential.
SUPABASE_SECRET_KEY_PREFIX = "sb_secret_"  # noqa: S105
OPENROUTER_FREE_SUFFIX = ":free"  # D-008: fallback must never incur cost
_POSTGRES_SCHEMES = ("postgresql://", "postgres://")
_POOLER_USER_PREFIX = "postgres."  # pooler user is postgres.<project-ref>
_DIRECT_HOST_PREFIX = "db."  # direct host is db.<project-ref>.supabase.co
_INVALID_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_DSN_FORMAT_HINT = (
    "is not a valid connection URL: remove the [ ] placeholder brackets around the password "
    "and percent-encode special characters (or use a letters-and-digits password)"
)


def _project_ref_from_dsn(dsn: str) -> str | None:
    """Extract the Supabase project ref from a pooler or direct connection string."""
    parts = urlsplit(dsn)
    user = parts.username or ""
    if user.startswith(_POOLER_USER_PREFIX):
        return user.removeprefix(_POOLER_USER_PREFIX)
    host = parts.hostname or ""
    if host.startswith(_DIRECT_HOST_PREFIX) and host.endswith(".supabase.co"):
        return host.split(".")[1]
    return None


class Feature(StrEnum):
    DATABASE = "database"
    LLM_PRIMARY = "llm_primary"
    LLM_FALLBACK = "llm_fallback"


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

    # Budgets sit below the providers' free limits, leaving headroom (D-008, D-014).
    groq_daily_request_limit: PositiveInt = 900  # provider limit: 1,000/day
    openrouter_daily_request_limit: PositiveInt = 45  # provider limit: 50/day (free tier)
    groq_max_request_tokens: PositiveInt = 6_000  # provider limit: 8,000 tokens/minute
    openrouter_max_request_tokens: PositiveInt = 32_000
    llm_timeout_seconds: PositiveFloat = 60.0

    # Research scope (user decision 2026-12-04): track 20 creators and keep the 10
    # best-performing posts from the last 48 hours.
    research_creator_limit: PositiveInt = 20
    research_top_posts: PositiveInt = 10
    research_window_hours: PositiveInt = 48
    # Topic discovery (GitHub, Hugging Face, arXiv, RSS): a wider window than creator posts.
    research_topic_window_days: PositiveInt = 7
    research_items_per_source: PositiveInt = 20
    research_max_sources_per_run: PositiveInt = 60
    # Platform posts and creators not refreshed within this many days are purged (T4.13).
    research_retention_days: PositiveInt = 30
    # Optional. GitHub Actions provides GITHUB_TOKEN, which raises search limits to 30/min.
    github_token: SecretStr | None = None

    # Content generation (Phase 7). Slots are scheduled at 08:00 and 18:00 IST (plan.md §14),
    # so the generation date is the date in this timezone.
    content_timezone: str = "Asia/Kolkata"
    # Topics, formats, hooks and structures are not repeated within this window (plan.md §10).
    content_diversity_days: PositiveInt = 14
    quality_min_score: float = Field(default=80.0, ge=0, le=100)  # plan.md §10
    # D-SIMILARITY: a draft fails originality when this share of its word 5-grams (or of a
    # source's) also appears in a cited source or a post from the last N days.
    originality_max_similarity: float = Field(default=0.3, gt=0, le=1)
    originality_recent_days: PositiveInt = 60

    # Dashboard (D-010): comma-separated emails allowed to review and publish. Checked on
    # every page and again inside every mutating service call.
    allowed_emails: str = ""
    # Local development only: an identity honoured solely when the Streamlit server listens
    # on loopback (unreachable from other machines), for running without the OIDC client.
    dashboard_dev_email: str | None = None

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
        if value is None:
            return value
        dsn = value.get_secret_value()
        if not dsn.startswith(_POSTGRES_SCHEMES):
            raise ValueError("must be a postgresql:// connection string")
        try:
            parts = urlsplit(dsn)
            _ = parts.port  # raises on a malformed port
        except ValueError:
            raise ValueError(_DSN_FORMAT_HINT) from None
        password = parts.password or ""
        if "[" in password or "]" in password or _INVALID_PERCENT_ESCAPE.search(password):
            raise ValueError(_DSN_FORMAT_HINT)
        return value

    @field_validator("content_timezone")
    @classmethod
    def _require_known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):  # OSError: a blank name on Windows
            raise ValueError("must be an IANA timezone name such as Asia/Kolkata") from None
        return value

    @field_validator("openrouter_model")
    @classmethod
    def _require_free_model(cls, value: str | None) -> str | None:
        if value is not None and not value.endswith(OPENROUTER_FREE_SUFFIX):
            raise ValueError(f"must be a free model ID ending in {OPENROUTER_FREE_SUFFIX!r}")
        return value

    @model_validator(mode="after")
    def _require_same_project(self) -> Self:
        """The REST URL and the Postgres connection must target the same project."""
        if self.supabase_url is None or self.supabase_db_url is None:
            return self
        url_ref = (self.supabase_url.host or "").split(".")[0]
        db_ref = _project_ref_from_dsn(self.supabase_db_url.get_secret_value())
        if db_ref is not None and db_ref != url_ref:
            # Project refs are public identifiers (they appear in the URL), so naming them is safe.
            raise ValueError(
                f"SUPABASE_URL is for project {url_ref!r} but SUPABASE_DB_URL is for {db_ref!r}"
            )
        return self

    @property
    def allowed_email_set(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.allowed_emails.split(",") if e.strip())

    @property
    def features(self) -> dict[Feature, bool]:
        """Which features have every credential they need."""
        return {
            Feature.DATABASE: all(
                (self.supabase_url, self.supabase_secret_key, self.supabase_db_url)
            ),
            Feature.LLM_PRIMARY: self.groq_api_key is not None,
            Feature.LLM_FALLBACK: all((self.openrouter_api_key, self.openrouter_model)),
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
            (f"{'.'.join(str(p) for p in error['loc']).upper()}: " if error["loc"] else "")
            + error["msg"]
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise ConfigurationError(f"Invalid configuration: {problems}") from None
