from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel

from app.core.exceptions import (
    BudgetExhaustedError,
    LLMUnavailableError,
    ProviderError,
    RateLimitedError,
    RequestTooLargeError,
)
from app.llm.base import ChatMessage, CompletionRequest, CompletionResult, RateLimitSnapshot
from app.llm.gateway import LLMGateway, RetryPolicy
from app.llm.usage_tracker import UsageTracker
from app.schemas.llm import LLMProvider, LLMUsageRecord, RequestStatus, UsageTotals

pytestmark = pytest.mark.unit

G, OR = LLMProvider.GROQ, LLMProvider.OPENROUTER
MESSAGES = (ChatMessage("system", "You write posts."), ChatMessage("user", "Topic: RAG evals"))


class Topic(BaseModel):
    topic: str
    hashtags: list[str]


VALID = '{"topic": "RAG evals", "hashtags": ["RAG", "AI", "Evals"]}'

type Step = str | Exception | CompletionResult


def result(
    content: str = VALID,
    *,
    finish: str = "stop",
    remaining: int | None = None,
    reset: float | None = None,
) -> CompletionResult:
    return CompletionResult(
        content=content,
        model="m",
        input_tokens=50,
        output_tokens=20,
        cost_usd=0.0,
        finish_reason=finish,
        rate_limit=RateLimitSnapshot(remaining_tokens=remaining, reset_tokens_seconds=reset),
    )


class FakeProvider:
    def __init__(self, name: LLMProvider, steps: Sequence[Step], *, max_tokens: int = 6000) -> None:
        self._name = name
        self._steps = list(steps)
        self._max = max_tokens
        self.requests: list[CompletionRequest] = []

    @property
    def name(self) -> LLMProvider:
        return self._name

    @property
    def model(self) -> str:
        return f"{self._name.value}-model"

    @property
    def max_request_tokens(self) -> int:
        return self._max

    @property
    def reasoning_allowance_tokens(self) -> int:
        return 100

    def complete(self, request: CompletionRequest) -> CompletionResult:
        self.requests.append(request)
        step = self._steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, CompletionResult) else result(step)


class MemoryLedger:
    def __init__(self, used: dict[LLMProvider, int] | None = None) -> None:
        self.used = used or {}
        self.records: list[LLMUsageRecord] = []

    def record(self, usage: LLMUsageRecord) -> None:
        self.records.append(usage)

    def totals_since(self, since: datetime) -> list[UsageTotals]:
        return [
            UsageTotals(provider=p, requests=n, input_tokens=0, output_tokens=0)
            for p, n in self.used.items()
        ]


def gateway(
    *providers: FakeProvider, used: dict[LLMProvider, int] | None = None
) -> tuple[LLMGateway, MemoryLedger, list[float]]:
    ledger = MemoryLedger(used)
    tracker = UsageTracker(ledger, {G: 10, OR: 5}, clock=lambda: datetime(2026, 12, 4, tzinfo=UTC))
    sleeps: list[float] = []
    gw = LLMGateway(
        providers, tracker, policy=RetryPolicy(), sleep=sleeps.append, jitter=lambda: 1.0
    )
    return gw, ledger, sleeps


def structured(gw: LLMGateway, *, essential: bool = True, max_output_tokens: int = 200) -> Topic:
    return gw.generate_structured(
        task_name="topic",
        messages=MESSAGES,
        schema=Topic,
        max_output_tokens=max_output_tokens,
        essential=essential,
    )


def statuses(ledger: MemoryLedger) -> list[tuple[LLMProvider, RequestStatus]]:
    return [(r.provider, r.request_status) for r in ledger.records]


def test_success_on_primary() -> None:
    primary = FakeProvider(G, [VALID])
    gw, ledger, sleeps = gateway(primary, FakeProvider(OR, []))
    assert structured(gw).topic == "RAG evals"
    assert statuses(ledger) == [(G, RequestStatus.SUCCESS)]
    assert sleeps == []
    sent = primary.requests[0]
    assert sent.schema_name == "Topic"
    assert sent.json_schema is not None
    assert sent.json_schema["additionalProperties"] is False


def test_transient_error_is_retried_with_exponential_backoff() -> None:
    flaky = ProviderError("HTTP 503", retryable=True, status_code=503)
    gw, ledger, sleeps = gateway(FakeProvider(G, [flaky, flaky, VALID]))
    structured(gw)
    assert sleeps == [1.0, 2.0]
    assert statuses(ledger) == [
        (G, RequestStatus.ERROR),
        (G, RequestStatus.ERROR),
        (G, RequestStatus.SUCCESS),
    ]


def test_non_retryable_error_falls_back_immediately() -> None:
    gw, ledger, sleeps = gateway(
        FakeProvider(G, [ProviderError("HTTP 401", retryable=False, status_code=401)]),
        FakeProvider(OR, [VALID]),
    )
    structured(gw)
    assert statuses(ledger) == [(G, RequestStatus.ERROR), (OR, RequestStatus.SUCCESS)]
    assert sleeps == []


def test_timeout_is_recorded_as_timeout() -> None:
    gw, ledger, _ = gateway(
        FakeProvider(G, [ProviderError("groq request timed out", retryable=True), VALID])
    )
    structured(gw)
    assert statuses(ledger)[0] == (G, RequestStatus.TIMEOUT)


def test_rate_limit_honours_retry_after() -> None:
    gw, ledger, sleeps = gateway(FakeProvider(G, [RateLimitedError("429", retry_after=4.0), VALID]))
    structured(gw)
    assert sleeps == [4.0]
    assert statuses(ledger)[0] == (G, RequestStatus.RATE_LIMITED)


