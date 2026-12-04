"""Content intelligence: a closed taxonomy of writing features, and the patterns built from
it (plan.md §5 Agent 4).

The taxonomy is deliberately closed. Classification records *how* a post is written,
never *what* it says, so no creator's wording, anecdote or idea can leak into generation
through the pattern database (plan.md §2.2: no copying or light paraphrasing).
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MIN_PATTERN_EVIDENCE = 2  # plan.md §5: one post is never sufficient evidence for a rule
MAX_DEVICES = 4


class HookStyle(StrEnum):
    BOLD_CLAIM = "bold_claim"
    QUESTION = "question"
    STATISTIC = "statistic"
    STORY_OPENING = "story_opening"
    CONTRARIAN = "contrarian"
    HOW_TO_PROMISE = "how_to_promise"
    NEWS_HOOK = "news_hook"
    LIST_TEASER = "list_teaser"
    OTHER = "other"


class Structure(StrEnum):
    LISTICLE = "listicle"
    STEP_BY_STEP = "step_by_step"
    PROBLEM_SOLUTION = "problem_solution"
    STORY_LESSON = "story_lesson"
    COMPARISON = "comparison"
    MYTH_VS_REALITY = "myth_vs_reality"
    SINGLE_INSIGHT = "single_insight"
    ANNOUNCEMENT = "announcement"
    OTHER = "other"


class Device(StrEnum):
    CONCRETE_EXAMPLE = "concrete_example"
    CODE_OR_COMMAND = "code_or_command"
    NUMBERS_BENCHMARKS = "numbers_benchmarks"
    PERSONAL_EXPERIENCE = "personal_experience"
    ANALOGY = "analogy"
    LINK_RESOURCE = "link_resource"
    OPEN_QUESTION = "open_question"
    VISUAL_REFERENCE = "visual_reference"


class CtaStyle(StrEnum):
    QUESTION_TO_AUDIENCE = "question_to_audience"
    LINK_CLICK = "link_click"
    FOLLOW_SHARE = "follow_share"
    NONE = "none"


class ContentFeatures(BaseModel):
    """How a post is written, using the closed taxonomy only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    hook_style: HookStyle
    structure: Structure
    devices: list[Device] = Field(max_length=MAX_DEVICES)
    cta_style: CtaStyle


class ContentPatternIn(BaseModel):
    """A reusable writing strategy backed by at least `MIN_PATTERN_EVIDENCE` posts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pattern_name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    topic: str | None
    evidence_count: int = Field(ge=MIN_PATTERN_EVIDENCE)
    supporting_source_ids: list[UUID]
    confidence_score: float = Field(ge=0, le=1)
    last_observed_at: datetime | None


class ContentPattern(ContentPatternIn):
    """A stored pattern, as read back for generation."""

    id: UUID
