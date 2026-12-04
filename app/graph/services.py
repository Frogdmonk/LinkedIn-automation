"""Service contracts behind each workflow node (plan.md §7).

Nodes are thin adapters, and all real work happens in these services, which are injected.
That keeps the graph testable with fakes and keeps business logic out of orchestration.

Implemented by:
- ResearchContextLoader, PatternSelector: `app/services/generation_context.py` (Phase 5)
- TopicSelector, BriefBuilder, PostWriter, PostValidator, OriginalityChecker, DraftStore:
  Phase 7 (T7.2-T7.9)
- ImageFinder, ImageValidator, FallbackImageMaker: Phase 6 (T6.2-T6.7)
- Publisher: Phase 9 (T9.4)
"""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.schemas.generation import (
    ApprovalDecision,
    ImageChoice,
    OriginalityResult,
    PatternHint,
    PostDraft,
    PublishResult,
    ResearchBrief,
    ResearchContext,
    RunInfo,
    TopicChoice,
    ValidationResult,
)


class ResearchContextLoader(Protocol):
    def load(self, run: RunInfo) -> ResearchContext: ...


class TopicSelector(Protocol):
    def select(self, context: ResearchContext, run: RunInfo) -> TopicChoice: ...


class BriefBuilder(Protocol):
    def build(
        self, topic: TopicChoice, context: ResearchContext, feedback: list[str]
    ) -> ResearchBrief: ...


class PatternSelector(Protocol):
    def select(self, brief: ResearchBrief) -> list[PatternHint]: ...


class PostWriter(Protocol):
    def write(
        self, brief: ResearchBrief, patterns: list[PatternHint], run: RunInfo, feedback: list[str]
    ) -> PostDraft: ...


class PostValidator(Protocol):
    def validate(self, draft: PostDraft, brief: ResearchBrief) -> ValidationResult: ...


class OriginalityChecker(Protocol):
    def check(self, draft: PostDraft, brief: ResearchBrief) -> OriginalityResult: ...


class ImageFinder(Protocol):
    def find(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice | None: ...


class ImageValidator(Protocol):
    def is_valid(self, image: ImageChoice) -> bool: ...


class FallbackImageMaker(Protocol):
    def make(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice: ...


class DraftStore(Protocol):
    """Persist the draft atomically: the generated post, its first version, the image and
    the brief (topic, format, research summary, sources). The brief's topic must be stored
    before the runner marks the slot completed (daily_briefs CHECK constraint)."""

    def save(
        self,
        run: RunInfo,
        topic: TopicChoice,
        brief: ResearchBrief,
        draft: PostDraft,
        validation: ValidationResult,
        originality: OriginalityResult,
        image: ImageChoice,
    ) -> UUID: ...


class Publisher(Protocol):
    def publish(self, post_id: UUID, decision: ApprovalDecision) -> PublishResult: ...


@dataclass(frozen=True, slots=True)
class GenerationServices:
    context: ResearchContextLoader
    topics: TopicSelector
    briefs: BriefBuilder
    patterns: PatternSelector
    writer: PostWriter
    validator: PostValidator
    originality: OriginalityChecker
    images: ImageFinder
    image_validator: ImageValidator
    fallback_images: FallbackImageMaker
    drafts: DraftStore
    publisher: Publisher
