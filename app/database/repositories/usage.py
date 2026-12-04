"""LLM usage ledger (plan.md §6, §15): the source for daily budget enforcement."""

from datetime import datetime

from supabase import Client

from app.database.repositories.base import execute
from app.schemas.llm import LLMUsageRecord, UsageTotals


class UsageRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def record(self, usage: LLMUsageRecord) -> None:
        execute(self._client.table("llm_usage").insert(usage.model_dump(mode="json")))

    def totals_since(self, since: datetime) -> list[UsageTotals]:
        """Per-provider request and token totals since `since` (must be timezone-aware)."""
        if since.tzinfo is None:
            raise ValueError("since must be timezone-aware")
        response = execute(self._client.rpc("llm_usage_totals", {"p_since": since.isoformat()}))
        return [UsageTotals.model_validate(row) for row in response.data]
