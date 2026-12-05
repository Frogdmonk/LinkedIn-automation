"""Run one generation slot end to end around the workflow (plan.md §19, T5.5).

1. Open a ledger row (`workflow_runs`), then claim the slot atomically.
2. A completed slot is skipped, so a duplicate or late scheduled run creates nothing. A
   failed slot is retried on a fresh thread. An in-progress slot resumes its checkpoint.
3. Run the workflow, then record the outcome on the brief and in the ledger. Unrecoverable
   failures also go to `dead_letters`.
The evening run only ever claims the evening slot, so a failed morning run can never turn
into two morning posts (plan.md §19).
"""

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol
from uuid import UUID

from app.database.repositories.generation import RunStatus, SlotClaim
from app.graph.workflow import RunOutcome, TaskListener
from app.schemas.generation import BriefStatus, RunInfo, ScheduledSlot

log = logging.getLogger(__name__)

_DONE_OUTCOMES = frozenset({"awaiting_approval", "published", "publish_failed", "rejected"})


class SlotStore(Protocol):
    def claim_slot(
        self, generation_date: date, slot: ScheduledSlot, execution_id: UUID
    ) -> SlotClaim: ...

    def set_brief_status(self, brief_id: UUID, status: BriefStatus) -> None: ...


class RunLedger(Protocol):
    def start(
        self,
        execution_id: UUID,
        workflow: str,
        generation_date: date | None = ...,
        slot: ScheduledSlot | None = ...,
    ) -> None: ...

    def finish(
        self, execution_id: UUID, status: RunStatus, *, stage: str, failure_reason: str | None = ...
    ) -> None: ...

    def dead_letter(
        self, execution_id: UUID, job_type: str, payload: dict[str, Any], error: str
    ) -> None: ...


class OnDemandStore(Protocol):
    def create_on_demand_brief(
        self, generation_date: date, topic: str, execution_id: UUID
    ) -> UUID: ...

    def set_brief_status(self, brief_id: UUID, status: BriefStatus) -> None: ...


class SlotWorkflow(Protocol):
    def start(self, run: RunInfo, on_task: TaskListener | None = ...) -> RunOutcome: ...

    def reset(self, thread_id: str) -> None: ...


@dataclass(frozen=True, slots=True)
class SlotRunResult:
    execution_id: UUID
    outcome: RunOutcome | None  # None when the slot was skipped
    skipped_reason: str | None = None


def run_generation_slot(
    slot: ScheduledSlot,
    generation_date: date,
    execution_id: UUID,
    *,
    slots: SlotStore,
    ledger: RunLedger,
    workflow: SlotWorkflow,
) -> SlotRunResult:
    workflow_name = f"{slot.value}_generation"
    ledger.start(execution_id, workflow_name, generation_date, slot)
    claim = slots.claim_slot(generation_date, slot, execution_id)
    if not claim.claimed and claim.status is BriefStatus.COMPLETED:
        ledger.finish(execution_id, RunStatus.SKIPPED, stage="slot_already_completed")
        return SlotRunResult(execution_id, None, "slot already completed")

    run = RunInfo(
        execution_id=execution_id,
        generation_date=generation_date,
        slot=slot,
        brief_id=claim.brief_id,
    )
    if claim.retry:
        workflow.reset(run.thread_id)
    return _execute(run, workflow_name, slots=slots, ledger=ledger, workflow=workflow)


def run_on_demand(
    topic: str,
    generation_date: date,
    execution_id: UUID,
    *,
    briefs: OnDemandStore,
    ledger: RunLedger,
    workflow: SlotWorkflow,
    on_task: TaskListener | None = None,
) -> SlotRunResult:
    """Generate one post on the reviewer's topic (D-023). On-demand briefs are created,
    never claimed: any number per day, each on its own thread."""
    workflow_name = f"{ScheduledSlot.ON_DEMAND.value}_generation"
    ledger.start(execution_id, workflow_name, generation_date, ScheduledSlot.ON_DEMAND)
    run = RunInfo(
        execution_id=execution_id,
        generation_date=generation_date,
        slot=ScheduledSlot.ON_DEMAND,
        brief_id=briefs.create_on_demand_brief(generation_date, topic, execution_id),
        requested_topic=topic,
    )
    return _execute(
        run, workflow_name, slots=briefs, ledger=ledger, workflow=workflow, on_task=on_task
    )


def _execute(
    run: RunInfo,
    workflow_name: str,
    *,
    slots: SlotStore | OnDemandStore,
    ledger: RunLedger,
    workflow: SlotWorkflow,
    on_task: TaskListener | None = None,
) -> SlotRunResult:
    """Run the workflow and record the outcome on the brief, in the ledger and, for
    unrecoverable failures, as a dead letter."""
    execution_id, brief_id = run.execution_id, run.brief_id
    # RESEARCHING, not GENERATING: the schema requires a topic for later statuses, and the
    # topic is only known once the DraftStore records the brief (Phase 7).
    slots.set_brief_status(brief_id, BriefStatus.RESEARCHING)
    payload = {"thread_id": run.thread_id, "brief_id": str(brief_id), "slot": run.slot.value}

    try:
        outcome = workflow.start(run, on_task)
    # A run boundary: any failure is recorded on the brief, in the ledger and as a dead
    # letter, then re-raised so the job exits non-zero (plan.md §19).
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        slots.set_brief_status(brief_id, BriefStatus.FAILED)
        ledger.finish(execution_id, RunStatus.FAILED, stage="workflow_error", failure_reason=reason)
        ledger.dead_letter(execution_id, workflow_name, payload, reason)
        raise

    if outcome.status in _DONE_OUTCOMES:
        slots.set_brief_status(brief_id, BriefStatus.COMPLETED)
        ledger.finish(execution_id, RunStatus.SUCCEEDED, stage=outcome.status)
    elif outcome.status == "failed":
        reason = outcome.detail or "workflow failed"
        slots.set_brief_status(brief_id, BriefStatus.FAILED)
        ledger.finish(
            execution_id, RunStatus.FAILED, stage="workflow_failed", failure_reason=reason
        )
        ledger.dead_letter(execution_id, workflow_name, payload, reason)
    else:  # incomplete: the checkpoint is kept and the next run resumes it
        ledger.finish(
            execution_id, RunStatus.FAILED, stage="incomplete", failure_reason=outcome.detail
        )
    return SlotRunResult(execution_id, outcome)
