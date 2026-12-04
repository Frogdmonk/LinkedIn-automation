"""Content patterns (plan.md §5 Agent 4): the current set of evidence-backed strategies."""

from collections.abc import Sequence

from supabase import Client

from app.database.repositories.base import execute, page_bounds
from app.schemas.content import ContentPattern, ContentPatternIn

_COLUMNS = (
    "id,pattern_name,description,topic,evidence_count,supporting_source_ids,"
    "confidence_score,last_observed_at"
)


class PatternRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def replace_patterns(self, patterns: Sequence[ContentPatternIn]) -> int:
        """Make the stored set equal to `patterns`: upsert by name, delete the rest.

        Patterns are recomputed from the retained corpus each run, so one that lost its
        evidence must disappear rather than linger with stale counts.
        """
        table = self._client.table("content_patterns")
        if patterns:
            execute(
                table.upsert(
                    [p.model_dump(mode="json") for p in patterns], on_conflict="pattern_name"
                )
            )
            names = [p.pattern_name for p in patterns]
            execute(self._client.table("content_patterns").delete().not_.in_("pattern_name", names))
        else:
            # PostgREST requires a filter on DELETE; this one matches every row.
            execute(table.delete().neq("pattern_name", ""))
        return len(patterns)

    def list_patterns(
        self, *, topic: str | None = None, offset: int = 0, limit: int = 20
    ) -> list[ContentPattern]:
        """Strongest patterns first, optionally limited to one topic."""
        start, end = page_bounds(offset, limit)
        request = self._client.table("content_patterns").select(_COLUMNS)
        if topic is not None:
            request = request.eq("topic", topic)
        response = execute(
            request.order("confidence_score", desc=True).order("pattern_name").range(start, end)
        )
        return [ContentPattern.model_validate(row) for row in response.data]
