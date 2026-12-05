"""Creator registry (plan.md §5 Agent 1)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from supabase import Client

from app.database.repositories.base import execute, page_bounds
from app.schemas.creator import CreatorIn, CreatorSummary

_SUMMARY_COLUMNS = (
    "id,display_name,profile_url,relevance_score,access_status,last_verified_at,"
    "creator_categories(category),research_posts(count)"
)


class CreatorRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def upsert_creators(self, creators: Sequence[CreatorIn]) -> dict[str, UUID]:
        """Insert or update creators by canonical profile URL and add their categories.
        Returns profile URL → creator ID.

        Two requests, not atomic. A failure between them leaves a creator without some
        categories, and re-running the import repairs it because both steps are idempotent.
        Categories are only ever added, never removed.
        """
        by_url = {c.profile_url: c for c in creators}
        if not by_url:
            return {}
        rows = [c.model_dump(mode="json", exclude={"categories"}) for c in by_url.values()]
        response = execute(self._client.table("creators").upsert(rows, on_conflict="profile_url"))
        ids = {row["profile_url"]: row["id"] for row in response.data}
        category_rows = [
            {"creator_id": ids[url], "category": category.value}
            for url, creator in by_url.items()
            for category in sorted(creator.categories)
        ]
        execute(
            self._client.table("creator_categories").upsert(
                category_rows, on_conflict="creator_id,category", ignore_duplicates=True
            )
        )
        return {url: UUID(str(creator_id)) for url, creator_id in ids.items()}

    def purge_stale_creators(self, older_than: datetime) -> int:
        """Delete auto-discovered creators not re-selected since `older_than`. Each run's
        upsert bumps `updated_at`, and their posts keep `creator_id = NULL` via the FK."""
        response = execute(
            self._client.table("creators")
            .delete()
            .eq("access_status", "public_api")
            .lt("updated_at", older_than.isoformat())
        )
        return len(response.data)

    def list_creators(self, *, offset: int = 0, limit: int = 50) -> list[CreatorSummary]:
        """Creators by relevance, paginated (never an unbounded query)."""
        start, end = page_bounds(offset, limit)
        response = execute(
            self._client.table("creators")
            .select(_SUMMARY_COLUMNS)
            .order("relevance_score", desc=True, nullsfirst=False)
            .order("display_name")
            .range(start, end)
        )
        return [
            CreatorSummary.model_validate(
                {
                    **{
                        k: v
                        for k, v in row.items()
                        if k not in ("creator_categories", "research_posts")
                    },
                    "categories": [c["category"] for c in row["creator_categories"]],
                    # PostgREST aggregate embedding: [{"count": n}] (one query, no N+1)
                    "post_count": row["research_posts"][0]["count"],
                }
            )
            for row in response.data
        ]
