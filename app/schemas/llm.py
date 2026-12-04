"""LLM usage ledger models (plan.md §6)."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt


class LLMProvider(StrEnum):
    GROQ = "groq"
    OPENROUTER = "openrouter"


class RequestStatus(StrEnum):
    SUCCESS = "success"
    ERROR = "error"
    RATE_LIMITED = "rate_limited"
    INVALID_OUTPUT = "invalid_output"
    TIMEOUT = "timeout"


class LLMUsageRecord(BaseModel):
    """One provider call, recorded whether it succeeded or not."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: LLMProvider
    model: str = Field(min_length=1)
    task_name: str = Field(min_length=1)
    request_status: RequestStatus
    duration_ms: NonNegativeInt
    input_tokens: NonNegativeInt = 0
    output_tokens: NonNegativeInt = 0
    estimated_cost_usd: float = Field(default=0, ge=0)
    execution_id: UUID | None = None
    error_code: str | None = None


class UsageTotals(BaseModel):
    """Aggregated usage for one provider over a period."""

    model_config = ConfigDict(frozen=True)

    provider: LLMProvider
    requests: NonNegativeInt
    input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt
