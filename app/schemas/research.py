"""Research ingestion models (plan.md §2.2, §5 Agent 2, §12).

Enum values mirror the CHECK constraints in `0001_initial_schema.sql`;
`tests/unit/test_schemas.py` keeps the two in sync.
"""

from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    field_validator,
    model_validator,
)

from app.core.hashing import canonicalize_url

MAX_SCORE = 100


class SourceType(StrEnum):
    PRIMARY = "primary"
    OFFICIAL_DOCS = "official_docs"
    PEER_REVIEWED = "peer_reviewed"
    TECHNICAL_PUBLICATION = "technical_publication"
    CREATOR_CONTENT = "creator_content"
    USER_PROVIDED = "user_provided"


class CollectionMethod(StrEnum):
    CSV_IMPORT = "csv_import"
    JSON_IMPORT = "json_import"
    MANUAL_URL = "manual_url"
    USER_TEXT = "user_text"
    GITHUB_API = "github_api"
    HUGGINGFACE_API = "huggingface_api"
    ARXIV_API = "arxiv_api"
    RSS = "rss"
    AUTHORIZED_API = "authorized_api"


class PermissionStatus(StrEnum):
    USER_PROVIDED = "user_provided"
    AUTHORIZED = "authorized"
    PUBLIC_LICENSE = "public_license"
    PUBLIC_METADATA = "public_metadata"
    UNKNOWN = "unknown"


class RetrievalStatus(StrEnum):
    RETRIEVED = "retrieved"
    DISCOVERED_ONLY = "discovered_only"  # URL known, content not authorised/fetched
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class Platform(StrEnum):
    """Where a creator publishes (migration 0004, D-017)."""

    BLUESKY = "bluesky"
    DEVTO = "devto"
    LINKEDIN = "linkedin"
    OTHER = "other"


class PostAccessMethod(StrEnum):
    """How a creator post reached us. Never scraping (plan.md §2.2)."""

    CSV_IMPORT = "csv_import"
    JSON_IMPORT = "json_import"
    MANUAL_URL = "manual_url"
    USER_TEXT = "user_text"
    AUTHORIZED_API = "authorized_api"
    PUBLIC_API = "public_api"  # official, documented public API (D-017)


class ProvenanceStatus(StrEnum):
    USER_PROVIDED = "user_provided"
    AUTHORIZED = "authorized"
    PUBLIC_LICENSE = "public_license"
    UNKNOWN = "unknown"
    PUBLIC_API = "public_api"


class ResearchTopic(StrEnum):
    """Topic classification of a research source (migration 0003)."""

    GENERATIVE_AI = "generative_ai"
    AGENTIC_AI = "agentic_ai"
    RAG_VECTOR_DB = "rag_vector_db"
    AI_ENGINEERING = "ai_engineering"
    AI_RESEARCH = "ai_research"


def _validated_url(value: str) -> str:
    canonicalize_url(value)  # raises ValueError for anything that is not absolute http(s)
    return value.strip()


class ResearchSourceIn(BaseModel):
    """A research source to store (article, paper, repository, release, feed item)."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    source_type: SourceType
    source_url: str
    source_title: str | None = None
    publisher: str | None = None
    summary: str | None = None
    publication_date: AwareDatetime | None = None
    collection_method: CollectionMethod
    permission_status: PermissionStatus
    retrieval_status: RetrievalStatus
    reliability_score: float | None = Field(default=None, ge=0, le=MAX_SCORE)
    research_score: float | None = Field(default=None, ge=0, le=MAX_SCORE)
    topic: ResearchTopic | None = None
    retrieval_fingerprint: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("source_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return _validated_url(value)


class ResearchPostIn(BaseModel):
    """A creator post obtained through a permitted method.

    Engagement metrics are optional and stay `None` when unavailable: they are never
    estimated (plan.md §2.2, §5 Agent 3).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1)
    access_method: PostAccessMethod
    provenance_status: ProvenanceStatus
    creator_id: UUID | None = None
    source_id: UUID | None = None
    platform_post_id: str | None = None
    source_url: str | None = None
    post_date: AwareDatetime | None = None
    metrics_observed_at: AwareDatetime | None = None
    reactions: NonNegativeInt | None = None
    comments: NonNegativeInt | None = None
    reposts: NonNegativeInt | None = None
    views: NonNegativeInt | None = None
    follower_count: NonNegativeInt | None = None
    topic: str | None = None
    platform: Platform | None = None
    engagement_score: float | None = Field(default=None, ge=0, le=1)
    engagement_method: str | None = None
    is_sample: bool = False

    @field_validator("source_url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        return None if value is None else _validated_url(value)

    @model_validator(mode="after")
    def _metrics_need_observation_time(self) -> Self:
        metrics = (self.reactions, self.comments, self.reposts, self.views)
        if any(m is not None for m in metrics) and self.metrics_observed_at is None:
            raise ValueError("engagement metrics require metrics_observed_at")
        if self.engagement_score is not None and not self.engagement_method:
            raise ValueError("engagement_score requires engagement_method")
        return self


class AnalysisPost(BaseModel):
    """A stored platform post as read for content analysis (T4.10)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    content: str
    topic: str | None
    engagement_score: float | None
    post_date: datetime | None
    content_features: dict[str, JsonValue] | None


class ResearchPostHit(BaseModel):
    """A research post returned by retrieval (only the columns generation needs)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    content: str
    topic: str | None
    source_url: str | None
    post_date: datetime | None
    engagement_score: float | None
    quality_score: float | None


class TopResearchPost(BaseModel):
    """A research post as the dashboard lists it. Metrics stay None when unavailable."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    content: str
    creator_name: str | None
    platform: Platform | None
    source_url: str | None
    topic: str | None
    post_date: datetime | None
    metrics_observed_at: datetime | None
    reactions: int | None
    comments: int | None
    reposts: int | None
    engagement_score: float | None
    quality_score: float | None
    is_sample: bool
