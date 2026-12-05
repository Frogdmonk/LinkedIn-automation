from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.database.repositories.generation import RunStatus, SlotClaim
from app.graph.workflow import RunOutcome, TaskEvent, TaskListener
from app.schemas.content import ContentPattern
from app.schemas.generation import (
    ApprovalDecision,
    BriefStatus,
    ContentFormat,
    ContextSource,
    ImageChoice,
    PostDraft,
    PublishResult,
    ResearchBrief,
    RunInfo,
    ScheduledSlot,
    TopicChoice,
)
from app.services.generation_context import RepositoryContextLoader, RepositoryPatternSelector
from app.services.generation_runner import run_generation_slot

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 5)
BRIEF = uuid4()


class Slots:
    def __init__(self, claim: SlotClaim) -> None:
        self.claim = claim
        self.statuses: list[BriefStatus] = []

    def claim_slot(
        self, generation_date: date, slot: ScheduledSlot, execution_id: UUID
    ) -> SlotClaim:
        return self.claim

    def set_brief_status(self, brief_id: UUID, status: BriefStatus) -> None:
        assert brief_id == self.claim.brief_id
        self.statuses.append(status)


class Ledger:
    def __init__(self) -> None:
        self.started: list[tuple[str, date | None, ScheduledSlot | None]] = []
        self.finished: list[tuple[RunStatus, str, str | None]] = []
        self.dead: list[tuple[str, dict[str, Any], str]] = []

    def start(
        self,
        execution_id: UUID,
        workflow: str,
        generation_date: date | None = None,
        slot: ScheduledSlot | None = None,
    ) -> None:
        self.started.append((workflow, generation_date, slot))

    def finish(
        self,
        execution_id: UUID,
        status: RunStatus,
        *,
        stage: str,
        failure_reason: str | None = None,
    ) -> None:
        self.finished.append((status, stage, failure_reason))

    def dead_letter(
        self, execution_id: UUID, job_type: str, payload: dict[str, Any], error: str
    ) -> None:
        self.dead.append((job_type, payload, error))


class Workflow:
    def __init__(self, outcome: RunOutcome | None = None, error: Exception | None = None) -> None:
        self.outcome = outcome
        self.error = error
        self.runs: list[RunInfo] = []
        self.resets: list[str] = []

    def start(self, run: RunInfo, on_task: TaskListener | None = None) -> RunOutcome:
        self.runs.append(run)
        if on_task is not None:
            on_task(TaskEvent(node="load_research_context", finished=False))
        if self.error:
            raise self.error
        assert self.outcome is not None
        return self.outcome

    def reset(self, thread_id: str) -> None:
        self.resets.append(thread_id)


def claim(
    claimed: bool = True, retry: bool = False, status: BriefStatus = BriefStatus.CLAIMED
) -> SlotClaim:
    return SlotClaim(brief_id=BRIEF, claimed=claimed, retry=retry, status=status)


def run(slots: Slots, ledger: Ledger, workflow: Workflow) -> Any:
    return run_generation_slot(
        ScheduledSlot.MORNING, DAY, uuid4(), slots=slots, ledger=ledger, workflow=workflow
    )


THREAD = "post-2026-12-05-morning"


def test_new_slot_runs_and_records_success() -> None:
    slots, ledger = Slots(claim()), Ledger()
    workflow = Workflow(RunOutcome("awaiting_approval", THREAD, "post-1"))
    result = run(slots, ledger, workflow)
    assert result.outcome.status == "awaiting_approval"
    assert workflow.runs[0].brief_id == BRIEF
    assert workflow.resets == []
    assert slots.statuses == [BriefStatus.RESEARCHING, BriefStatus.COMPLETED]
    assert ledger.started == [("morning_generation", DAY, ScheduledSlot.MORNING)]
    assert ledger.finished == [(RunStatus.SUCCEEDED, "awaiting_approval", None)]


def test_completed_slot_is_skipped_without_running() -> None:
    ledger, workflow = Ledger(), Workflow()
    result = run(Slots(claim(claimed=False, status=BriefStatus.COMPLETED)), ledger, workflow)
    assert result.outcome is None
    assert result.skipped_reason == "slot already completed"
    assert workflow.runs == []
    assert ledger.finished == [(RunStatus.SKIPPED, "slot_already_completed", None)]


def test_failed_slot_retry_discards_old_thread() -> None:
    workflow = Workflow(RunOutcome("awaiting_approval", THREAD, "p"))
    run(Slots(claim(retry=True)), Ledger(), workflow)
    assert workflow.resets == [THREAD]


def test_in_progress_slot_resumes_its_checkpoint() -> None:
    workflow = Workflow(RunOutcome("awaiting_approval", THREAD, "p"))
    run(Slots(claim(claimed=False, status=BriefStatus.GENERATING)), Ledger(), workflow)
    assert len(workflow.runs) == 1
    assert workflow.resets == []


def test_workflow_failure_is_recorded_and_dead_lettered() -> None:
    slots, ledger = Slots(claim()), Ledger()
    run(slots, ledger, Workflow(RunOutcome("failed", THREAD, None, "limits reached")))
    assert slots.statuses[-1] is BriefStatus.FAILED
    assert ledger.finished == [(RunStatus.FAILED, "workflow_failed", "limits reached")]
    assert ledger.dead[0][1]["thread_id"] == THREAD


