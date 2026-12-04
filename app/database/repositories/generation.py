"""Generation slots and the execution ledger (plan.md §19, migration 0006)."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from supabase import Client

from app.database.repositories.base import execute
from app.schemas.generation import BriefStatus, ScheduledSlot

MAX_RECENT_TOPICS = 30
MAX_FAILURE_CHARS = 1_000


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class SlotClaim:
    brief_id: UUID
    claimed: bool  # True: this execution owns the slot
    retry: bool  # True: the slot's previous run failed; start a fresh thread
    status: BriefStatus


class GenerationRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def claim_slot(
        self, generation_date: date, slot: ScheduledSlot, execution_id: UUID
    ) -> SlotClaim:
        response = execute(
            self._client.rpc(
                "claim_generation_slot",
                {
                    "p_date": generation_date.isoformat(),
                    "p_slot": slot.value,
                    "p_execution_id": str(execution_id),
                },
            )
        )
        (row,) = response.data
        return SlotClaim(
            brief_id=UUID(row["brief_id"]),
            claimed=row["claimed"],
            retry=row["retry"],
            status=BriefStatus(row["generation_status"]),
        )

    def set_brief_status(self, brief_id: UUID, status: BriefStatus) -> None:
        execute(
            self._client.table("daily_briefs")
            .update({"generation_status": status.value})
            .eq("id", str(brief_id))
        )

    def recent_topics(self, since: date) -> list[str]:
        """Topics of recent briefs, newest first (diversity: avoid repeats)."""
        response = execute(
            self._client.table("daily_briefs")
            .select("topic")
            .gte("generation_date", since.isoformat())
            .not_.is_("topic", "null")
            .order("generation_date", desc=True)
            .limit(MAX_RECENT_TOPICS)
        )
        return [row["topic"] for row in response.data]

    def slot_topic(self, generation_date: date, slot: ScheduledSlot) -> str | None:
        response = execute(
            self._client.table("daily_briefs")
            .select("topic")
            .eq("generation_date", generation_date.isoformat())
            .eq("scheduled_slot", slot.value)
            .limit(1)
        )
        return response.data[0]["topic"] if response.data else None


class WorkflowRunRepository:
    """workflow_runs (execution ledger) and dead_letters."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def start(
        self,
        execution_id: UUID,
        workflow: str,
        generation_date: date | None = None,
        slot: ScheduledSlot | None = None,
    ) -> None:
        execute(
            self._client.table("workflow_runs").insert(
                {
                    "id": str(execution_id),
                    "workflow": workflow,
                    "generation_date": generation_date.isoformat() if generation_date else None,
                    "scheduled_slot": slot.value if slot else None,
                    "stage": "started",
                }
            )
        )

    def finish(
        self,
        execution_id: UUID,
        status: RunStatus,
        *,
        stage: str,
        failure_reason: str | None = None,
    ) -> None:
        """Close the run, totalling the tokens its LLM calls used (llm_usage ledger)."""
        usage = execute(
            self._client.table("llm_usage")
            .select("provider,input_tokens,output_tokens")
            .eq("execution_id", str(execution_id))
        ).data
        providers = Counter(row["provider"] for row in usage)
        update: dict[str, Any] = {
            "status": status.value,
            "stage": stage,
            "completed_at": datetime.now(UTC).isoformat(),
            "input_tokens": sum(row["input_tokens"] for row in usage),
            "output_tokens": sum(row["output_tokens"] for row in usage),
            "provider": providers.most_common(1)[0][0] if providers else None,
            "failure_reason": failure_reason[:MAX_FAILURE_CHARS] if failure_reason else None,
        }
        execute(self._client.table("workflow_runs").update(update).eq("id", str(execution_id)))

    def dead_letter(
        self, execution_id: UUID, job_type: str, payload: dict[str, Any], error: str
    ) -> None:
        execute(
            self._client.table("dead_letters").insert(
                {
                    "execution_id": str(execution_id),
                    "job_type": job_type,
                    "payload": payload,
                    "error": error[:MAX_FAILURE_CHARS],
                }
            )
        )
