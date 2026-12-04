"""Official AI-lab and documentation feeds (D-012). Only feeds verified to exist are listed.
Anthropic and Meta AI publish no discoverable feed and are never scraped."""

import logging
from dataclasses import dataclass

from app.core.exceptions import FetchError, UnsafeURLError
from app.core.http import safe_get
from app.research.feeds import parse_feed
from app.research.ingestion import FetchContext
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    ResearchSourceIn,
    RetrievalStatus,
    SourceType,
)

log = logging.getLogger(__name__)

FEED_MAX_BYTES = 3_000_000  # the OpenAI feed is about 0.9 MB


@dataclass(frozen=True, slots=True)
class Feed:
    publisher: str
    url: str
    hosts: frozenset[str]


DEFAULT_FEEDS: tuple[Feed, ...] = (
    Feed("OpenAI", "https://openai.com/news/rss.xml", frozenset({"openai.com"})),
    Feed("Google DeepMind", "https://deepmind.google/blog/rss.xml", frozenset({"deepmind.google"})),
    Feed("Hugging Face", "https://huggingface.co/blog/feed.xml", frozenset({"huggingface.co"})),
    Feed("LangChain", "https://www.langchain.com/blog/rss.xml", frozenset({"www.langchain.com"})),
    Feed("Google Research", "https://research.google/blog/rss/", frozenset({"research.google"})),
    Feed("Google AI", "https://blog.google/technology/ai/rss/", frozenset({"blog.google"})),
)


class RssProvider:
    name = "rss"

    def __init__(self, feeds: tuple[Feed, ...] = DEFAULT_FEEDS) -> None:
        self._feeds = feeds

    def fetch(self, context: FetchContext) -> list[ResearchSourceIn]:
        """Up to `context.limit` recent entries per feed. One failing feed is logged and
        skipped; only if every feed fails is an error raised."""
        sources: list[ResearchSourceIn] = []
        failures = 0
        for feed in self._feeds:
            try:
                sources.extend(self._fetch_feed(feed, context))
            except (FetchError, UnsafeURLError) as exc:
                failures += 1
                log.warning("Feed skipped", extra={"feed": feed.url, "reason": str(exc)})
        if self._feeds and failures == len(self._feeds):
            raise FetchError("Every configured feed failed")
        return sources

    def _fetch_feed(self, feed: Feed, context: FetchContext) -> list[ResearchSourceIn]:
        response = safe_get(
            context.http,
            feed.url,
            allowed_hosts=feed.hosts,
            max_bytes=FEED_MAX_BYTES,
            resolver=context.resolver,
        )
        recent = [
            e
            for e in parse_feed(response.content)
            if e.published is not None and e.published >= context.since
        ]
        recent.sort(key=lambda e: e.published or context.since, reverse=True)
        return [
            ResearchSourceIn(
                source_type=SourceType.PRIMARY,  # first-party announcements
                source_url=entry.link,
                source_title=entry.title,
                publisher=feed.publisher,
                summary=entry.summary or None,
                publication_date=entry.published,
                collection_method=CollectionMethod.RSS,
                permission_status=PermissionStatus.PUBLIC_METADATA,
                retrieval_status=RetrievalStatus.RETRIEVED,
                metadata={"feed": feed.url},
            )
            for entry in recent[: context.limit]
        ]
