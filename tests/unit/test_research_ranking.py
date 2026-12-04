from datetime import UTC, datetime, timedelta

import pytest

from app.research.ranking import classify_topic, rank_source
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    ResearchSourceIn,
    ResearchTopic,
    RetrievalStatus,
    SourceType,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def source(
    title: str,
    summary: str = "",
    method: CollectionMethod = CollectionMethod.RSS,
    age_days: float | None = 1,
    **metadata: object,
) -> ResearchSourceIn:
    return ResearchSourceIn(
        source_type=SourceType.PRIMARY,
        source_url="https://example.com/x",
        source_title=title,
        summary=summary,
        publication_date=None if age_days is None else NOW - timedelta(days=age_days),
        collection_method=method,
        permission_status=PermissionStatus.PUBLIC_METADATA,
        retrieval_status=RetrievalStatus.RETRIEVED,
        metadata=metadata,  # type: ignore[arg-type]
    )


class TestClassifyTopic:
    @pytest.mark.parametrize(
        ("text", "topic"),
        [
            ("Building multi-agent systems with tool use and MCP", ResearchTopic.AGENTIC_AI),
            ("Hybrid search with embeddings and a reranker for RAG", ResearchTopic.RAG_VECTOR_DB),
            ("Quantization and KV cache tricks for faster inference", ResearchTopic.AI_ENGINEERING),
            ("A multimodal language model for reasoning", ResearchTopic.GENERATIVE_AI),
        ],
    )
    def test_labels_by_strongest_group(self, text: str, topic: ResearchTopic) -> None:
        assert classify_topic(text)[0] is topic

    def test_unrelated_text_is_not_relevant(self) -> None:
        assert classify_topic("Our holiday gift guide for gardeners") == (None, 0.0)

    def test_short_terms_need_a_word_boundary(self) -> None:
        assert classify_topic("fragment storage drag") == (None, 0.0)  # no "rag" hit

    def test_relevance_saturates(self) -> None:
        assert classify_topic("agent")[1] == pytest.approx(1 / 3)
        assert classify_topic("agent llm rag embedding mcp")[1] == 1.0


class TestRankSource:
    def test_sets_topic_reliability_and_bounded_score(self) -> None:
        ranked = rank_source(source("New agent SDK release", "open-source agent framework"), NOW)
        assert ranked.topic is ResearchTopic.AGENTIC_AI
        assert ranked.reliability_score == 90.0  # official feed prior
        assert ranked.research_score is not None
        assert 0 <= ranked.research_score <= 100

    def test_recency_decays_with_half_life(self) -> None:
        fresh = rank_source(source("agent llm rag", age_days=0), NOW).research_score or 0
        week_old = rank_source(source("agent llm rag", age_days=6), NOW).research_score or 0
        undated = rank_source(source("agent llm rag", age_days=None), NOW).research_score or 0
        assert fresh - week_old == pytest.approx(20 * (1 - 0.25), abs=0.01)
        assert undated < week_old

    def test_future_dates_count_as_fresh_not_bonus(self) -> None:
        future = rank_source(source("agent llm rag", age_days=-2), NOW).research_score
        fresh = rank_source(source("agent llm rag", age_days=0), NOW).research_score
        assert future == fresh

    def test_community_signal_raises_repo_reliability(self) -> None:
        popular = rank_source(
            source("agent", method=CollectionMethod.GITHUB_API, stars=20_000), NOW
        )
        new = rank_source(source("agent", method=CollectionMethod.GITHUB_API, stars=0), NOW)
        assert popular.reliability_score == 90.0
        assert new.reliability_score == 40.0

    def test_huggingface_reliability_uses_likes(self) -> None:
        model = rank_source(source("llm", method=CollectionMethod.HUGGINGFACE_API, likes=999), NOW)
        assert model.reliability_score == pytest.approx(90.0, abs=0.1)

    def test_preprints_rank_below_official_feeds_all_else_equal(self) -> None:
        paper = rank_source(source("agent llm rag", method=CollectionMethod.ARXIV_API), NOW)
        lab = rank_source(source("agent llm rag", method=CollectionMethod.RSS), NOW)
        assert paper.reliability_score == 60.0
        assert (lab.reliability_score or 0) > (paper.reliability_score or 0)

    def test_unknown_method_gets_baseline_reliability(self) -> None:
        manual = rank_source(source("agent", method=CollectionMethod.MANUAL_URL), NOW)
        assert manual.reliability_score == 40.0
