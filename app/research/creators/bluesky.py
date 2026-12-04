"""Bluesky via the public AppView (no auth). See D-017.

- `searchPosts` with `sort=top`, `since` and `lang=en` gives the window's best posts. It
  answers unauthenticated on `api.bsky.app` but returns 403 on `public.api.bsky.app`.
- `getAuthorFeed` with `filter=posts_no_replies` gives an author's recent posts.
- Opt-out: authors labelled `!no-unauthenticated` asked that logged-out apps neither show
  nor index their content, so they are skipped. Posts carrying moderation labels are also
  skipped.
- Metrics: reactions = likes, comments = replies, reposts = reposts + quotes. No views.
"""

import json
from datetime import datetime
from typing import Any

from app.core.http import safe_get
from app.research.creators.base import PlatformPost
from app.research.ingestion import FetchContext
from app.schemas.research import Platform

APPVIEW = "https://api.bsky.app/xrpc"
ALLOWED_HOSTS = frozenset({"api.bsky.app"})
OPT_OUT_LABEL = "!no-unauthenticated"
DEFAULT_QUERIES = (
    "AI agents",
    "agentic AI",
    "LLM",
    "RAG retrieval",
    "generative AI",
    "MCP server",
    "AI engineering",
)
MAX_LIMIT = 100


class BlueskyPlatform:
    platform = Platform.BLUESKY

    def __init__(self, queries: tuple[str, ...] = DEFAULT_QUERIES, page_size: int = 50) -> None:
        self._queries = queries
        self._page_size = min(page_size, MAX_LIMIT)

    def _get(self, context: FetchContext, method: str, params: dict[str, str | int]) -> Any:
        response = safe_get(
            context.http,
            f"{APPVIEW}/{method}",
            allowed_hosts=ALLOWED_HOSTS,
            params=params,
            resolver=context.resolver,
        )
        return json.loads(response.content)

    def search_top_posts(self, context: FetchContext) -> list[PlatformPost]:
        found: dict[str, PlatformPost] = {}
        since = context.since.strftime("%Y-%m-%dT%H:%M:%SZ")
        for query in self._queries:
            data = self._get(
                context,
                "app.bsky.feed.searchPosts",
                {"q": query, "sort": "top", "since": since, "lang": "en", "limit": self._page_size},
            )
            for raw in data.get("posts", []):
                post = _to_post(raw, discovered_via=f"bluesky_search:{query}")
                if post is not None and post.created_at >= context.since:
                    found.setdefault(post.post_id, post)
        return list(found.values())

    def recent_posts(self, handle: str, context: FetchContext) -> list[PlatformPost]:
        data = self._get(
            context,
            "app.bsky.feed.getAuthorFeed",
            {"actor": handle, "filter": "posts_no_replies", "limit": MAX_LIMIT},
        )
        posts = []
        for item in data.get("feed", []):
            if "reason" in item:  # a repost of someone else's post
                continue
            post = _to_post(item.get("post", {}), discovered_via=f"bluesky_feed:{handle}")
            if post is not None and post.author_handle == handle:
                posts.append(post)
        return posts

    def full_text(self, post: PlatformPost, context: FetchContext) -> str:
        return post.text  # Bluesky posts are short and arrive complete


def _to_post(raw: dict[str, Any], *, discovered_via: str) -> PlatformPost | None:
    author = raw.get("author") or {}
    record = raw.get("record") or {}
    handle = author.get("handle")
    uri = raw.get("uri")
    created = record.get("createdAt")
    if not (handle and uri and created and record.get("text")):
        return None
    if "reply" in record:  # original posts only
        return None
    if any(label.get("val") == OPT_OUT_LABEL for label in author.get("labels") or []):
        return None
    if raw.get("labels"):  # moderation labels on the post itself
        return None
    reposts = raw.get("repostCount")
    quotes = raw.get("quoteCount")
    return PlatformPost(
        platform=Platform.BLUESKY,
        post_id=str(uri),
        url=f"https://bsky.app/profile/{handle}/post/{str(uri).rsplit('/', 1)[-1]}",
        author_handle=str(handle),
        author_name=str(author.get("displayName") or handle),
        author_url=f"https://bsky.app/profile/{handle}",
        text=str(record["text"]),
        created_at=datetime.fromisoformat(str(created)),
        reactions=raw.get("likeCount"),
        comments=raw.get("replyCount"),
        reposts=None if reposts is None and quotes is None else (reposts or 0) + (quotes or 0),
        discovered_via=discovered_via,
    )
