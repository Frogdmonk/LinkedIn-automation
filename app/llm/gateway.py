"""The single entry point for model calls (plan.md §6, CLAUDE.md §10).

For each request the gateway walks the providers in priority order. For a provider it:
1. skips it if the daily budget or the per-request token ceiling rules it out;
2. waits, if the last rate-limit headers show too little token headroom;
3. calls it, retrying transient failures with exponential backoff and jitter, and honouring
   `retry-after` on HTTP 429 up to a cap;
4. validates structured output and allows a bounded number of repair attempts;
5. moves on to the next provider when this one is exhausted.

Every provider call is recorded in the usage ledger. All loops are bounded: at most
`max_attempts_per_provider` calls per provider, and no infinite retries (plan.md §6).
"""

import logging
import random
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

import httpx
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import (
    BudgetExhaustedError,
    InvalidOutputError,
    LLMUnavailableError,
    ProviderError,
    RateLimitedError,
    RequestTooLargeError,
)
from app.llm.base import (
    ChatMessage,
    ChatProvider,
    CompletionRequest,
    CompletionResult,
    RateLimitSnapshot,
    ReasoningEffort,
    estimate_tokens,
)
from app.llm.providers import build_providers
from app.llm.structured import parse_structured, strict_json_schema
from app.llm.usage_tracker import UsageLedger, UsageTracker
from app.schemas.llm import LLMProvider, LLMUsageRecord, RequestStatus

log = logging.getLogger(__name__)

REPAIR_INSTRUCTION = (
    "Your previous reply was rejected: {error}. Reply again with only a JSON object that "
    "matches the required schema exactly, with no commentary and no code fences."
)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts_per_provider: int = 3
    max_repairs: int = 1
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 20.0
    # Groq's token limit is per minute (D-014), so any 429 clears within 60 s; a shorter
    # cap failed back-to-back calls that each need half the window (2026-12-04).
    max_rate_limit_wait_seconds: float = 60.0


class _SkipProvider(Exception):  # noqa: N818 - control-flow signal, not an error
    """Internal signal: this provider cannot serve the request, so try the next one."""

    def __init__(self, reason: str, kind: str) -> None:
        super().__init__(reason)
        self.kind = kind


class LLMGateway:
    def __init__(
        self,
        providers: Sequence[ChatProvider],
        tracker: UsageTracker,
        *,
        policy: RetryPolicy | None = None,
        execution_id: UUID | None = None,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        if not providers:
            raise ValueError("at least one provider is required")
        self._providers = tuple(providers)
        self._tracker = tracker
        self._policy = policy or RetryPolicy()
        self._execution_id = execution_id
        self._sleep = sleep
        self._jitter = jitter
        self._rate_limits: dict[str, RateLimitSnapshot] = {}

    # ------------------------------------------------------------------ public API
    def generate_text(
        self,
        *,
        task_name: str,
        messages: Sequence[ChatMessage],
        max_output_tokens: int,
        temperature: float = 0.4,
        essential: bool = True,
    ) -> str:
        request = CompletionRequest(
            task_name=task_name,
            messages=tuple(messages),
            max_output_tokens=max_output_tokens,
            temperature=temperature,
        )
        return self._run(request, essential=essential, validate=_require_text)

    def generate_structured[T: BaseModel](
        self,
        *,
        task_name: str,
        messages: Sequence[ChatMessage],
        schema: type[T],
        max_output_tokens: int,
        temperature: float = 0.2,
        essential: bool = True,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> T:
        request = CompletionRequest(
            task_name=task_name,
            messages=tuple(messages),
            max_output_tokens=max_output_tokens,
            temperature=temperature,
            json_schema=strict_json_schema(schema),
            schema_name=schema.__name__,
            reasoning_effort=reasoning_effort,
        )
        return self._run(
            request, essential=essential, validate=lambda content: parse_structured(content, schema)
        )

    # ------------------------------------------------------------------ orchestration
    def _run[T](
        self, request: CompletionRequest, *, essential: bool, validate: Callable[[str], T]
    ) -> T:
        failures: list[str] = []
        skip_kinds: set[str] = set()
        for provider in self._providers:
            try:
                self._check_eligible(provider, request, essential=essential)
                return self._call_with_retries(provider, request, validate)
            except _SkipProvider as skip:
                failures.append(f"{provider.name}: {skip}")
                skip_kinds.add(skip.kind)
            except (ProviderError, InvalidOutputError) as exc:
                failures.append(f"{provider.name}: {exc}")
                skip_kinds.add("failed")
            log.warning(
                "LLM provider unavailable for request; trying next",
                extra={"provider": provider.name.value, "task_name": request.task_name},
            )
        summary = "; ".join(failures)
        if skip_kinds == {"budget"}:
            raise BudgetExhaustedError(f"Daily LLM budget exhausted: {summary}")
        if skip_kinds == {"too_large"}:
            raise RequestTooLargeError(f"Request exceeds every provider ceiling: {summary}")
        raise LLMUnavailableError(f"All LLM providers failed for {request.task_name}: {summary}")

    def _check_eligible(
        self, provider: ChatProvider, request: CompletionRequest, *, essential: bool
    ) -> None:
        if not self._tracker.allows(provider.name, essential=essential):
            raise _SkipProvider("daily request budget exhausted", "budget")
        needed = self._request_tokens(provider, request)
        if needed > provider.max_request_tokens:
            raise _SkipProvider(
                f"needs ~{needed} tokens, ceiling is {provider.max_request_tokens}", "too_large"
            )

    @staticmethod
    def _request_tokens(provider: ChatProvider, request: CompletionRequest) -> int:
        return (
            estimate_tokens(request.messages)
            + request.max_output_tokens
            + provider.reasoning_allowance_tokens
        )

    def _call_with_retries[T](
        self, provider: ChatProvider, request: CompletionRequest, validate: Callable[[str], T]
    ) -> T:
        policy = self._policy
        current = request
        repairs = 0
        for attempt in range(1, policy.max_attempts_per_provider + 1):
            last_attempt = attempt == policy.max_attempts_per_provider
            self._pace(provider, current)
            started = time.monotonic()
            try:
                result = provider.complete(current)
            except RateLimitedError as exc:
                self._record(provider, current, started, RequestStatus.RATE_LIMITED, error="429")
                wait = exc.retry_after if exc.retry_after is not None else self._backoff(attempt)
                if last_attempt or wait > policy.max_rate_limit_wait_seconds:
                    raise
                self._sleep(wait)
                continue
            except ProviderError as exc:
                status = RequestStatus.TIMEOUT if "timed out" in str(exc) else RequestStatus.ERROR
                self._record(provider, current, started, status, error=str(exc.status_code))
                if not exc.retryable or last_attempt:
                    raise
                self._sleep(self._backoff(attempt))
                continue

            self._rate_limits[provider.name.value] = result.rate_limit
            try:
                if result.finish_reason == "length":
                    raise InvalidOutputError("output was truncated at the token limit")
                value = validate(result.content)
            except InvalidOutputError as exc:
                self._record(provider, current, started, RequestStatus.INVALID_OUTPUT, result)
                if repairs >= policy.max_repairs or last_attempt:
                    raise
                repairs += 1
                current = replace(
                    request,
                    messages=(
                        *request.messages,
                        ChatMessage("assistant", result.content),
                        ChatMessage("user", REPAIR_INSTRUCTION.format(error=exc)),
                    ),
                )
                continue
            self._record(provider, current, started, RequestStatus.SUCCESS, result)
            return value
        raise AssertionError("unreachable: the loop always returns or raises")  # pragma: no cover

    def _pace(self, provider: ChatProvider, request: CompletionRequest) -> None:
        """Wait for the token window to reset if the last call left too little headroom."""
        snapshot = self._rate_limits.pop(provider.name.value, None)
        if snapshot is None or snapshot.remaining_tokens is None:
            return
        needed = self._request_tokens(provider, request)
        reset = snapshot.reset_tokens_seconds
        if snapshot.remaining_tokens < needed and reset is not None:
            self._sleep(min(reset, self._policy.max_rate_limit_wait_seconds))

    def _backoff(self, attempt: int) -> float:
        """Exponential backoff with full jitter, capped."""
        ceiling = min(
            self._policy.base_delay_seconds * 2.0 ** (attempt - 1), self._policy.max_delay_seconds
        )
        return ceiling * self._jitter()

    def _record(
        self,
        provider: ChatProvider,
        request: CompletionRequest,
        started: float,
        status: RequestStatus,
        result: CompletionResult | None = None,
        *,
        error: str | None = None,
    ) -> None:
        self._tracker.record(
            LLMUsageRecord(
                provider=provider.name,
                model=result.model if result else provider.model,
                task_name=request.task_name,
                request_status=status,
                duration_ms=int((time.monotonic() - started) * 1000),
                input_tokens=result.input_tokens if result else 0,
                output_tokens=result.output_tokens if result else 0,
                estimated_cost_usd=result.cost_usd if result else 0.0,
                execution_id=self._execution_id,
                error_code=error,
            )
        )


def _require_text(content: str) -> str:
    text = content.strip()
    if not text:
        raise InvalidOutputError("empty response")
    return text


def build_gateway(
    settings: Settings, http: httpx.Client, ledger: UsageLedger, *, execution_id: UUID | None = None
) -> LLMGateway | None:
    """Assemble the gateway from settings, or return None if no provider is configured."""
    providers = build_providers(settings, http)
    if not providers:
        return None
    tracker = UsageTracker(
        ledger,
        {
            LLMProvider.GROQ: settings.groq_daily_request_limit,
            LLMProvider.OPENROUTER: settings.openrouter_daily_request_limit,
        },
    )
    return LLMGateway(providers, tracker, execution_id=execution_id)
