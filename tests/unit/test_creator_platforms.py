from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.core.exceptions import FetchRateLimitedError
from app.research.creators.bluesky import OPT_OUT_LABEL, BlueskyPlatform
from app.research.creators.devto import DevToPlatform
from app.research.ingestion import FetchContext
from app.schemas.research import Platform

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def context(handler: Callable[[httpx.Request], httpx.Response]) -> FetchContext:
    return FetchContext(
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        now=NOW,
        since=NOW - timedelta(hours=48),
        limit=20,
        resolver=lambda host, port: ["93.184.215.14"],
    )


def bsky_post(
    rkey: str,
    handle: str = "ada.bsky.social",
    hours_ago: float = 5,
    *,
    reply: bool = False,
    author_labels: list[dict[str, str]] | None = None,
    post_labels: list[dict[str, str]] | None = None,
    quotes: int | None = 2,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "text": f"Building agents with tool use {rkey}",
        "createdAt": (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z"),
    }
    if reply:
        record["reply"] = {"parent": {}}
    return {
        "uri": f"at://did:plc:x/app.bsky.feed.post/{rkey}",
        "author": {"handle": handle, "displayName": "Ada", "labels": author_labels or []},
        "record": record,
        "labels": post_labels or [],
        "likeCount": 40,
        "replyCount": 5,
        "repostCount": 3,
        "quoteCount": quotes,
    }


class TestBluesky:
    def test_search_maps_posts_and_filters(self) -> None:
        requests: list[httpx.Request] = []
        posts = [
            bsky_post("ok"),
            bsky_post("reply", reply=True),
            bsky_post(
                "optout", handle="private.bsky.social", author_labels=[{"val": OPT_OUT_LABEL}]
            ),
            bsky_post("nsfw", post_labels=[{"val": "porn"}]),
            bsky_post("old", hours_ago=72),
            {"uri": "at://broken"},  # missing fields
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"posts": posts})

        found = BlueskyPlatform(queries=("AI agents",)).search_top_posts(context(handler))
        assert [p.post_id.rsplit("/", 1)[-1] for p in found] == ["ok"]
        post = found[0]
        assert post.url == "https://bsky.app/profile/ada.bsky.social/post/ok"
        assert (post.reactions, post.comments, post.reposts) == (40, 5, 5)  # reposts + quotes
        assert post.platform is Platform.BLUESKY
        params = requests[0].url.params
        assert (params["sort"], params["lang"], params["since"]) == (
            "top",
            "en",
            "2026-12-02T12:00:00Z",
        )
        assert requests[0].url.host == "api.bsky.app"

    def test_missing_repost_and_quote_counts_stay_none(self) -> None:
        raw = bsky_post("n", quotes=None)
        raw.pop("repostCount")
        found = BlueskyPlatform(queries=("q",)).search_top_posts(
            context(lambda r: httpx.Response(200, json={"posts": [raw]}))
        )
        assert found[0].reposts is None

    def test_author_feed_skips_reposts_and_other_authors(self) -> None:
        feed = {
            "feed": [
                {"post": bsky_post("mine", hours_ago=100)},
                {
                    "post": bsky_post("boosted", handle="other.bsky.social"),
                    "reason": {"$type": "repost"},
                },
                {"post": bsky_post("theirs", handle="other.bsky.social")},
            ]
        }
        posts = BlueskyPlatform().recent_posts(
            "ada.bsky.social", context(lambda r: httpx.Response(200, json=feed))
        )
        assert [p.post_id.rsplit("/", 1)[-1] for p in posts] == [
            "mine"
        ]  # old posts kept (baseline)

    def test_full_text_is_the_post_text(self) -> None:
        post = BlueskyPlatform(queries=("q",)).search_top_posts(
            context(lambda r: httpx.Response(200, json={"posts": [bsky_post("x")]}))
        )[0]
        assert (
            BlueskyPlatform().full_text(post, context(lambda r: httpx.Response(500))) == post.text
        )


def article(article_id: int, username: str = "grace", hours_ago: float = 10) -> dict[str, Any]:
    return {
        "id": article_id,
        "title": f"Agent memory patterns {article_id}",
        "description": "<p>How we built RAG memory</p>",
        "url": f"https://dev.to/{username}/post-{article_id}",
        "published_at": (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z"),
        "public_reactions_count": 30,
        "comments_count": 4,
        "user": {"username": username, "name": "Grace"},
    }


class Clock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


class TestDevTo:
    def test_top_articles_map_and_dedupe_across_tags(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=[article(1), article(2, hours_ago=80)])

        clock = Clock()
        platform = DevToPlatform(tags=("ai", "llm"), sleep=clock.sleep, clock=clock.now)
        found = platform.search_top_posts(context(handler))
        assert [p.post_id for p in found] == ["devto:1"]
        post = found[0]
        assert (post.reactions, post.comments, post.reposts) == (30, 4, None)
        assert post.text == "Agent memory patterns 1\nHow we built RAG memory"
        assert requests[0].url.params["top"] == "2"
        assert clock.sleeps == [1.0]  # second request paced

    def test_rate_limit_is_retried_once_after_retry_after(self) -> None:
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            if len(calls) == 1:
                return httpx.Response(429, headers={"retry-after": "3"})
            return httpx.Response(200, json=[article(5)])

        clock = Clock()
        posts = DevToPlatform(sleep=clock.sleep, clock=clock.now).recent_posts(
            "grace", context(handler)
        )
        assert [p.post_id for p in posts] == ["devto:5"]
        assert 3.0 in clock.sleeps

    def test_persistent_rate_limit_raises(self) -> None:
        clock = Clock()
        platform = DevToPlatform(sleep=clock.sleep, clock=clock.now)
        with pytest.raises(FetchRateLimitedError):
            platform.recent_posts("grace", context(lambda r: httpx.Response(429)))
        assert 5.0 in clock.sleeps  # default wait when Retry-After is absent

    def test_full_text_fetches_body_and_truncates(self) -> None:
        clock = Clock()
        platform = DevToPlatform(sleep=clock.sleep, clock=clock.now)
        post = platform.recent_posts(
            "grace", context(lambda r: httpx.Response(200, json=[article(9)]))
        )[0]
        body = {"body_markdown": "x" * 10_000}
        text = platform.full_text(post, context(lambda r: httpx.Response(200, json=body)))
        assert text.startswith("Agent memory patterns 9")
        assert len(text) == 6_000

    def test_full_text_without_body_falls_back(self) -> None:
        clock = Clock()
        platform = DevToPlatform(sleep=clock.sleep, clock=clock.now)
        post = platform.recent_posts(
            "grace", context(lambda r: httpx.Response(200, json=[article(9)]))
        )[0]
        assert (
            platform.full_text(post, context(lambda r: httpx.Response(200, json={}))) == post.text
        )

    def test_incomplete_articles_are_skipped(self) -> None:
        clock = Clock()
        platform = DevToPlatform(sleep=clock.sleep, clock=clock.now)
        posts = platform.recent_posts(
            "grace", context(lambda r: httpx.Response(200, json=[{"id": 1}]))
        )
        assert posts == []


def test_devto_full_text_without_reference_returns_text() -> None:
    from dataclasses import replace

    clock = Clock()
    platform = DevToPlatform(sleep=clock.sleep, clock=clock.now)
    post = platform.recent_posts(
        "grace", context(lambda r: httpx.Response(200, json=[article(9)]))
    )[0]
    unreferenced = replace(post, full_text_ref=None)
    assert platform.full_text(unreferenced, context(lambda r: httpx.Response(500))) == post.text
