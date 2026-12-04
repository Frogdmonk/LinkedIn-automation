"""Repository round-trips through the real Supabase REST API.

Every row created here is marked as sample or test data and deleted in teardown.
Skipped when the database is not configured (CI).
"""

import secrets
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from supabase import Client

from app.core.config import Feature, load_settings
from app.database.client import create_supabase_client
from app.database.repositories.creators import CreatorRepository
from app.database.repositories.research import ResearchRepository
from app.database.repositories.usage import UsageRepository
from app.schemas.creator import CreatorCategory, CreatorIn
from app.schemas.llm import LLMProvider, LLMUsageRecord, RequestStatus
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    Platform,
    PostAccessMethod,
    ProvenanceStatus,
    ResearchPostIn,
    ResearchSourceIn,
    RetrievalStatus,
    SourceType,
)

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE]:
    pytest.skip("database not configured", allow_module_level=True)

RUN = secrets.token_hex(6)  # makes every test row unique and easy to clean up


@pytest.fixture(scope="module")
def client() -> Client:
    return create_supabase_client(_settings)


def sample_post(text: str, url: str | None = None) -> ResearchPostIn:
    return ResearchPostIn(
        content=f"{text} [{RUN}]",
        source_url=url,
        access_method=PostAccessMethod.USER_TEXT,
        provenance_status=ProvenanceStatus.USER_PROVIDED,
        is_sample=True,
    )


@pytest.fixture
def research(client: Client) -> Generator[ResearchRepository]:
    yield ResearchRepository(client)
    client.table("research_posts").delete().like("content", f"%[{RUN}]%").execute()
    client.table("research_sources").delete().like("canonical_url", f"%{RUN}%").execute()


def test_posts_are_deduplicated_across_batches_and_keys(research: ResearchRepository) -> None:
    first = research.insert_new_posts(
        [
            sample_post("Evaluating retrieval augmented generation", f"https://ex.com/{RUN}/1"),
            sample_post("Agent reliability needs tracing"),
        ]
    )
    assert first.inserted == 2

    again = research.insert_new_posts(
        [
            sample_post("Evaluating retrieval augmented generation"),  # same text
            sample_post("Completely new angle on evals", f"https://ex.com/{RUN}/1/"),  # same URL
            sample_post("A genuinely new post about MCP servers"),
        ]
    )
    assert again.submitted == 3
    assert again.inserted == 1
    assert again.skipped_duplicates == 2


def test_full_text_search_finds_posts_and_hides_samples(research: ResearchRepository) -> None:
    research.insert_new_posts([sample_post(f"Vectorstore{RUN} benchmarks for hybrid search")])
    hits = research.search_posts(f"vectorstore{RUN}", include_samples=True)
    assert any(f"[{RUN}]" in h.content for h in hits)
    assert research.search_posts(f"vectorstore{RUN}") == []  # samples excluded by default


def test_sources_upsert_by_canonical_url(research: ResearchRepository) -> None:
    url = f"https://www.example.org/{RUN}/paper?utm_source=feed"
    common = {
        "source_type": SourceType.PEER_REVIEWED,
        "collection_method": CollectionMethod.ARXIV_API,
        "permission_status": PermissionStatus.PUBLIC_LICENSE,
        "retrieval_status": RetrievalStatus.RETRIEVED,
    }
    first = research.upsert_sources([ResearchSourceIn(source_url=url, source_title="v1", **common)])
    second = research.upsert_sources(
        [
            ResearchSourceIn(
                source_url=f"https://example.org/{RUN}/paper", source_title="v2", **common
            )
        ]
    )
    assert list(first.values()) == list(second.values())  # same row, refreshed


def test_creators_round_trip(client: Client) -> None:
    repo = CreatorRepository(client)
    url = f"https://linkedin.com/in/test-{RUN}"
    creator = CreatorIn(
        display_name=f"Test Creator {RUN}",
        profile_url=url,
        platform=Platform.OTHER,
        categories=frozenset({CreatorCategory.AGENTIC_AI, CreatorCategory.RAG_VECTOR_DB}),
        discovery_source="integration_test",
        relevance_score=99.5,
        is_sample=True,
    )
    try:
        ids = repo.upsert_creators([creator, creator])  # duplicate input collapsed
        assert list(ids) == [url]
        listed = {c.profile_url: c for c in repo.list_creators(limit=100)}
        assert listed[url].categories == creator.categories
        assert listed[url].relevance_score == 99.5
    finally:
        client.table("creators").delete().eq("profile_url", url).execute()


def test_usage_ledger_totals(client: Client) -> None:
    repo = UsageRepository(client)
    task = f"integration-test-{RUN}"
    since = datetime.now(UTC) - timedelta(seconds=5)
    try:
        for tokens in (100, 250):
            repo.record(
                LLMUsageRecord(
                    provider=LLMProvider.OPENROUTER,
                    model="test/model:free",
                    task_name=task,
                    request_status=RequestStatus.SUCCESS,
                    duration_ms=12,
                    input_tokens=tokens,
                    output_tokens=10,
                )
            )
        totals = {t.provider: t for t in repo.totals_since(since)}
        assert totals[LLMProvider.OPENROUTER].requests >= 2
        assert totals[LLMProvider.OPENROUTER].input_tokens >= 350
        with pytest.raises(ValueError, match="timezone-aware"):
            repo.totals_since(datetime(2026, 1, 1))  # noqa: DTZ001 - naive on purpose
    finally:
        client.table("llm_usage").delete().eq("task_name", task).execute()


