"""Posts under review: dashboard reads and the atomic review actions (migration 0008).

A post is read in one request with embedded relations (brief, sources, current image,
versions with their approvals), so the studio never issues per-post follow-up queries.
List views select summary columns only: no bodies, no SVG markup.
"""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

from postgrest.types import CountMethod
from supabase import Client

from app.database.repositories.base import MAX_PAGE_SIZE, execute, page_bounds
from app.schemas.generation import ContentFormat, ScheduledSlot
from app.schemas.post import PostStatus
from app.schemas.review import (
    ApprovalView,
    CandidateView,
    ImageView,
    PostReview,
    PostSummary,
    PostVersionView,
    SourceView,
)

_SLOT_ORDER = {slot: i for i, slot in enumerate(ScheduledSlot)}  # morning, evening, on-demand
_IMAGE = (
    "id,provider,license_code,image_url,landing_url,creator_name,attribution_text,"
    "svg_markup,width,height"
)
_REVIEW = (
    "id,status,current_version,quality_score,originality_score,quality_breakdown,"
    "hook_type,structure,scheduled_for,"
    "daily_briefs!inner(generation_date,scheduled_slot,topic,content_format,research_summary,"
    "brief_sources(research_sources(id,source_title,source_url,publisher,publication_date))),"
    f"images!generated_posts_image_id_fkey({_IMAGE}),"
    "post_versions(version,hook,body,takeaway,cta,hashtags,content_hash,edited_by,created_at,"
    "approvals(id,approved_version,content_hash,image_id,approved_by,approved_at,revoked_at))"
)
_SUMMARY = (
    "id,status,quality_score,current_version,created_at,"
    "daily_briefs!inner(generation_date,scheduled_slot,topic,content_format)"
)


def _review(row: dict[str, Any]) -> PostReview:
    brief = row["daily_briefs"]
    versions = {v["version"]: v for v in row["post_versions"]}
    current = versions[row["current_version"]]
    approvals = [a for v in row["post_versions"] for a in v["approvals"] if not a["revoked_at"]]
    return PostReview(
        post_id=row["id"],
        generation_date=brief["generation_date"],
        slot=brief["scheduled_slot"],
        topic=brief["topic"],
        content_format=brief["content_format"],
        research_summary=brief["research_summary"] or {},
        status=row["status"],
        quality_score=row["quality_score"],
        originality_score=row["originality_score"],
        quality_breakdown=row["quality_breakdown"] or {},
        hook_type=row["hook_type"],
        structure=row["structure"],
        scheduled_for=row["scheduled_for"],
        version=PostVersionView.model_validate(current),
        image=ImageView.model_validate(row["images"]) if row["images"] else None,
        sources=[
            SourceView(
                id=s["id"],
                title=s["source_title"] or s["source_url"],
                url=s["source_url"],
                publisher=s["publisher"],
                publication_date=s["publication_date"],
            )
            for link in brief["brief_sources"]
            if (s := link["research_sources"])
        ],
        approval=ApprovalView.model_validate(approvals[0]) if approvals else None,
    )


def _summary(row: dict[str, Any]) -> PostSummary:
    brief = row["daily_briefs"]
    return PostSummary(
        post_id=row["id"],
        generation_date=brief["generation_date"],
        slot=brief["scheduled_slot"],
        topic=brief["topic"],
        content_format=brief["content_format"],
        status=row["status"],
        quality_score=row["quality_score"],
        current_version=row["current_version"],
        created_at=row["created_at"],
    )


