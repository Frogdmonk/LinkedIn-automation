from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.agents.post_judge import ClaimCheck, JudgeReport, RubricScores
from app.schemas.generation import BriefFact, ContentFormat, PostDraft, ResearchBrief
from app.services.originality import ShingleOriginalityChecker, shingles, similarity
from app.services.post_validation import (
    PostValidationService,
    grounding_issues,
    is_supported,
    research_support,
    significant_numbers,
    style_issues,
)

pytestmark = pytest.mark.unit

SOURCE = uuid4()
BRIEF = ResearchBrief(
    topic="Fine-tuning on agent traces",
    angle="Production logs close the gap",
    content_format=ContentFormat.TECHNICAL_EXPLAINER,
    facts=[
        BriefFact(statement="The team cut inference cost by 83%.", source_ids=[SOURCE]),
        BriefFact(statement="GLM 5.3 Flash nearly matches GPT-6.1 Sol.", source_ids=[SOURCE]),
    ],
    inferences=["Open models can be production-grade."],
    opinions=["Teams should mine their own traces."],
    source_ids=[SOURCE],
)
OPINION = BRIEF.model_copy(update={"facts": [], "inferences": [], "opinion_only": True})
SENTENCES = " ".join(["Production traces carry the intents a generic corpus misses."] * 6)
BODY = f"{SENTENCES}\n\n{SENTENCES}"


def draft(**overrides: Any) -> PostDraft:
    fields: dict[str, Any] = {
        "hook": "Your logs are a dataset.",
        "body": BODY,
        "takeaway": "Mine your traces.",
        "cta": "How do you use yours?",
        "hashtags": ["LLM", "FineTuning", "AIEngineering"],
        "source_ids": [SOURCE],
        "content_format": ContentFormat.TECHNICAL_EXPLAINER,
    }
    return PostDraft.model_validate(fields | overrides)


class TestGrounding:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("cost fell 83 %", {"83"}),
            ("a 3x speedup and $0.002 per call", {"3", "0.002"}),
            ("1,200 requests", {"1200"}),
            ("3 steps with GPT-4", set()),  # single digits are wording
            ("in 2026", {"2026"}),
            ("GLM 5.3", {"5.3"}),
        ],
    )
    def test_significant_numbers(self, text: str, expected: set[str]) -> None:
        assert significant_numbers(text) == expected

    def test_numbers_must_come_from_the_brief(self) -> None:
        assert grounding_issues(draft(body=f"{BODY} Costs fell 83%. GLM 5.3 rocks."), BRIEF) == []
        issues = grounding_issues(draft(body=f"{BODY} It runs at 17% of the cost."), BRIEF)
        assert issues == ["Number 17 is not in the research brief: remove it or use a brief fact"]

    def test_opinion_only_posts_state_no_numbers(self) -> None:
        issues = grounding_issues(draft(body=f"{BODY} We saw 40% gains."), OPINION)
        assert any("presents work as the author's own experience" in i for i in issues)
        assert issues[-1] == "Opinion-only post states numbers ['40']: remove them"

    @pytest.mark.parametrize(
        ("sentence", "flagged"),
        [
            ("We fine-tuned GLM on our logs.", True),
            ("I built a guardrail last week.", True),
            ("We quickly shipped it.", True),
            ("We need better evals.", False),
            ("I think signals win.", False),
            ("The team fine-tuned GLM.", False),
        ],
    )
    def test_first_person_experience_is_fabrication(self, sentence: str, flagged: bool) -> None:
        issues = grounding_issues(draft(body=f"{BODY} {sentence}"), BRIEF)
        assert bool(issues) is flagged


class TestStyle:
    def test_clean_draft_has_no_issues(self) -> None:
        assert style_issues(draft()) == []

    @pytest.mark.parametrize(
        ("overrides", "fragment"),
        [
            ({"hook": "Let\u2019s dive deep into traces."}, "let's dive deep"),
            ({"body": f"{BODY} It is a game-changer."}, "game-changer"),
            ({"cta": "Comment below with your view?"}, "engagement bait 'comment below'"),
            ({"cta": "Share your approach."}, "genuine question"),
            ({"body": "Too short."}, "Body has 2 words"),
            ({"body": "word " * 400}, "Body has 400 words"),
            ({"body": BODY + " x" * 2_500}, "exceeds LinkedIn"),
            ({"body": "word " * 95}, "Break paragraphs"),
            ({"body": f"{BODY}\n\n## Heading"}, "Remove markdown"),
            ({"body": f"{BODY}\n\n```python\nx = 1\n```"}, "Remove markdown"),
            ({"body": f"{BODY} It costs less (F0)."}, "citation markers"),
            ({"body": f"{BODY} Proven [2]."}, "citation markers"),
            ({"body": BODY + " \U0001f680\U0001f680\U0001f680"}, "at most 2 emojis"),
        ],
    )
    def test_rules(self, overrides: dict[str, str], fragment: str) -> None:
        issues = style_issues(draft(**overrides))
        assert any(fragment in issue for issue in issues), issues

    def test_years_in_parentheses_are_not_citations(self) -> None:
        assert style_issues(draft(body=f"{BODY} MCP (2024) changed tools.")) == []


def scores(**overrides: int) -> RubricScores:
    base = {
        "technical_accuracy": 18,
        "originality": 16,
        "hook_quality": 8,
        "readability": 9,
        "practical_usefulness": 9,
        "topic_relevance": 10,
        "engagement_potential": 4,
    }
    return RubricScores.model_validate(base | overrides)


