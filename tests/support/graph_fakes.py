"""Shared fakes for workflow tests: one object implementing every service contract."""

from collections import Counter
from collections.abc import Iterator
from datetime import date
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver

from app.graph.routing import GraphLimits
from app.graph.services import GenerationServices
from app.graph.workflow import GenerationWorkflow
from app.schemas.generation import (
    ApprovalDecision,
    BriefFact,
    ContentFormat,
    ContextSource,
    ImageChoice,
    OriginalityResult,
    PatternHint,
    PostDraft,
    PublishResult,
    ResearchBrief,
    ResearchContext,
    RunInfo,
    ScheduledSlot,
    TopicChoice,
    ValidationResult,
)

SOURCE = uuid4()
RUN = RunInfo(
    execution_id=uuid4(),
    generation_date=date(2026, 12, 5),
    slot=ScheduledSlot.MORNING,
    brief_id=uuid4(),
)
PHOTO = ImageChoice(
    provider="openverse",
    license_code="cc0",
    image_url="https://img.example/a.jpg",
    landing_url="https://openverse.org/a",
)
SVG = ImageChoice(provider="generated", license_code="original", svg_markup="<svg/>")


def passed() -> ValidationResult:
    return ValidationResult(
        passed=True, quality_score=88, quality_breakdown={}, factual_issues=[], quality_issues=[]
    )


def factual_fail() -> ValidationResult:
    return ValidationResult(
        passed=False,
        quality_score=60,
        quality_breakdown={},
        factual_issues=["unsupported claim: 40% faster"],
        quality_issues=[],
    )


def quality_fail() -> ValidationResult:
    return ValidationResult(
        passed=False,
        quality_score=70,
        quality_breakdown={},
        factual_issues=[],
        quality_issues=["generic hook"],
    )


def original(ok: bool = True) -> OriginalityResult:
    return OriginalityResult(passed=ok, max_similarity=0.2 if ok else 0.81)


class Fakes:
    """One object implementing every service contract, recording calls."""

    def __init__(
        self,
        validations: list[ValidationResult] | None = None,
        originality: list[OriginalityResult] | None = None,
        image: ImageChoice | None = PHOTO,
        image_valid: bool = True,
        publish: PublishResult | None = None,
        validator_crashes: int = 0,
    ) -> None:
        self.calls: Counter[str] = Counter()
        self.feedback: list[list[str]] = []
        self._validations: Iterator[ValidationResult] = iter(validations or [passed()] * 10)
        self._originality: Iterator[OriginalityResult] = iter(originality or [original()] * 10)
        self._image = image
        self._image_valid = image_valid
        self._publish = publish or PublishResult(
            status="published", external_post_id="urn:li:share:1"
        )
        self._crashes = validator_crashes
        self.saved_image: ImageChoice | None = None
        self.post_id = uuid4()

    def load(self, run: RunInfo) -> ResearchContext:
        self.calls["context"] += 1
        source = ContextSource(
            id=SOURCE,
            title="Paper",
            url="https://arxiv.org/abs/1",
            summary=None,
            topic="agentic_ai",
            research_score=80,
            publication_date=None,
        )
        return ResearchContext(sources=[source], recent_topics=[], other_slot_topic=None)

    def select(self, *args: object) -> TopicChoice | list[PatternHint]:
        if isinstance(args[0], ResearchContext):
            self.calls["topic"] += 1
            return TopicChoice(
                topic="Agent evals",
                angle="trace-based",
                content_format=ContentFormat.TECHNICAL_EXPLAINER,
                rationale="trending",
                source_ids=[SOURCE],
            )
        self.calls["patterns"] += 1
        return [PatternHint(name="hook:contrarian", description="Challenge a belief.")]

    def build(
        self, topic: TopicChoice, context: ResearchContext, feedback: list[str]
    ) -> ResearchBrief:
        self.calls["brief"] += 1
        self.feedback.append(list(feedback))
        return ResearchBrief(
            topic=topic.topic,
            angle=topic.angle,
            content_format=topic.content_format,
            facts=[BriefFact(statement="fact", source_ids=[SOURCE])],
            inferences=[],
            opinions=[],
            source_ids=[SOURCE],
        )

    def write(
        self, brief: ResearchBrief, patterns: list[PatternHint], run: RunInfo, feedback: list[str]
    ) -> PostDraft:
        self.calls["write"] += 1
        self.feedback.append(list(feedback))
        return PostDraft(
            hook="Hook",
            body="Body",
            takeaway="Takeaway",
            cta="Thoughts?",
            hashtags=["AI", "Agents", "LLM"],
            source_ids=[SOURCE],
            content_format=brief.content_format,
        )

    def validate(self, draft: PostDraft, brief: ResearchBrief) -> ValidationResult:
        self.calls["validate"] += 1
        if self._crashes:
            self._crashes -= 1
            raise RuntimeError("validator crashed")
        return next(self._validations)

    def check(self, draft: PostDraft, brief: ResearchBrief) -> OriginalityResult:
        self.calls["originality"] += 1
        return next(self._originality)

    def find(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice | None:
        self.calls["find_image"] += 1
        return self._image

    def is_valid(self, image: ImageChoice) -> bool:
        return self._image_valid

    def make(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice:
        self.calls["fallback"] += 1
        return SVG

    def save(
        self,
        run: RunInfo,
        topic: TopicChoice,
        brief: ResearchBrief,
        draft: PostDraft,
        validation: ValidationResult,
        originality: OriginalityResult,
        image: ImageChoice,
    ) -> UUID:
        self.calls["save"] += 1
        self.saved_image = image
        return self.post_id

    def publish(self, post_id: UUID, decision: ApprovalDecision) -> PublishResult:
        self.calls["publish"] += 1
        assert post_id == self.post_id
        return self._publish


def workflow(
    fakes: Fakes, limits: GraphLimits | None = None, checkpointer: BaseCheckpointSaver | None = None
) -> GenerationWorkflow:
    services = GenerationServices(
        context=fakes,
        topics=fakes,
        briefs=fakes,
        patterns=fakes,
        writer=fakes,
        validator=fakes,
        originality=fakes,
        images=fakes,
        image_validator=fakes,
        fallback_images=fakes,
        drafts=fakes,
        publisher=fakes,
    )
    from langgraph.checkpoint.memory import InMemorySaver

    return GenerationWorkflow(services, checkpointer or InMemorySaver(), limits)
