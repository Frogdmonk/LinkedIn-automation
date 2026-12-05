"""What the dashboard shows and acts on (plan.md §11, §13): a post under review, with the
exact version, image and approval the reviewer sees.

`PostReview` is a validated snapshot. Review actions send back the status and version it
was loaded with, so the database can refuse an action based on a stale screen.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.generation import ContentFormat, ImageChoice, ScheduledSlot, render_post_text
from app.schemas.post import PostStatus


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class PostVersionView(_Frozen):
    version: int
    hook: str
    body: str
    takeaway: str | None
    cta: str | None
    hashtags: list[str]
    content_hash: str
    edited_by: str | None
    created_at: datetime

    def rendered_text(self) -> str:
        return render_post_text(self.hook, self.body, self.takeaway, self.cta, self.hashtags)


class ImageView(_Frozen):
    id: UUID
    provider: str
    license_code: str | None
    image_url: str | None
    landing_url: str | None
    creator_name: str | None
    attribution_text: str | None
    svg_markup: str | None
    width: int | None
    height: int | None

    def to_choice(self) -> ImageChoice:
        """The stored image as a choice (re-validated: provider licence and URL rules)."""
        return ImageChoice.model_validate(self.model_dump(exclude={"id"}))


class SourceView(_Frozen):
    id: UUID
    title: str
    url: str
    publisher: str | None
    publication_date: datetime | None


class ApprovalView(_Frozen):
    id: UUID
    approved_version: int
    content_hash: str
    image_id: UUID | None
    approved_by: str
    approved_at: datetime


class PostReview(_Frozen):
    post_id: UUID
    generation_date: date
    slot: ScheduledSlot
    topic: str
    content_format: ContentFormat | None
    research_summary: dict[str, Any]
    status: PostStatus
    quality_score: float | None
    originality_score: float | None
    quality_breakdown: dict[str, float]
    hook_type: str | None
    structure: str | None
    scheduled_for: datetime | None
    version: PostVersionView
    image: ImageView | None
    sources: list[SourceView]
    approval: ApprovalView | None  # the active (unrevoked) approval, if any

    @property
    def approval_matches(self) -> bool:
        """The active approval covers exactly this version's text and this image
        (plan.md §11). Anything else is a stale approval."""
        a = self.approval
        return (
            a is not None
            and a.approved_version == self.version.version
            and a.content_hash == self.version.content_hash
            and a.image_id == (self.image.id if self.image else None)
        )


class PostSummary(_Frozen):
    """One row of the content history: no text bodies or image markup."""

    post_id: UUID
    generation_date: date
    slot: ScheduledSlot
    topic: str
    content_format: ContentFormat | None
    status: PostStatus
    quality_score: float | None
    current_version: int
    created_at: datetime


class CandidateView(_Frozen):
    image: ImageView
    rank: int
    relevance_score: float | None
