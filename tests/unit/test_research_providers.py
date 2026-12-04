import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from app.core.exceptions import FetchError
from app.research.ingestion import FetchContext
from app.research.providers.arxiv import ArxivProvider
from app.research.providers.github import GitHubProvider
from app.research.providers.huggingface import HuggingFaceProvider
from app.research.providers.rss import Feed, RssProvider
from app.schemas.research import CollectionMethod, PermissionStatus

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def context(handler: Callable[[httpx.Request], httpx.Response], limit: int = 5) -> FetchContext:
    return FetchContext(
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        now=NOW,
        since=NOW - timedelta(days=7),
        limit=limit,
        resolver=lambda host, port: ["93.184.215.14"],
    )


class TestGitHub:
    def test_queries_each_topic_and_dedupes(self) -> None:
        seen: list[httpx.Request] = []
        repo = {
            "html_url": "https://github.com/org/agent-kit",
            "full_name": "org/agent-kit",
            "description": "An agent framework",
            "stargazers_count": 420,
            "forks_count": 12,
            "language": "Python",
            "topics": ["llm", "ai-agents"],
            "created_at": "2026-12-01T09:00:00Z",
            "pushed_at": "2026-12-03T09:00:00Z",
        }

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"items": [repo]})

        sources = GitHubProvider(token=SecretStr("ghs_test"), topics=("llm", "ai-agents")).fetch(
            context(handler)
        )
        assert len(sources) == 1  # same repo returned for both topics
        assert len(seen) == 2
        query = seen[0].url.params["q"]
        assert query == "topic:llm created:>2026-11-27 stars:>=20"
        assert seen[0].url.params["sort"] == "stars"
        assert seen[0].headers["authorization"] == "Bearer ghs_test"
        source = sources[0]
        assert source.collection_method is CollectionMethod.GITHUB_API
        assert source.metadata["stars"] == 420
        assert source.publication_date == datetime(2026, 12, 1, 9, tzinfo=UTC)

    def test_no_token_sends_no_auth_header(self) -> None:
        headers: list[httpx.Headers] = []

        def handler(request: httpx.Request) -> httpx.Response:
            headers.append(request.headers)
            return httpx.Response(200, json={"items": []})

        GitHubProvider(topics=("llm",)).fetch(context(handler))
        assert "authorization" not in headers[0]


def test_huggingface_maps_trending_models_and_skips_private() -> None:
    models = [
        {
            "id": "org/agent-7b",
            "likes": 300,
            "downloads": 9000,
            "trendingScore": 50,
            "pipeline_tag": "text-generation",
            "tags": ["llm", "agent", 3],
            "createdAt": "2026-12-02T00:00:00.000Z",
        },
        {"id": "org/secret", "private": True},
        {"no_id": True},
    ]
    sources = HuggingFaceProvider().fetch(context(lambda r: httpx.Response(200, json=models)))
    assert [s.source_url for s in sources] == ["https://huggingface.co/org/agent-7b"]
    assert sources[0].summary == "text-generation; tags: llm, agent"
    assert sources[0].metadata["likes"] == 300


ARXIV_FEED = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2612.00001v1</id><title>Agentic RAG</title>
<summary>We study retrieval agents.</summary><published>2026-12-03T00:00:00Z</published>
<author><name>A. Researcher</name></author><author><name>B. Author</name></author>
<arxiv:primary_category term="cs.CL"/>
<link rel="alternate" href="http://arxiv.org/abs/2612.00001v1"/></entry>
<entry><id>http://arxiv.org/abs/2601.00002v1</id><title>Old</title>
<published>2026-01-01T00:00:00Z</published><link href="http://arxiv.org/abs/2601.00002v1"/></entry>
</feed>"""


def test_arxiv_parses_recent_papers_with_canonical_abstract_links() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=ARXIV_FEED)

    sources = ArxivProvider().fetch(context(handler))
    assert len(requests) == 1  # one request per run (arXiv terms)
    assert requests[0].url.params["sortBy"] == "submittedDate"
    (paper,) = sources  # the January paper is outside the window
    assert paper.source_url == "https://arxiv.org/abs/2612.00001"
    assert paper.metadata["authors"] == ["A. Researcher", "B. Author"]
    assert paper.metadata["primary_category"] == "cs.CL"
    assert paper.permission_status is PermissionStatus.PUBLIC_LICENSE


def rss(*items: tuple[str, str]) -> bytes:
    body = "".join(
        f"<item><title>{t}</title><link>https://lab.example/{t}</link><pubDate>{d}</pubDate></item>"
        for t, d in items
    )
    return f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'.encode()


FEEDS = (
    Feed("Lab A", "https://a.example/feed", frozenset({"a.example"})),
    Feed("Lab B", "https://b.example/feed", frozenset({"b.example"})),
)


class TestRss:
    def test_recent_entries_newest_first_and_limited(self) -> None:
        xml = rss(
            ("old", "Mon, 01 Jan 2026 00:00:00 GMT"),
            ("mid", "Tue, 02 Dec 2026 00:00:00 GMT"),
            ("new", "Wed, 03 Dec 2026 00:00:00 GMT"),
        )
        sources = RssProvider(FEEDS[:1]).fetch(
            context(lambda r: httpx.Response(200, content=xml), limit=1)
        )
        assert [s.source_title for s in sources] == ["new"]
        assert sources[0].publisher == "Lab A"
        assert sources[0].collection_method is CollectionMethod.RSS

    def test_one_failing_feed_is_skipped(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "a.example":
                return httpx.Response(500)
            return httpx.Response(200, content=rss(("ok", "Wed, 03 Dec 2026 00:00:00 GMT")))

        sources = RssProvider(FEEDS).fetch(context(handler))
        assert [s.publisher for s in sources] == ["Lab B"]

    def test_all_feeds_failing_raises(self) -> None:
        with pytest.raises(FetchError, match="Every configured feed failed"):
            RssProvider(FEEDS).fetch(context(lambda r: httpx.Response(503)))

    def test_feed_redirect_off_allowlist_is_refused(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "a.example":
                return httpx.Response(302, headers={"location": "https://evil.example/feed"})
            return httpx.Response(200, content=json.dumps({}).encode())

        with pytest.raises(FetchError):
            RssProvider(FEEDS[:1]).fetch(context(handler))
