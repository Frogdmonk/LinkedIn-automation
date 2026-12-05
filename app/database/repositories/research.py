"""Research sources and posts (plan.md §5 Agent 2, §8)."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from postgrest.types import CountMethod
from supabase import Client

from app.core.hashing import canonicalize_url, content_hash, normalized_text_hash
from app.database.repositories.base import MAX_PAGE_SIZE, execute, page_bounds
from app.schemas.generation import ContextSource
from app.schemas.research import (
    AnalysisPost,
    CollectionMethod,
    ResearchPostHit,
    ResearchPostIn,
    ResearchSourceIn,
    ResearchTopic,
    TopResearchPost,
)

INSERT_BATCH_SIZE = 200
# Columns that are unique in research_posts; a row repeating any of them is a duplicate.
_UNIQUE_POST_KEYS = ("platform_post_id", "canonical_url", "content_hash", "normalized_hash")
_HIT_COLUMNS = "id,content,topic,source_url,post_date,engagement_score,quality_score"
_ANALYSIS_COLUMNS = "id,content,topic,engagement_score,post_date,content_features"
MAX_ANALYSIS_POSTS = 500
_CONTEXT_COLUMNS = "id,source_title,source_url,summary,topic,research_score,publication_date"
_TOP_COLUMNS = (
    "id,content,platform,source_url,topic,post_date,metrics_observed_at,reactions,comments,"
    "reposts,engagement_score,quality_score,is_sample,creators(display_name)"
)


@dataclass(frozen=True, slots=True)
class InsertResult:
    submitted: int
    inserted: int

    @property
    def skipped_duplicates(self) -> int:
        return self.submitted - self.inserted


def post_row(post: ResearchPostIn) -> dict[str, Any]:
    """Serialise a post with its derived dedup keys (canonical URL and both hashes)."""
    row = post.model_dump(mode="json")
    row["canonical_url"] = canonicalize_url(post.source_url) if post.source_url else None
    row["content_hash"] = content_hash(post.content)
    row["normalized_hash"] = normalized_text_hash(post.content)
    return row


def dedupe_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop rows that repeat any unique key of an earlier row in the batch. O(n) with sets."""
    seen: set[tuple[str, Any]] = set()
    unique: list[dict[str, Any]] = []
    for row in rows:
        keys = {(key, row[key]) for key in _UNIQUE_POST_KEYS if row.get(key) is not None}
        if keys.isdisjoint(seen):
            seen |= keys
            unique.append(row)
    return unique