def test_incomplete_run_keeps_brief_in_progress() -> None:
    slots, ledger = Slots(claim()), Ledger()
    run(
        slots,
        ledger,
        Workflow(RunOutcome("incomplete", THREAD, None, "stopped before ('validate_post',)")),
    )
    assert slots.statuses == [BriefStatus.RESEARCHING]
    assert ledger.finished[0][:2] == (RunStatus.FAILED, "incomplete")
    assert ledger.dead == []


def test_exception_is_recorded_then_reraised() -> None:
    slots, ledger = Slots(claim()), Ledger()
    with pytest.raises(RuntimeError, match="boom"):
        run(slots, ledger, Workflow(error=RuntimeError("boom")))
    assert slots.statuses[-1] is BriefStatus.FAILED
    assert ledger.finished == [(RunStatus.FAILED, "workflow_error", "RuntimeError: boom")]
    assert ledger.dead[0][2] == "RuntimeError: boom"


class Sources:
    def __init__(self) -> None:
        self.since: datetime | None = None
        self.limit: int | None = None

    def top_sources(self, since: datetime, *, limit: int = 12) -> list[ContextSource]:
        self.since, self.limit = since, limit
        return [
            ContextSource(
                id=uuid4(),
                title="t",
                url="https://x.example",
                summary=None,
                topic=None,
                research_score=70,
                publication_date=None,
            )
        ]


class History:
    def recent_topics(self, since: date) -> list[str]:
        assert since == date(2026, 11, 21)
        return ["RAG evals"]

    def slot_topic(self, generation_date: date, slot: ScheduledSlot) -> str | None:
        return "MCP servers" if slot is ScheduledSlot.MORNING else None


def test_context_loader_bounds_sources_and_reads_history() -> None:
    sources = Sources()
    evening = RunInfo(
        execution_id=uuid4(), generation_date=DAY, slot=ScheduledSlot.EVENING, brief_id=uuid4()
    )
    context = RepositoryContextLoader(sources, History(), max_sources=5).load(evening)
    assert sources.since == datetime(2026, 11, 28, tzinfo=UTC)
    assert sources.limit == 5
    assert context.recent_topics == ["RAG evals"]
    assert context.other_slot_topic == "MCP servers"  # the morning post's topic


def pattern(name: str) -> ContentPattern:
    return ContentPattern(
        id=uuid4(),
        pattern_name=name,
        description=f"{name} description",
        topic=None,
        evidence_count=3,
        supporting_source_ids=[],
        confidence_score=0.5,
        last_observed_at=None,
    )


class Patterns:
    def __init__(self, names: list[str]) -> None:
        self.names = names

    def list_patterns(
        self, *, topic: str | None = None, offset: int = 0, limit: int = 20
    ) -> list[ContentPattern]:
        return [pattern(n) for n in self.names[:limit]]


def brief(opinion_only: bool = False) -> ResearchBrief:
    return ResearchBrief(
        topic="t",
        angle="a",
        content_format=ContentFormat.ENGINEERING_OPINION,
        facts=[],
        inferences=[],
        opinions=["x"],
        source_ids=[],
        opinion_only=opinion_only,
    )


def test_pattern_selector_never_suggests_fabricated_experience() -> None:
    names = [
        "device:personal_experience",
        "hook:contrarian",
        "device:numbers_benchmarks",
        "cta:none",
    ]
    selected = RepositoryPatternSelector(Patterns(names), limit=3).select(brief())
    assert [p.name for p in selected] == [
        "hook:contrarian",
        "device:numbers_benchmarks",
        "cta:none",
    ]


def test_pattern_selector_drops_statistics_for_opinion_posts() -> None:
    names = ["hook:statistic", "device:numbers_benchmarks", "hook:contrarian"]
    selected = RepositoryPatternSelector(Patterns(names)).select(brief(opinion_only=True))
    assert [p.name for p in selected] == ["hook:contrarian"]


class TestGenerationSchemas:
    def test_factual_topic_needs_sources(self) -> None:
        with pytest.raises(ValidationError, match="supporting sources"):
            TopicChoice(
                topic="t",
                angle="a",
                content_format=ContentFormat.RESEARCH_SUMMARY,
                rationale="r",
                source_ids=[],
            )
        TopicChoice(
            topic="t",
            angle="a",
            content_format=ContentFormat.ENGINEERING_OPINION,
            rationale="r",
            source_ids=[],
            opinion_only=True,
        )

    @pytest.mark.parametrize("tags", [["a", "b"], ["a", "b", "c", "d", "e", "f"]])
    def test_hashtag_count_is_three_to_five(self, tags: list[str]) -> None:
        with pytest.raises(ValidationError):
            PostDraft(
                hook="h",
                body="b",
                takeaway="t",
                cta="c",
                hashtags=tags,
                source_ids=[],
                content_format=ContentFormat.RESEARCH_SUMMARY,
            )

    def test_image_provider_requirements(self) -> None:
        with pytest.raises(ValidationError, match="SVG"):
            ImageChoice(provider="generated", license_code="original")
        with pytest.raises(ValidationError, match="Openverse"):
            ImageChoice(provider="openverse", license_code="cc0", image_url="https://x/i.jpg")

    def test_approval_needs_record_and_publish_needs_id(self) -> None:
        with pytest.raises(ValidationError, match="approval record"):
            ApprovalDecision(approved=True, decided_by="me")
        with pytest.raises(ValidationError, match="external post ID"):
            PublishResult(status="published")

    def test_thread_id_is_deterministic_per_slot(self) -> None:
        info = RunInfo(
            execution_id=uuid4(), generation_date=DAY, slot=ScheduledSlot.EVENING, brief_id=uuid4()
        )
        assert info.thread_id == "post-2026-12-05-evening"
