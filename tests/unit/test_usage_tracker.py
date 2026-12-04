import logging
from datetime import UTC, datetime, timedelta

import pytest

from app.core.exceptions import DatabaseUnavailableError, RepositoryError
from app.llm.usage_tracker import UsageTracker
from app.schemas.llm import LLMProvider, LLMUsageRecord, RequestStatus, UsageTotals

pytestmark = pytest.mark.unit

G, OR = LLMProvider.GROQ, LLMProvider.OPENROUTER


class FakeLedger:
    def __init__(self, used_today: dict[LLMProvider, int] | None = None) -> None:
        self.used_today = used_today or {}
        self.records: list[LLMUsageRecord] = []
        self.loads: list[datetime] = []
        self.fail_record = False
        self.fail_totals = False

    def record(self, usage: LLMUsageRecord) -> None:
        if self.fail_record:
            raise RepositoryError("insert failed")
        self.records.append(usage)

    def totals_since(self, since: datetime) -> list[UsageTotals]:
        if self.fail_totals:
            raise DatabaseUnavailableError("down")
        self.loads.append(since)
        return [
            UsageTotals(provider=p, requests=n, input_tokens=0, output_tokens=0)
            for p, n in self.used_today.items()
        ]


def usage(provider: LLMProvider = G) -> LLMUsageRecord:
    return LLMUsageRecord(
        provider=provider,
        model="m",
        task_name="t",
        request_status=RequestStatus.SUCCESS,
        duration_ms=1,
    )


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 4, 10, 30, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def tracker(ledger: FakeLedger, clock: Clock | None = None) -> UsageTracker:
    return UsageTracker(
        ledger, {G: 10, OR: 5}, optional_reserve_fraction=0.2, clock=clock or Clock()
    )


def test_remaining_uses_todays_ledger_totals_from_utc_midnight() -> None:
    ledger = FakeLedger({G: 4})
    t = tracker(ledger)
    assert t.remaining(G) == 6
    assert t.remaining(OR) == 5
    assert ledger.loads == [datetime(2026, 12, 4, tzinfo=UTC)]


def test_unknown_provider_has_no_budget() -> None:
    t = UsageTracker(FakeLedger(), {G: 10}, clock=Clock())
    assert t.remaining(OR) == 0


def test_record_counts_locally_and_persists() -> None:
    ledger = FakeLedger({G: 9})
    t = tracker(ledger)
    t.record(usage(G))
    assert t.remaining(G) == 0
    assert len(ledger.records) == 1
    assert len(ledger.loads) == 1  # totals loaded once per day, not per call


def test_essential_tasks_may_use_the_reserve_optional_ones_may_not() -> None:
    t = tracker(FakeLedger({G: 8}))  # 2 left of 10; reserve = 2
    assert t.allows(G, essential=True)
    assert not t.allows(G, essential=False)
    t2 = tracker(FakeLedger({G: 10}))
    assert not t2.allows(G, essential=True)


def test_new_utc_day_reloads_totals() -> None:
    ledger = FakeLedger({G: 10})
    clock = Clock()
    t = tracker(ledger, clock)
    assert t.remaining(G) == 0
    ledger.used_today = {}
    clock.now += timedelta(days=1)
    assert t.remaining(G) == 10
    assert len(ledger.loads) == 2


def test_ledger_write_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    ledger = FakeLedger()
    ledger.fail_record = True
    t = tracker(ledger)
    with caplog.at_level(logging.ERROR):
        t.record(usage(G))
    assert t.remaining(G) == 9  # still counted locally
    assert "Failed to persist LLM usage record" in caplog.text


def test_unknown_budget_fails_safe() -> None:
    ledger = FakeLedger()
    ledger.fail_totals = True
    with pytest.raises(DatabaseUnavailableError):
        tracker(ledger).allows(G, essential=True)


def test_default_clock_is_utc_today() -> None:
    ledger = FakeLedger()
    UsageTracker(ledger, {G: 1}).remaining(G)
    (since,) = ledger.loads
    assert since.tzinfo is UTC
    assert since.hour == since.minute == 0