def _batches(rows: Sequence[dict[str, Any]], size: int) -> Iterator[Sequence[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def _context_source(row: dict[str, Any]) -> ContextSource:
    return ContextSource(
        id=row["id"],
        title=row["source_title"] or row["source_url"],
        url=row["source_url"],
        summary=row["summary"],
        topic=row["topic"],
        research_score=row["research_score"],
        publication_date=row["publication_date"],
    )


class ResearchRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    def upsert_sources(self, sources: Sequence[ResearchSourceIn]) -> dict[str, UUID]:
        """Insert or refresh sources keyed by canonical URL. Returns canonical URL → ID.

        A re-ingested source is overwritten with the latest retrieval, which is the
        authoritative copy.
        """
        rows = {
            canonicalize_url(s.source_url): {
                **s.model_dump(mode="json"),
                "canonical_url": canonicalize_url(s.source_url),
            }
            for s in sources
        }
        if not rows:
            return {}
        response = execute(
            self._client.table("research_sources").upsert(
                list(rows.values()), on_conflict="canonical_url"
            )
        )
        return {row["canonical_url"]: UUID(row["id"]) for row in response.data}

    def insert_new_posts(self, posts: Sequence[ResearchPostIn]) -> InsertResult:
        """Insert posts, skipping duplicates on any unique key, in batches."""
        rows = dedupe_rows([post_row(p) for p in posts])
        inserted = 0
        for batch in _batches(rows, INSERT_BATCH_SIZE):
            response = execute(self._client.rpc("insert_research_posts", {"p_rows": list(batch)}))
            inserted += int(response.data)
        return InsertResult(submitted=len(posts), inserted=inserted)

    def upsert_platform_posts(self, posts: Sequence[ResearchPostIn]) -> int:
        """Insert platform posts or refresh their metrics, keyed on `platform_post_id`
        (migration 0004). Returns the number of rows inserted or updated."""
        if any(p.platform_post_id is None for p in posts):
            raise ValueError("platform posts require platform_post_id")
        rows = [post_row(p) for p in posts]
        affected = 0
        for batch in _batches(rows, INSERT_BATCH_SIZE):
            response = execute(self._client.rpc("upsert_platform_posts", {"p_rows": list(batch)}))
            affected += int(response.data)
        return affected

    def posts_for_analysis(
        self, since: datetime, *, include_samples: bool = False
    ) -> list[AnalysisPost]:
        """Public-API posts from `since` onwards, best engagement first, bounded. Sample
        fixtures are excluded unless requested, so they never shape real patterns."""
        request = (
            self._client.table("research_posts")
            .select(_ANALYSIS_COLUMNS)
            .eq("access_method", "public_api")
            .gte("post_date", since.isoformat())
        )
        if not include_samples:
            request = request.eq("is_sample", False)
        response = execute(
            request.order("engagement_score", desc=True, nullsfirst=False).limit(MAX_ANALYSIS_POSTS)
        )
        return [AnalysisPost.model_validate(row) for row in response.data]

    def save_content_features(self, post_id: UUID, features: dict[str, Any]) -> None:
        execute(
            self._client.table("research_posts")
            .update({"content_features": features})
            .eq("id", str(post_id))
        )

    def top_sources(
        self,
        since: datetime,
        *,
        limit: int = 12,
        methods: Sequence[CollectionMethod] = (),
    ) -> list[ContextSource]:
        """Highest research-score sources published since `since`, optionally only from
        some collection methods (generation context; trend pages)."""
        query = (
            self._client.table("research_sources")
            .select(_CONTEXT_COLUMNS)
            .gte("publication_date", since.isoformat())
        )
        if methods:
            query = query.in_("collection_method", [m.value for m in methods])
        response = execute(
            query.order("research_score", desc=True, nullsfirst=False).limit(
                max(1, min(limit, MAX_PAGE_SIZE))
            )
        )
        return [_context_source(row) for row in response.data]

    def search_sources(
        self, query: str, since: datetime, *, limit: int = 12, any_word: bool = False
    ) -> list[ContextSource]:
        """Full-text search (D-009) over recent sources, best research score first.
        `any_word` matches sources containing any of the query's words, not all of them."""
        words = " or ".join(query.split()) if any_word else query
        response = execute(
            self._client.table("research_sources")
            .select(_CONTEXT_COLUMNS)
            .text_search("fts", words, options={"type": "web_search", "config": "english"})
            .gte("publication_date", since.isoformat())
            .order("research_score", desc=True, nullsfirst=False)
            .limit(max(1, min(limit, MAX_PAGE_SIZE)))
        )
        return [_context_source(row) for row in response.data]

    def source_texts(self, ids: Sequence[UUID]) -> dict[UUID, str]:
        """Title and summary of the given sources, for the originality check (T7.6)."""
        if not ids:
            return {}
        response = execute(
            self._client.table("research_sources")
            .select("id,source_title,summary")
            .in_("id", [str(i) for i in ids[:MAX_PAGE_SIZE]])
        )
        return {
            UUID(row["id"]): f"{row['source_title'] or ''}\n{row['summary'] or ''}"
            for row in response.data
        }

    def topic_counts(self, since: datetime, until: datetime) -> dict[ResearchTopic, int]:
        """Sources per topic published in [since, until): one exact head count per topic,
        so the numbers are exact without transferring rows."""
        counts: dict[ResearchTopic, int] = {}
        for topic in ResearchTopic:
            response = execute(
                self._client.table("research_sources")
                .select("id", count=CountMethod.exact, head=True)
                .eq("topic", topic.value)
                .gte("publication_date", since.isoformat())
                .lt("publication_date", until.isoformat())
            )
            counts[topic] = response.count or 0
        return counts

    def top_posts(self, *, offset: int = 0, limit: int = 20) -> tuple[list[TopResearchPost], int]:
        """Research posts by engagement score (unscored last), with the total count."""
        start, end = page_bounds(offset, limit)
        response = execute(
            self._client.table("research_posts")
            .select(_TOP_COLUMNS, count=CountMethod.exact)
            .order("engagement_score", desc=True, nullsfirst=False)
            .order("post_date", desc=True)
            .range(start, end)
        )
        posts = [
            TopResearchPost.model_validate(
                {
                    **{k: v for k, v in row.items() if k != "creators"},
                    "creator_name": (row.get("creators") or {}).get("display_name"),
                }
            )
            for row in response.data
        ]
        return posts, response.count or 0

    def purge_platform_posts(self, older_than: datetime) -> int:
        """Delete public-API posts whose metrics were last refreshed before `older_than`.
        Bounded retention keeps the database small and lets upstream deletions
        propagate (Bluesky developer guidelines)."""
        response = execute(
            self._client.table("research_posts")
            .delete()
            .eq("access_method", "public_api")
            .lt("metrics_observed_at", older_than.isoformat())
        )
        return len(response.data)

    def search_posts(
        self, query: str, *, limit: int = 20, include_samples: bool = False
    ) -> list[ResearchPostHit]:
        """Full-text search (D-009), best engagement first, bounded result size.

        Sample fixtures are excluded unless explicitly requested, so they can never reach
        generation as if they were real data (CLAUDE.md §4).
        """
        request = (
            self._client.table("research_posts")
            .select(_HIT_COLUMNS)
            .text_search("fts", query, options={"type": "plain", "config": "english"})
        )
        if not include_samples:
            request = request.eq("is_sample", False)
        response = execute(
            request.order("engagement_score", desc=True, nullsfirst=False).limit(
                max(1, min(limit, MAX_PAGE_SIZE))
            )
        )
        return [ResearchPostHit.model_validate(row) for row in response.data]