class ReviewRepository:
    def __init__(self, client: Client) -> None:
        self._client = client

    # ------------------------------------------------------------------ reads
    def posts_for_date(self, generation_date: date) -> list[PostReview]:
        """The day's posts (at most one per slot), morning first."""
        response = execute(
            self._client.table("generated_posts")
            .select(_REVIEW)
            .eq("daily_briefs.generation_date", generation_date.isoformat())
            .limit(MAX_PAGE_SIZE)
        )
        return sorted((_review(r) for r in response.data), key=lambda p: _SLOT_ORDER[p.slot])

    def post(self, post_id: UUID) -> PostReview | None:
        response = execute(
            self._client.table("generated_posts").select(_REVIEW).eq("id", str(post_id))
        )
        return _review(response.data[0]) if response.data else None

    def history(
        self,
        *,
        statuses: Sequence[PostStatus] = (),
        formats: Sequence[ContentFormat] = (),
        since: date | None = None,
        until: date | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[PostSummary], int]:
        """A page of posts, newest first, filtered in the database; and the total count."""
        start, end = page_bounds(offset, limit)
        query = self._client.table("generated_posts").select(_SUMMARY, count=CountMethod.exact)
        if statuses:
            query = query.in_("status", [s.value for s in statuses])
        if formats:
            query = query.in_("daily_briefs.content_format", [f.value for f in formats])
        if since:
            query = query.gte("daily_briefs.generation_date", since.isoformat())
        if until:
            query = query.lte("daily_briefs.generation_date", until.isoformat())
        response = execute(query.order("created_at", desc=True).range(start, end))
        return [_summary(r) for r in response.data], response.count or 0

    def candidates(self, post_id: UUID) -> list[CandidateView]:
        response = execute(
            self._client.table("image_candidates")
            .select(f"rank,relevance_score,images({_IMAGE})")
            .eq("post_id", str(post_id))
            .order("rank")
            .limit(MAX_PAGE_SIZE)
        )
        return [
            CandidateView(
                image=ImageView.model_validate(r["images"]),
                rank=r["rank"],
                relevance_score=r["relevance_score"],
            )
            for r in response.data
        ]

    def status_counts(self) -> dict[PostStatus, int]:
        """Posts per status (a handful of rows: status is low-cardinality)."""
        counts = dict.fromkeys(PostStatus, 0)
        for status in PostStatus:
            response = execute(
                self._client.table("generated_posts")
                .select("id", count=CountMethod.exact, head=True)
                .eq("status", status.value)
            )
            counts[status] = response.count or 0
        return counts

    # ------------------------------------------------------------------ actions
    def _rpc(self, function: str, params: dict[str, Any]) -> Any:
        return execute(self._client.rpc(function, params)).data

    def approve(self, post: PostReview, actor: str) -> UUID:
        return UUID(
            self._rpc(
                "approve_post",
                {
                    "p_post_id": str(post.post_id),
                    "p_version": post.version.version,
                    "p_content_hash": post.version.content_hash,
                    "p_image_id": str(post.image.id) if post.image else None,
                    "p_actor": actor,
                },
            )
        )

    def reject(self, post: PostReview, actor: str, reason: str) -> None:
        self._rpc(
            "reject_post",
            {
                "p_post_id": str(post.post_id),
                "p_expected_status": post.status.value,
                "p_actor": actor,
                "p_reason": reason,
            },
        )

    def edit(self, post: PostReview, version: dict[str, Any], actor: str) -> int:
        """`version`: hook, body, takeaway, cta, hashtags and content_hash."""
        return int(
            self._rpc(
                "edit_post",
                {
                    "p_post_id": str(post.post_id),
                    "p_expected_status": post.status.value,
                    "p_expected_version": post.version.version,
                    **{f"p_{key}": value for key, value in version.items()},
                    "p_actor": actor,
                },
            )
        )

    def change_image(self, post: PostReview, image: dict[str, Any], actor: str) -> UUID:
        return UUID(
            self._rpc(
                "change_post_image",
                {
                    "p_post_id": str(post.post_id),
                    "p_expected_status": post.status.value,
                    "p_image": image,
                    "p_actor": actor,
                },
            )
        )

    def schedule(self, post: PostReview, when: datetime, actor: str) -> None:
        self._rpc(
            "schedule_post",
            {"p_post_id": str(post.post_id), "p_scheduled_for": when.isoformat(), "p_actor": actor},
        )
