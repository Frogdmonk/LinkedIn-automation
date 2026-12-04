"""Run research topic discovery: GitHub, Hugging Face, arXiv and official RSS feeds.

Usage: uv run python scripts/run_research.py
"""

import logging
import sys
from datetime import UTC, datetime, timedelta

from app.core.config import Feature, load_settings
from app.core.exceptions import AppError
from app.core.http import create_http_client
from app.core.logging import configure_logging, execution_context
from app.database.client import create_supabase_client
from app.database.repositories.research import ResearchRepository
from app.research.ingestion import FetchContext, ResearchProvider
from app.research.providers.arxiv import ArxivProvider
from app.research.providers.github import GitHubProvider
from app.research.providers.huggingface import HuggingFaceProvider
from app.research.providers.rss import RssProvider
from app.services.research_service import run_topic_discovery

log = logging.getLogger("scripts.run_research")
HTTP_TIMEOUT_SECONDS = 30.0


def main() -> int:
    try:
        settings = load_settings()
    except AppError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    secrets = [
        s.get_secret_value()
        for s in (settings.supabase_secret_key, settings.github_token)
        if s is not None
    ]
    configure_logging(secrets=secrets)
    if not settings.features[Feature.DATABASE]:
        log.error("Database is not configured; run scripts/check_config.py")
        return 1

    now = datetime.now(UTC)
    providers: list[ResearchProvider] = [
        GitHubProvider(token=settings.github_token),
        HuggingFaceProvider(),
        ArxivProvider(),
        RssProvider(),
    ]
    with (
        execution_context("research_topic_discovery"),
        create_http_client(HTTP_TIMEOUT_SECONDS) as http,
    ):
        context = FetchContext(
            http=http,
            now=now,
            since=now - timedelta(days=settings.research_topic_window_days),
            limit=settings.research_items_per_source,
        )
        try:
            report = run_topic_discovery(
                providers,
                ResearchRepository(create_supabase_client(settings)),
                context,
                max_sources=settings.research_max_sources_per_run,
            )
        except AppError as exc:
            log.error("Research run failed: %s", exc)
            return 1
        log.info(
            "Research run complete",
            extra={
                "providers": {o.provider: o.error or o.fetched for o in report.outcomes},
                "relevant": report.relevant,
                "stored": report.stored,
            },
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
