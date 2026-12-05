"""Creator research registry models (plan.md §5 Agent 1, §12)."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.hashing import canonicalize_url
from app.schemas.research import Platform

MAX_SCORE = 100


class CreatorCategory(StrEnum):
    """Research categories and their target counts (plan.md §5)."""

    GENERATIVE_AI = "generative_ai"
    AGENTIC_AI = "agentic_ai"
    RAG_VECTOR_DB = "rag_vector_db"
    AI_ENGINEERING = "ai_engineering"
    AI_RESEARCH = "ai_research"
    AI_FOUNDERS = "ai_founders"
    AI_EDUCATORS = "ai_educators"


class CreatorAccessStatus(StrEnum):
    UNVERIFIED = "unverified"
    PUBLIC_METADATA_ONLY = "public_metadata_only"
    USER_PROVIDED = "user_provided"
    AUTHORIZED = "authorized"
    UNAVAILABLE = "unavailable"
    PUBLIC_API = "public_api"


class CreatorIn(BaseModel):
    """A creator to register. `profile_url` is stored in canonical form."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    display_name: str = Field(min_length=1)
    profile_url: str
    platform: Platform
    categories: frozenset[CreatorCategory] = Field(min_length=1)
    platform_handle: str | None = None
    discovery_source: str = Field(min_length=1)
    relevance_score: float | None = Field(default=None, ge=0, le=MAX_SCORE)
    access_status: CreatorAccessStatus = CreatorAccessStatus.UNVERIFIED
    notes: str | None = None
    is_sample: bool = False

    @field_validator("profile_url")
    @classmethod
    def _canonical_profile_url(cls, value: str) -> str:
        return canonicalize_url(value)


class CreatorSummary(BaseModel):
    """A creator as listed in the dashboard."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    display_name: str
    profile_url: str
    relevance_score: float | None
    access_status: CreatorAccessStatus
    last_verified_at: datetime | None
    categories: frozenset[CreatorCategory]
    post_count: int = 0
