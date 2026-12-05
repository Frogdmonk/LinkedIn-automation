"""Read-only counts and recent runs for the dashboard overview (T8.3).

Counts are `count=exact` head requests, so no rows are transferred.
"""

from dataclasses import dataclass
from datetime import datetime

from postgrest.types import CountMethod
from supabase import Client

from app.database.repositories.base import execute

MAX_RECENT_RUNS = 10


@dataclass(frozen=True, slots=True)
class CorpusSize:
    research_sources: int
    research_posts: int
    creators: int


@dataclass(frozen=True, slots=True)
class RunRecord:
    workflow: str
    status: str
    stage: str | None
    started_at: datetime
    failure_reason: str | None


class InsightsRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def _count(self, table: str) -> int:
        response = execute(
            self._client.table(table).select("id", count=CountMethod.exact, head=True)
        )
        return response.count or 0

    def corpus_size(self) -> CorpusSize:
        return CorpusSize(
            research_sources=self._count("research_sources"),
            research_posts=self._count("research_posts"),
            creators=self._count("creators"),
        )

    def recent_runs(self, since: datetime, *, limit: int = MAX_RECENT_RUNS) -> list[RunRecord]:
        """Workflow runs since `since`, newest first (the execution ledger)."""
        response = execute(
            self._client.table("workflow_runs")
            .select("workflow,status,stage,started_at,failure_reason")
            .gte("started_at", since.isoformat())
            .order("started_at", desc=True)
            .limit(max(1, min(limit, MAX_RECENT_RUNS)))
        )
        return [
            RunRecord(
                workflow=r["workflow"],
                status=r["status"],
                stage=r["stage"],
                started_at=datetime.fromisoformat(r["started_at"]),
                failure_reason=r["failure_reason"],
            )
            for r in response.data
        ]
