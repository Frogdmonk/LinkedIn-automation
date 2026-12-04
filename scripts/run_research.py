"""Run research: topic discovery (GitHub, Hugging Face, arXiv, official RSS) and creator
research (Bluesky and dev.to top posts from the last 48 hours, D-017).

Usage:
    uv run python scripts/run_research.py                  # both parts
    uv run python scripts/run_research.py --part topics
    uv run python scripts/run_research.py --part creators
    uv run python scripts/run_research.py --part patterns   # content intelligence (T4.10)
Exit code 1 if any requested part fails entirely.
"""

import argparse
import logging
import sys
from datetime import UTC, datetime, timedelta

import httpx

from app.agents.content_intelligence import ContentFeatureExtractor
from app.core.config import Feature, Settings, load_settings
from app.core.exceptions import AppError
from app.core.http import create_http_client
from app.core.logging import configure_logging, execution_context
from app.database.client import create_supabase_client
from app.database.repositories.creators import CreatorRepository
from app.database.repositories.patterns import PatternRepository
from app.database.repositories.research import ResearchRepository
from app.database.repositories.usage import UsageRepository
from app.llm.gateway import build_gateway
from app.research.creators.base import CreatorPlatform
from app.research.creators.bluesky import BlueskyPlatform
from app.research.creators.devto import DevToPlatform
from app.research.creators.relevance import LLMRelevanceClassifier
from app.research.ingestion import FetchContext, ResearchProvider
from app.research.providers.arxiv import ArxivProvider
from app.research.providers.github import GitHubProvider
from app.research.providers.huggingface import HuggingFaceProvider
from app.research.providers.rss import RssProvider
from app.services.content_intelligence_service import run_content_intelligence
from app.services.creator_research_service import run_creator_research
from app.services.research_service import apply_retention, run_topic_discovery

log = logging.getLogger("scripts.run_research")
HTTP_TIMEOUT_SECONDS = 30.0


def _topics(settings: Settings, http: httpx.Client, research: ResearchRepository) -> bool:
    now = datetime.now(UTC)
    providers: list[ResearchProvider] = [
        GitHubProvider(token=settings.github_token),
        HuggingFaceProvider(),
        ArxivProvider(),
        RssProvider(),
    ]
    context = FetchContext(
        http=http,
        now=now,
        since=now - timedelta(days=settings.research_topic_window_days),
        limit=settings.research_items_per_source,
    )
    try:
        report = run_topic_discovery(
            providers, research, context, max_sources=settings.research_max_sources_per_run
        )
    except AppError as exc:
        log.error("Topic discovery failed: %s", exc)
        return False
    log.info(
        "Topic discovery complete",
        extra={
            "providers": {o.provider: o.error or o.fetched for o in report.outcomes},
            "relevant": report.relevant,
            "stored": report.stored,
        },
    )
    return True


def _creators(
    settings: Settings,
    http: httpx.Client,
    research: ResearchRepository,
    creators: CreatorRepository,
    usage: UsageRepository,
) -> bool:
    now = datetime.now(UTC)
    platforms: list[CreatorPlatform] = [BlueskyPlatform(), DevToPlatform()]
    context = FetchContext(
        http=http,
        now=now,
        since=now - timedelta(hours=settings.research_window_hours),
        limit=settings.research_creator_limit,
    )
    with create_http_client(settings.llm_timeout_seconds) as llm_http:
        gateway = build_gateway(settings, llm_http, usage)
        classifier = LLMRelevanceClassifier(gateway) if gateway is not None else None
        try:
            report = run_creator_research(
                platforms,
                creators,
                research,
                context,
                creator_limit=settings.research_creator_limit,
                top_k=settings.research_top_posts,
                classifier=classifier,
            )
        except AppError as exc:
            log.error("Creator research failed: %s", exc)
            return False
    log.info(
        "Creator research complete",
        extra={
            "candidates": report.candidates,
            "creators": report.creators,
            "scored_posts": report.scored_posts,
            "stored_posts": report.stored_posts,
            "classification": report.classification,
            "top": [
                {
                    "platform": t.platform.value,
                    "author": t.author_handle,
                    "score": t.score,
                    "reactions": t.reactions,
                    "comments": t.comments,
                    "reposts": t.reposts,
                    "url": t.url,
                }
                for t in report.top
            ],
            "errors": report.errors,
        },
    )
    return True


def _patterns(
    settings: Settings,
    research: ResearchRepository,
    patterns: PatternRepository,
    usage: UsageRepository,
) -> bool:
    since = datetime.now(UTC) - timedelta(days=settings.research_retention_days)
    with create_http_client(settings.llm_timeout_seconds) as llm_http:
        gateway = build_gateway(settings, llm_http, usage)
        extractor = ContentFeatureExtractor(gateway) if gateway is not None else None
        try:
            report = run_content_intelligence(research, patterns, extractor, since=since)
        except AppError as exc:
            log.error("Content intelligence failed: %s", exc)
            return False
    log.info(
        "Content intelligence complete",
        extra={
            "newly_classified": report.newly_classified,
            "classified_total": report.classified_total,
            "patterns": report.patterns,
            "extraction": report.extraction,
        },
    )
    return True


def _retention(
    settings: Settings, research: ResearchRepository, creators: CreatorRepository
) -> bool:
    try:
        report = apply_retention(
            research, creators, now=datetime.now(UTC), days=settings.research_retention_days
        )
    except AppError as exc:
        log.error("Retention failed: %s", exc)
        return False
    log.info(
        "Retention applied",
        extra={"posts_purged": report.posts_purged, "creators_purged": report.creators_purged},
    )
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", choices=("all", "topics", "creators", "patterns"), default="all")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except AppError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    secrets = [
        s.get_secret_value()
        for s in (
            settings.supabase_secret_key,
            settings.github_token,
            settings.groq_api_key,
            settings.openrouter_api_key,
        )
        if s is not None
    ]
    configure_logging(secrets=secrets)
    if not settings.features[Feature.DATABASE]:
        log.error("Database is not configured; run scripts/check_config.py")
        return 1

    client = create_supabase_client(settings)
    research = ResearchRepository(client)
    results: list[bool] = []
    with execution_context("research"), create_http_client(HTTP_TIMEOUT_SECONDS) as http:
        if args.part in ("all", "topics"):
            results.append(_topics(settings, http, research))
        if args.part in ("all", "creators"):
            results.append(
                _creators(
                    settings, http, research, CreatorRepository(client), UsageRepository(client)
                )
            )
        if args.part in ("all", "creators"):
            results.append(_retention(settings, research, CreatorRepository(client)))
        if args.part in ("all", "patterns"):
            results.append(
                _patterns(settings, research, PatternRepository(client), UsageRepository(client))
            )
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
