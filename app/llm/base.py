"""Types shared by the LLM gateway and providers."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.schemas.llm import LLMProvider

type Role = Literal["system", "user", "assistant"]
type ReasoningEffort = Literal["low", "medium", "high"]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class CompletionRequest:
    """What a provider receives. `json_schema` enables strict structured output."""

    task_name: str
    messages: tuple[ChatMessage, ...]
    max_output_tokens: int
    temperature: float
    json_schema: dict[str, Any] | None = None
    schema_name: str = "response"
    # Reasoning models spend hidden tokens before answering; "low" suits simple
    # classification. None leaves the provider default.
    reasoning_effort: ReasoningEffort | None = None


@dataclass(frozen=True, slots=True)
class RateLimitSnapshot:
    """Token headroom reported by the provider after a call (Groq sends these headers)."""

    remaining_tokens: int | None = None
    reset_tokens_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class CompletionResult:
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    finish_reason: str | None
    rate_limit: RateLimitSnapshot


@dataclass(frozen=True, slots=True)
class ModelHealth:
    provider: LLMProvider
    model: str
    available: bool
    detail: str


class ChatProvider(Protocol):
    @property
    def name(self) -> LLMProvider: ...

    @property
    def model(self) -> str: ...

    @property
    def max_request_tokens(self) -> int: ...

    @property
    def reasoning_allowance_tokens(self) -> int: ...

    def complete(self, request: CompletionRequest) -> CompletionResult: ...


def estimate_tokens(messages: tuple[ChatMessage, ...]) -> int:
    """Rough prompt size: about 4 characters per token plus per-message overhead.

    Deliberately conservative (overestimates English). Used only for pre-flight ceiling and
    pacing checks; real counts come from the provider's `usage` block.
    """
    chars_per_token, overhead_per_message = 4, 8
    return sum(len(m.content) // chars_per_token + overhead_per_message for m in messages)
