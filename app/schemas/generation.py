"""Typed values that flow through the generation workflow (plan.md §5 Agent 5, §7).

These are the contracts between LangGraph nodes and the services behind them. Services
(Phases 6, 7 and 9) produce and consume exactly these models, and every node validates
its inputs and outputs against them (D-007, D-018).
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MIN_HASHTAGS, MAX_HASHTAGS = 3, 5  # plan.md §10
MAX_SCORE = 100


class ScheduledSlot(StrEnum):
    MORNING = "morning"  # educational / technical / research-driven
    EVENING = "evening"  # opinion / lessons / startup perspective
    ON_DEMAND = "on_demand"  # the reviewer's own topic, any number per day (D-023)


class ContentFormat(StrEnum):
    """The ten rotating formats (plan.md §10); values match daily_briefs CHECK."""

    TECHNICAL_EXPLAINER = "technical_explainer"
    IMPLEMENTATION_LESSON = "implementation_lesson"
    INDUSTRY_OBSERVATION = "industry_observation"
    ENGINEERING_OPINION = "engineering_opinion"
    RESEARCH_SUMMARY = "research_summary"
    ARCHITECTURE_BREAKDOWN = "architecture_breakdown"
    PROJECT_LESSON = "project_lesson"
    MYTH_VS_REALITY = "myth_vs_reality"
    RELEASE_LESSONS = "release_lessons"
    TECHNICAL_COMPARISON = "technical_comparison"


class BriefStatus(StrEnum):
    """daily_briefs.generation_status values (migration 0001)."""

    CLAIMED = "claimed"
    RESEARCHING = "researching"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"


def render_post_text(
    hook: str, body: str, takeaway: str | None, cta: str | None, hashtags: list[str]
) -> str:
    """The exact text posted to LinkedIn. Its hash is what an approval covers (plan.md
    §11), so any edit invalidates the approval. The one layout for drafts and versions."""
    tags = " ".join(f"#{tag.lstrip('#')}" for tag in hashtags)
    return "\n\n".join(part for part in (hook, body, takeaway, cta, tags) if part)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RunInfo(_Frozen):
    execution_id: UUID
    generation_date: date
    slot: ScheduledSlot
    brief_id: UUID
    requested_topic: str | None = None  # on-demand runs only: the reviewer's topic

    @model_validator(mode="after")
    def _topic_for_on_demand(self) -> "RunInfo":
        if (self.slot is ScheduledSlot.ON_DEMAND) != (self.requested_topic is not None):
            raise ValueError("on-demand runs, and only they, carry a requested topic")
        return self

    @property
    def thread_id(self) -> str:
        """Deterministic LangGraph thread per slot (D-007), so reruns resume, not duplicate.
        On-demand runs are many per day, so their thread is per brief."""
        base = f"post-{self.generation_date.isoformat()}-{self.slot.value}"
        return f"{base}-{self.brief_id}" if self.slot is ScheduledSlot.ON_DEMAND else base


class ContextSource(_Frozen):
    id: UUID
    title: str
    url: str
    summary: str | None
    topic: str | None
    research_score: float | None
    publication_date: datetime | None


class ResearchContext(_Frozen):
    """Bounded evidence for one run. Never the whole corpus (plan.md §8)."""

    sources: list[ContextSource]
    recent_topics: list[str]  # to avoid repetition (diversity ledger)
    other_slot_topic: str | None  # today's other post: same topic forbidden


class TopicChoice(_Frozen):
    topic: str = Field(min_length=1)
    angle: str = Field(min_length=1)
    content_format: ContentFormat
    rationale: str = Field(min_length=1)  # shown in the dashboard: "why this topic?"
    source_ids: list[UUID]
    opinion_only: bool = False  # explicitly opinion-based: no factual claims allowed

    @model_validator(mode="after")
    def _evidence_or_opinion(self) -> "TopicChoice":
        if not self.source_ids and not self.opinion_only:
            raise ValueError("a factual topic needs supporting sources (plan.md §8)")
        return self


class BriefFact(_Frozen):
    statement: str = Field(min_length=1)
    source_ids: list[UUID] = Field(min_length=1)  # every fact cites evidence


class ResearchBrief(_Frozen):
    topic: str
    angle: str
    content_format: ContentFormat
    facts: list[BriefFact]
    inferences: list[str]
    opinions: list[str]
    source_ids: list[UUID]
    opinion_only: bool = False


class PatternHint(_Frozen):
    name: str
    description: str


class PostDraft(_Frozen):
    """The plan.md §5 structured output for one post."""

    hook: str = Field(min_length=1)
    body: str = Field(min_length=1)
    takeaway: str = Field(min_length=1)
    cta: str = Field(min_length=1)
    hashtags: list[str] = Field(min_length=MIN_HASHTAGS, max_length=MAX_HASHTAGS)
    source_ids: list[UUID]
    content_format: ContentFormat
    hook_type: str | None = None
    structure: str | None = None

    def rendered_text(self) -> str:
        return render_post_text(self.hook, self.body, self.takeaway, self.cta, self.hashtags)


class ValidationResult(_Frozen):
    passed: bool
    quality_score: float = Field(ge=0, le=MAX_SCORE)
    quality_breakdown: dict[str, float]
    factual_issues: list[str]  # unsupported claims: regenerate the brief
    quality_issues: list[str]  # style or rubric problems: regenerate the post


class OriginalityResult(_Frozen):
    passed: bool
    max_similarity: float = Field(ge=0, le=1)
    most_similar_source: UUID | None = None


class ImageChoice(_Frozen):
    provider: Literal["generated", "openverse"]
    license_code: Literal["original", "cc0", "pdm"]
    asset_id: str | None = None
    image_url: str | None = None
    landing_url: str | None = None
    creator_name: str | None = None
    attribution_text: str | None = None
    svg_markup: str | None = None
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    relevance_score: float | None = Field(default=None, ge=0, le=MAX_SCORE)

    @model_validator(mode="after")
    def _provider_requirements(self) -> "ImageChoice":
        if self.provider == "generated" and (
            self.svg_markup is None or self.license_code != "original"
        ):
            raise ValueError("generated images need SVG markup and the 'original' licence")
        if self.provider == "openverse" and (
            self.image_url is None or self.landing_url is None or self.license_code == "original"
        ):
            raise ValueError("Openverse images need image and landing URLs and a CC0/PDM licence")
        return self


class ApprovalDecision(_Frozen):
    """What the dashboard sends when resuming a paused run (D-004, D-007)."""

    approved: bool
    decided_by: str = Field(min_length=1)
    approval_id: UUID | None = None  # set when approved: the audited approval row
    reason: str | None = None

    @model_validator(mode="after")
    def _approval_needs_record(self) -> "ApprovalDecision":
        if self.approved and self.approval_id is None:
            raise ValueError("an approval must reference its approval record")
        return self


class PublishResult(_Frozen):
    status: Literal["published", "failed", "uncertain", "manual"]
    external_post_id: str | None = None
    error: str | None = None

    @model_validator(mode="after")
    def _published_needs_id(self) -> "PublishResult":
        if self.status == "published" and not self.external_post_id:
            raise ValueError("never published without a confirmed external post ID (plan.md §11)")
        return self
