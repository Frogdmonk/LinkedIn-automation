from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.core.exceptions import FetchError
from app.research.ingestion import FetchContext
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    ResearchSourceIn,
    RetrievalStatus,
    SourceType,
)
from app.services.research_service import run_topic_discovery, select_diverse

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, tzinfo=UTC)
CONTEXT = FetchContext(http=httpx.Client(), now=NOW, since=NOW - timedelta(days=7), limit=10)


def item(
    title: str, method: CollectionMethod = CollectionMethod.RSS, n: int = 0
) -> ResearchSourceIn:
    return ResearchSourceIn(
        source_type=SourceType.PRIMARY,
        source_url=f"https://example.com/{method.value}/{n}/{title.replace(' ', '-')}",
        source_title=title,
        publication_date=NOW - timedelta(days=1),
        collection_method=method,
        permission_status=PermissionStatus.PUBLIC_METADATA,
        retrieval_status=RetrievalStatus.RETRIEVED,
    )


class StaticProvider:
    def __init__(
        self, name: str, items: Sequence[ResearchSourceIn] = (), error: Exception | None = None
    ) -> None:
        self.name = name
        self._items = list(items)
        self._error = error

    def fetch(self, context: FetchContext) -> list[ResearchSourceIn]:
        if self._error:
            raise self._error
        return self._items


class MemoryStore:
    def __init__(self) -> None:
        self.saved: list[ResearchSourceIn] = []

    def upsert_sources(self, sources: Sequence[ResearchSourceIn]) -> dict[str, object]:
        self.saved = list(sources)
        return {s.source_url: i for i, s in enumerate(sources)}


def test_ranks_filters_off_topic_and_stores() -> None:
    store = MemoryStore()
    report = run_topic_discovery(
        [
            StaticProvider(
                "rss", [item("New agent framework for LLM tool use"), item("Holiday baking tips")]
            )
        ],
        store,
        CONTEXT,
        max_sources=10,
    )
    assert report.relevant == 1
    assert report.stored == 1
    assert store.saved[0].topic is not None
    assert store.saved[0].research_score is not None


def test_failing_provider_is_reported_not_fatal() -> None:
    store = MemoryStore()
    report = run_topic_discovery(
        [
            StaticProvider("broken", error=FetchError("HTTP 503")),
            StaticProvider("rss", [item("agent llm")]),
        ],
        store,
        CONTEXT,
        max_sources=5,
    )
    outcomes = {o.provider: o for o in report.outcomes}
    assert outcomes["broken"].error == "HTTP 503"
    assert outcomes["rss"].fetched == 1
    assert report.stored == 1


def test_every_provider_failing_raises() -> None:
    with pytest.raises(FetchError, match="Every research provider failed"):
        run_topic_discovery(
            [
                StaticProvider("a", error=FetchError("x")),
                StaticProvider("b", error=FetchError("y")),
            ],
            MemoryStore(),
            CONTEXT,
            max_sources=5,
        )


def test_select_diverse_caps_each_provider_share() -> None:
    papers = [item("agent llm rag embedding", CollectionMethod.ARXIV_API, i) for i in range(10)]
    labs = [item("agent", CollectionMethod.RSS, i) for i in range(10)]
    ranked = [s.model_copy(update={"research_score": 90.0}) for s in papers] + [
        s.model_copy(update={"research_score": 50.0}) for s in labs
    ]
    chosen = select_diverse(ranked, 10)
    assert len(chosen) == 8  # 4 papers (40% cap) + 4 lab posts (40% cap)
    assert sum(s.collection_method is CollectionMethod.ARXIV_API for s in chosen) == 4
    assert chosen[0].research_score == 90.0  # still score-ordered


def test_select_diverse_respects_limit() -> None:
    mixed = [
        item("agent", method, i).model_copy(update={"research_score": float(i)})
        for i, method in enumerate(list(CollectionMethod)[:5] * 4)
    ]
    assert len(select_diverse(mixed, 3)) == 3


def test_apply_retention_uses_cutoff_for_both_stores() -> None:
    from app.services.research_service import apply_retention

    cutoffs: list[datetime] = []

    class Store:
        def purge_platform_posts(self, older_than: datetime) -> int:
            cutoffs.append(older_than)
            return 4

        def purge_stale_creators(self, older_than: datetime) -> int:
            cutoffs.append(older_than)
            return 1

    store = Store()
    report = apply_retention(store, store, now=NOW, days=30)
    assert (report.posts_purged, report.creators_purged) == (4, 1)
    assert cutoffs == [NOW - timedelta(days=30)] * 2
