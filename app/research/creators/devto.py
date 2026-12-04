"""dev.to via the public Forem API (no key needed for reads). See D-017.

- `GET /api/articles?tag=…&top=<days>`: the most-reacted articles of the last N days.
- `GET /api/articles?username=…`: an author's recent articles.
- `GET /api/articles/{id}`: full `body_markdown`, fetched only for the final top posts.
- Metrics: reactions = public_reactions_count, comments = comments_count. dev.to has no
  repost count, so it stays None (never 0).
- Rate limits are undocumented, and HTTP 429 was observed after rapid requests. Requests
  are therefore spaced at least `min_interval_seconds` apart, and a 429 is retried once
  after `Retry-After` (capped).
"""

import json
import math
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.core.exceptions import FetchRateLimitedError
from app.core.http import safe_get
from app.research.creators.base import PlatformPost
from app.research.feeds import plain_text
from app.research.ingestion import FetchContext
from app.schemas.research import Platform

API = "https://dev.to/api"
ALLOWED_HOSTS = frozenset({"dev.to"})
DEFAULT_TAGS = ("ai", "llm", "machinelearning", "agents", "rag")
MAX_BODY_CHARS = 6_000  # enough for pattern analysis; articles are never republished
DEFAULT_MIN_INTERVAL_SECONDS = 1.0
MAX_RETRY_AFTER_SECONDS = 30.0
DEFAULT_RETRY_AFTER_SECONDS = 5.0


class DevToPlatform:
    platform = Platform.DEVTO

    def __init__(
        self,
        tags: tuple[str, ...] = DEFAULT_TAGS,
        page_size: int = 30,
        *,
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._tags = tags
        self._page_size = page_size
        self._min_interval = min_interval_seconds
        self._sleep = sleep
        self._clock = clock
        self._last_request: float | None = None

    def _pace(self) -> None:
        if self._last_request is not None:
            wait = self._min_interval - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _get(self, context: FetchContext, path: str, params: dict[str, str | int] | None) -> Any:
        for attempt in (1, 2):
            self._pace()
            try:
                response = safe_get(
                    context.http,
                    f"{API}/{path}",
                    allowed_hosts=ALLOWED_HOSTS,
                    params=params,
                    resolver=context.resolver,
                )
            except FetchRateLimitedError as exc:
                if attempt == 2:
                    raise
                self._sleep(
                    min(exc.retry_after or DEFAULT_RETRY_AFTER_SECONDS, MAX_RETRY_AFTER_SECONDS)
                )
                continue
            return json.loads(response.content)
        raise AssertionError("unreachable")  # pragma: no cover

    def search_top_posts(self, context: FetchContext) -> list[PlatformPost]:
        days = max(1, math.ceil((context.now - context.since).total_seconds() / 86_400))
        found: dict[str, PlatformPost] = {}
        for tag in self._tags:
            articles = self._get(
                context, "articles", {"tag": tag, "top": days, "per_page": self._page_size}
            )
            for raw in articles:
                post = _to_post(raw, discovered_via=f"devto_tag:{tag}")
                if post is not None and post.created_at >= context.since:
                    found.setdefault(post.post_id, post)
        return list(found.values())

    def recent_posts(self, handle: str, context: FetchContext) -> list[PlatformPost]:
        articles = self._get(context, "articles", {"username": handle, "per_page": self._page_size})
        return [
            post
            for raw in articles
            if (post := _to_post(raw, discovered_via=f"devto_user:{handle}")) is not None
        ]

    def full_text(self, post: PlatformPost, context: FetchContext) -> str:
        if post.full_text_ref is None:
            return post.text
        article = self._get(context, f"articles/{post.full_text_ref}", None)
        body = str(article.get("body_markdown") or "")
        return f"{post.text}\n\n{body}"[:MAX_BODY_CHARS] if body else post.text


def _to_post(raw: dict[str, Any], *, discovered_via: str) -> PlatformPost | None:
    user = raw.get("user") or {}
    username = user.get("username")
    article_id = raw.get("id")
    published = raw.get("published_at")
    if not (username and article_id and published and raw.get("url")):
        return None
    description = plain_text(raw.get("description"), 500)
    return PlatformPost(
        platform=Platform.DEVTO,
        post_id=f"devto:{article_id}",
        url=str(raw["url"]),
        author_handle=str(username),
        author_name=str(user.get("name") or username),
        author_url=f"https://dev.to/{username}",
        text=f"{raw.get('title', '')}\n{description}".strip(),
        created_at=datetime.fromisoformat(str(published)),
        reactions=raw.get("public_reactions_count"),
        comments=raw.get("comments_count"),
        reposts=None,
        discovered_via=discovered_via,
        full_text_ref=str(article_id),
    )