def test_long_retry_after_switches_provider_instead_of_waiting() -> None:
    gw, ledger, sleeps = gateway(
        FakeProvider(G, [RateLimitedError("429", retry_after=3600)]), FakeProvider(OR, [VALID])
    )
    structured(gw)
    assert sleeps == []
    assert statuses(ledger)[-1] == (OR, RequestStatus.SUCCESS)


def test_invalid_output_gets_one_repair_with_feedback() -> None:
    primary = FakeProvider(G, ['{"topic": "x"}', VALID])
    gw, ledger, _ = gateway(primary)
    assert structured(gw).hashtags == ["RAG", "AI", "Evals"]
    repair = primary.requests[1].messages
    assert repair[-2] == ChatMessage("assistant", '{"topic": "x"}')
    assert repair[-1].role == "user"
    assert "hashtags" in repair[-1].content
    assert statuses(ledger) == [(G, RequestStatus.INVALID_OUTPUT), (G, RequestStatus.SUCCESS)]


def test_repairs_exhausted_falls_back() -> None:
    gw, ledger, _ = gateway(FakeProvider(G, ["nope", "still nope"]), FakeProvider(OR, [VALID]))
    structured(gw)
    assert statuses(ledger) == [
        (G, RequestStatus.INVALID_OUTPUT),
        (G, RequestStatus.INVALID_OUTPUT),
        (OR, RequestStatus.SUCCESS),
    ]


def test_truncated_output_is_treated_as_invalid() -> None:
    primary = FakeProvider(G, [result(VALID, finish="length"), VALID])
    gw, _, _ = gateway(primary)
    structured(gw)
    assert "truncated" in primary.requests[1].messages[-1].content


def test_attempts_per_provider_are_bounded() -> None:
    flaky = ProviderError("HTTP 503", retryable=True, status_code=503)
    primary = FakeProvider(G, [flaky] * 10)
    gw, _, _ = gateway(primary, FakeProvider(OR, [flaky] * 10))
    with pytest.raises(LLMUnavailableError, match="All LLM providers failed for topic"):
        structured(gw)
    assert len(primary.requests) == RetryPolicy().max_attempts_per_provider


def test_exhausted_primary_budget_uses_fallback() -> None:
    primary = FakeProvider(G, [VALID])
    gw, ledger, _ = gateway(primary, FakeProvider(OR, [VALID]), used={G: 10})
    structured(gw)
    assert primary.requests == []
    assert statuses(ledger) == [(OR, RequestStatus.SUCCESS)]


def test_all_budgets_exhausted_raises_budget_error() -> None:
    gw, _, _ = gateway(FakeProvider(G, []), FakeProvider(OR, []), used={G: 10, OR: 5})
    with pytest.raises(BudgetExhaustedError):
        structured(gw)


def test_optional_tasks_respect_the_reserve() -> None:
    gw, _, _ = gateway(FakeProvider(G, []), used={G: 9})
    with pytest.raises(BudgetExhaustedError):
        structured(gw, essential=False)


def test_oversized_request_is_rejected_before_any_call() -> None:
    small = FakeProvider(G, [], max_tokens=300)
    gw, ledger, _ = gateway(small)
    with pytest.raises(RequestTooLargeError):
        structured(gw, max_output_tokens=500)
    assert small.requests == []
    assert ledger.records == []


def test_oversized_for_primary_only_routes_to_larger_fallback() -> None:
    gw, ledger, _ = gateway(
        FakeProvider(G, [], max_tokens=300), FakeProvider(OR, [VALID], max_tokens=32000)
    )
    structured(gw, max_output_tokens=500)
    assert statuses(ledger) == [(OR, RequestStatus.SUCCESS)]


def test_low_token_headroom_waits_for_reset_before_next_call() -> None:
    primary = FakeProvider(G, [result(VALID, remaining=50, reset=2.5), VALID])
    gw, _, sleeps = gateway(primary)
    structured(gw)
    structured(gw)
    assert sleeps == [2.5]


def test_text_generation_rejects_empty_output() -> None:
    gw, ledger, _ = gateway(FakeProvider(G, ["   ", "A real answer"]))
    assert (
        gw.generate_text(task_name="t", messages=MESSAGES, max_output_tokens=50) == "A real answer"
    )
    assert statuses(ledger)[0] == (G, RequestStatus.INVALID_OUTPUT)


def test_usage_records_carry_tokens_and_execution_id() -> None:
    ledger = MemoryLedger()
    run_id = __import__("uuid").uuid4()
    tracker = UsageTracker(ledger, {G: 10}, clock=lambda: datetime(2026, 12, 4, tzinfo=UTC))
    gw = LLMGateway([FakeProvider(G, [VALID])], tracker, execution_id=run_id, sleep=lambda s: None)
    structured(gw)
    (record,) = ledger.records
    assert (record.input_tokens, record.output_tokens, record.execution_id) == (50, 20, run_id)
    assert record.task_name == "topic"


def test_requires_a_provider() -> None:
    tracker = UsageTracker(MemoryLedger(), {})
    with pytest.raises(ValueError, match="at least one provider"):
        LLMGateway([], tracker)


def test_sufficient_headroom_does_not_wait() -> None:
    primary = FakeProvider(G, [result(VALID, remaining=5000, reset=2.5), VALID])
    gw, _, sleeps = gateway(primary)
    structured(gw)
    structured(gw)
    assert sleeps == []
