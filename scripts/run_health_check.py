"""Pre-flight health check: configuration, database and LLM model availability.

Usage: uv run python scripts/run_health_check.py
Exit code 0 when every configured component is healthy, 1 otherwise. Extended in Phase 10
(health_check.yml) with LinkedIn token expiry, workflow keep-alive and due reminders.
"""

import logging
import sys

from app.core.config import Feature, Settings, load_settings
from app.core.exceptions import AppError
from app.core.http import create_http_client
from app.core.logging import configure_logging, execution_context
from app.database.client import create_supabase_client
from app.database.repositories.base import execute
from app.llm.providers import build_providers

log = logging.getLogger("scripts.run_health_check")


def _secret_values(settings: Settings) -> list[str]:
    candidates = (
        settings.supabase_secret_key,
        settings.supabase_db_url,
        settings.groq_api_key,
        settings.openrouter_api_key,
    )
    return [c.get_secret_value() for c in candidates if c is not None]


def _check_database(settings: Settings) -> bool:
    if not settings.features[Feature.DATABASE]:
        log.error("Database not configured")
        return False
    try:
        client = create_supabase_client(settings)
        execute(client.table("schema_migrations").select("version").limit(1))
    except AppError as exc:
        log.error("Database check failed: %s", exc)
        return False
    log.info("Database reachable")
    return True


def _check_models(settings: Settings) -> bool:
    with create_http_client(settings.llm_timeout_seconds) as http:
        providers = build_providers(settings, http)
        if not providers:
            log.error("No LLM provider configured")
            return False
        healthy = True
        for provider in providers:
            health = provider.check_model()
            level = logging.INFO if health.available else logging.ERROR
            log.log(
                level,
                "LLM model check",
                extra={
                    "provider": health.provider.value,
                    "model": health.model,
                    "available": health.available,
                    "detail": health.detail,
                },
            )
            healthy &= health.available
        return healthy


def main() -> int:
    try:
        settings = load_settings()
    except AppError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    configure_logging(secrets=_secret_values(settings))
    with execution_context("health_check"):
        results = [_check_database(settings), _check_models(settings)]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
