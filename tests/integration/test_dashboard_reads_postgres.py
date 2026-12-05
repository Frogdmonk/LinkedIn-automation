"""Dashboard read queries against the real database (read-only: nothing is written).

Assertions check consistency between queries, not fixed numbers, because the research
corpus changes daily. Skipped when the database is not configured.
"""

from datetime import UTC, datetime, timedelta

import pytest
from postgrest.types import CountMethod

from app.core.config import Feature, load_settings
from app.database.client import create_supabase_client
from app.database.repositories.creators import CreatorRepository
from app.database.repositories.insights import InsightsRepository
from app.database.repositories.research import ResearchRepository
from app.schemas.research import CollectionMethod, ResearchTopic

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE]:
    pytest.skip("database not configured", allow_module_level=True)
CLIENT = create_supabase_client(_settings)
NOW = datetime.now(UTC)


def test_corpus_size_matches_exact_counts() -> None:
    size = InsightsRepository(CLIENT).corpus_size()
    exact = (
        CLIENT.table("research_sources").select("id", count=CountMethod.exact, head=True).execute()
    )
    assert size.research_sources == exact.count
    assert min(size.research_posts, size.creators) >= 0


def test_recent_runs_are_newest_first_and_bounded() -> None:
    runs = InsightsRepository(CLIENT).recent_runs(NOW - timedelta(days=30), limit=500)
    assert len(runs) <= 10
    assert [r.started_at for r in runs] == sorted((r.started_at for r in runs), reverse=True)
    assert all(r.started_at >= NOW - timedelta(days=30) for r in runs)


def test_top_posts_page_and_total() -> None:
    research = ResearchRepository(CLIENT)
    first, total = research.top_posts(limit=3)
    assert len(first) <= 3 <= total or len(first) == total
    scored = [p.engagement_score for p in first if p.engagement_score is not None]
    assert scored == sorted(scored, reverse=True)
    second, again = research.top_posts(offset=3, limit=3)
    assert again == total
    assert not {p.id for p in first} & {p.id for p in second}


def test_topic_counts_cover_every_topic() -> None:
    counts = ResearchRepository(CLIENT).topic_counts(NOW - timedelta(days=7), NOW)
    assert set(counts) == set(ResearchTopic)
    assert all(n >= 0 for n in counts.values())
    empty = ResearchRepository(CLIENT).topic_counts(
        NOW + timedelta(days=1), NOW + timedelta(days=2)
    )
    assert set(empty.values()) == {0}


def test_sources_can_be_filtered_by_collection_method() -> None:
    research = ResearchRepository(CLIENT)
    repos = research.top_sources(
        NOW - timedelta(days=30), limit=5, methods=[CollectionMethod.GITHUB_API]
    )
    assert all("github.com" in s.url for s in repos)


def test_creators_include_post_counts_in_one_query() -> None:
    creators = CreatorRepository(CLIENT).list_creators(limit=5)
    for creator in creators:
        exact = (
            CLIENT.table("research_posts")
            .select("id", count=CountMethod.exact, head=True)
            .eq("creator_id", str(creator.id))
            .execute()
        )
        assert creator.post_count == exact.count
