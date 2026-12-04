"""Types shared by creator platforms."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.research.ingestion import FetchContext
from app.schemas.research import Platform


@dataclass(frozen=True, slots=True)
class PlatformPost:
    """A public post with the engagement counts the platform reports. A metric the
    platform does not expose is None, never 0 (plan.md §5 Agent 3)."""

    platform: Platform
    post_id: str  # globally unique, e.g. an at:// URI or "devto:<id>"
    url: str
    author_handle: str
    author_name: str
    author_url: str
    text: str
    created_at: datetime
    reactions: int | None
    comments: int | None
    reposts: int | None
    discovered_via: str
    full_text_ref: str | None = None  # platform reference used to fetch full text later


class CreatorPlatform(Protocol):
    @property
    def platform(self) -> Platform: ...

    def search_top_posts(self, context: FetchContext) -> list[PlatformPost]:
        """Highest-engagement topical posts since `context.since`, across topic queries."""
        ...

    def recent_posts(self, handle: str, context: FetchContext) -> list[PlatformPost]:
        """The author's recent original posts, newest first (used for the window and the
        creator baseline)."""
        ...

    def full_text(self, post: PlatformPost, context: FetchContext) -> str:
        """The post's complete text for pattern analysis."""
        ...