def report(
    supports: list[str | None], issues: list[str] | None = None, **score: int
) -> JudgeReport:
    return JudgeReport(
        claims=[ClaimCheck(claim=f"claim {i}", support=s) for i, s in enumerate(supports)],
        scores=scores(**score),
        issues=issues or [],
    )


class FakeJudge:
    def __init__(self, result: JudgeReport) -> None:
        self.result = result

    def review(self, draft: PostDraft, brief: ResearchBrief) -> JudgeReport:
        return self.result


class TestScoring:
    @pytest.mark.parametrize(
        ("label", "ok"),
        [("F1", True), ("f0", True), (" I0 ", True), ("O0", True), ("G", True),
         ("F2", False), ("I1", False), ("X1", False), (None, False), ("", False)],
    )  # fmt: skip
    def test_support_labels(self, label: str | None, ok: bool) -> None:
        assert is_supported(label, BRIEF) is ok

    def test_research_support_ignores_general_knowledge_and_opinions(self) -> None:
        assert research_support(report(["F0", "I0", None, "G", "O0"]), BRIEF) == 10.0
        assert research_support(report(["G", "O0"]), BRIEF) == 0.0  # no research claims
        assert research_support(report([]), OPINION) == 15.0
        assert research_support(report([]), BRIEF) == 0.0

    def test_passing_post(self) -> None:
        result = PostValidationService(FakeJudge(report(["F0", "F1"])), min_score=80).validate(
            draft(), BRIEF
        )
        assert result.passed
        assert result.quality_score == 89.0
        assert result.quality_breakdown["research_support"] == 15.0

    def test_unsupported_claims_are_factual_issues(self) -> None:
        result = PostValidationService(
            FakeJudge(report(["F0", None, "F9"])), min_score=80
        ).validate(draft(), BRIEF)
        assert not result.passed
        assert result.factual_issues == ["Unsupported claim: claim 1", "Unsupported claim: claim 2"]

    def test_low_score_fails_with_the_judges_issues(self) -> None:
        judged = report(["F0"], ["Hook is generic"], originality=4, hook_quality=2)
        result = PostValidationService(FakeJudge(judged), min_score=80).validate(draft(), BRIEF)
        assert not result.passed
        assert result.factual_issues == []
        assert result.quality_issues == ["Quality score 71 is below 80", "Hook is generic"]

    def test_hard_failure_overrides_a_high_score(self) -> None:
        result = PostValidationService(FakeJudge(report(["F0"])), min_score=80).validate(
            draft(hook="Game changer."), BRIEF
        )
        assert result.quality_score >= 80
        assert not result.passed


SOURCE_TEXT = (
    "The LangChain team fine-tuned GLM 5.3 Flash on production traces from Chat LangChain. "
    "The model nearly matches GPT-6.1 Sol on their benchmark at 83% lower cost and now runs "
    "in production."
)
NEAR_COPY = (
    "Big news: the LangChain team fine-tuned GLM 5.3 Flash on production traces from Chat "
    "LangChain. The model nearly matches GPT-6.1 Sol on their benchmark at 83% lower cost. "
    "Worth a look."
)
PARAPHRASE = (
    "Production traces are an underrated training set. After adapting GLM 5.3 Flash to logs "
    "from its own assistant, the LangChain team reports quality close to GPT-6.1 Sol for "
    "roughly a sixth of the inference bill, and the tuned model already serves users."
)


class FakeTexts:
    def __init__(self, sources: dict[UUID, str], posts: list[str]) -> None:
        self.sources, self.posts = sources, posts
        self.since: datetime | None = None

    def source_texts(self, ids: Any) -> dict[UUID, str]:
        return {i: t for i, t in self.sources.items() if i in ids}

    def recent_post_texts(self, since: datetime, *, limit: int = 30) -> list[str]:
        self.since = since
        return self.posts


NOW = datetime(2026, 12, 5, tzinfo=UTC)


def checker(texts: FakeTexts) -> ShingleOriginalityChecker:
    return ShingleOriginalityChecker(
        texts, texts, max_similarity=0.3, recent_days=60, now=lambda: NOW
    )


class TestOriginality:
    def test_near_copy_scores_high_and_paraphrase_low(self) -> None:
        source = shingles(SOURCE_TEXT)
        assert similarity(shingles(NEAR_COPY), source) > 0.6
        assert similarity(shingles(PARAPHRASE), source) < 0.1

    def test_short_texts_are_not_compared(self) -> None:
        assert similarity(shingles("GLM 5.3 Flash fine tuned today"), shingles(SOURCE_TEXT)) == 0

    def test_copied_source_fails_and_is_named(self) -> None:
        texts = FakeTexts({SOURCE: SOURCE_TEXT}, [])
        result = checker(texts).check(draft(body=NEAR_COPY), BRIEF)
        assert not result.passed
        assert result.most_similar_source == SOURCE
        assert texts.since == NOW - timedelta(days=60)

    def test_paraphrase_passes(self) -> None:
        result = checker(FakeTexts({SOURCE: SOURCE_TEXT}, [])).check(draft(body=PARAPHRASE), BRIEF)
        assert result.passed
        assert result.max_similarity < 0.1

    def test_repeating_a_recent_post_fails(self) -> None:
        texts = FakeTexts({}, [f"Old hook\n{PARAPHRASE}"])
        result = checker(texts).check(draft(body=PARAPHRASE), BRIEF)
        assert not result.passed
        assert result.most_similar_source is None