def test_platform_posts_upsert_refreshes_metrics(
    research: ResearchRepository, client: Client
) -> None:
    def snapshot(likes: int) -> ResearchPostIn:
        return ResearchPostIn(
            content=f"Agent eval lessons [{RUN}]",
            platform=Platform.BLUESKY,
            platform_post_id=f"at://test/{RUN}",
            source_url=f"https://bsky.app/profile/test/post/{RUN}",
            access_method=PostAccessMethod.PUBLIC_API,
            provenance_status=ProvenanceStatus.PUBLIC_API,
            reactions=likes,
            metrics_observed_at=datetime.now(UTC),
            engagement_score=0.5,
            engagement_method="engagement-v1; test",
            is_sample=True,
        )

    assert research.upsert_platform_posts([snapshot(10)]) == 1
    assert research.upsert_platform_posts([snapshot(25)]) == 1  # same post, newer metrics
    rows = (
        client.table("research_posts")
        .select("reactions,platform")
        .eq("platform_post_id", f"at://test/{RUN}")
        .execute()
        .data
    )
    assert rows == [{"reactions": 25, "platform": "bluesky"}]


def test_retention_purges_only_stale_public_api_rows(
    research: ResearchRepository, client: Client
) -> None:
    from app.database.repositories.creators import CreatorRepository as Creators

    old = datetime.now(UTC) - timedelta(days=60)

    def platform_post(suffix: str, observed: datetime) -> ResearchPostIn:
        return ResearchPostIn(
            content=f"Retention check {suffix} [{RUN}]",
            platform=Platform.BLUESKY,
            platform_post_id=f"at://retention/{RUN}/{suffix}",
            access_method=PostAccessMethod.PUBLIC_API,
            provenance_status=ProvenanceStatus.PUBLIC_API,
            reactions=1,
            metrics_observed_at=observed,
            is_sample=True,
        )

    research.upsert_platform_posts(
        [platform_post("stale", old), platform_post("fresh", datetime.now(UTC))]
    )
    cutoff = datetime.now(UTC) - timedelta(days=30)
    assert research.purge_platform_posts(cutoff) >= 1
    remaining = (
        client.table("research_posts")
        .select("platform_post_id")
        .like("content", f"%[{RUN}]%")
        .execute()
        .data
    )
    assert remaining == [{"platform_post_id": f"at://retention/{RUN}/fresh"}]
    assert Creators(client).purge_stale_creators(datetime(2000, 1, 1, tzinfo=UTC)) == 0


def test_content_features_cache_round_trip(research: ResearchRepository) -> None:
    research.upsert_platform_posts(
        [
            ResearchPostIn(
                content=f"Feature cache check [{RUN}]",
                platform=Platform.DEVTO,
                platform_post_id=f"devto:features-{RUN}",
                access_method=PostAccessMethod.PUBLIC_API,
                provenance_status=ProvenanceStatus.PUBLIC_API,
                post_date=datetime.now(UTC),
                reactions=12,
                metrics_observed_at=datetime.now(UTC),
                is_sample=True,
            )
        ]
    )
    since = datetime.now(UTC) - timedelta(hours=1)
    assert all(f"[{RUN}]" not in p.content for p in research.posts_for_analysis(since))
    (post,) = [
        p
        for p in research.posts_for_analysis(since, include_samples=True)
        if f"[{RUN}]" in p.content
    ]
    assert post.content_features is None
    features = {
        "hook_style": "question",
        "structure": "listicle",
        "devices": [],
        "cta_style": "none",
    }
    research.save_content_features(post.id, features)
    (reloaded,) = [
        p for p in research.posts_for_analysis(since, include_samples=True) if p.id == post.id
    ]
    assert reloaded.content_features == features


def test_pattern_replace_and_list_preserving_real_patterns(client: Client) -> None:
    from app.database.repositories.patterns import PatternRepository
    from app.schemas.content import ContentPatternIn

    repo = PatternRepository(client)
    snapshot = repo.list_patterns(limit=100)
    test_pattern = ContentPatternIn(
        pattern_name=f"test:{RUN}",
        description="integration test pattern",
        topic="agentic_ai",
        evidence_count=2,
        supporting_source_ids=[],
        confidence_score=0.99,
        last_observed_at=datetime.now(UTC),
    )
    try:
        assert repo.replace_patterns([test_pattern]) == 1
        listed = repo.list_patterns(limit=100)
        assert [p.pattern_name for p in listed] == [f"test:{RUN}"]  # everything else replaced
        assert repo.list_patterns(topic="rag_vector_db") == []
        assert repo.replace_patterns([]) == 0
        assert repo.list_patterns() == []
    finally:
        repo.replace_patterns(
            [ContentPatternIn.model_validate(p.model_dump(exclude={"id"})) for p in snapshot]
        )
    assert len(repo.list_patterns(limit=100)) == len(snapshot)
