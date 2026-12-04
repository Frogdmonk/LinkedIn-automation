"""Usage ledger and daily request budgets (plan.md §6, §15).

Budgets reset at 00:00 UTC. Today's totals are loaded from the ledger once per UTC day and
then counted locally. Optional tasks stop while a reserve remains for essential ones.
"""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Protocol

from app.core.exceptions import AppError
from app.schemas.llm import LLMProvider, LLMUsageRecord, UsageTotals

log = logging.getLogger(__name__)

DEFAULT_OPTIONAL_RESERVE_FRACTION = 0.2


class UsageLedger(Protocol):
    def record(self, usage: LLMUsageRecord) -> None: ...

    def totals_since(self, since: datetime) -> list[UsageTotals]: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


class UsageTracker:
    def __init__(
        self,
        ledger: UsageLedger,
        daily_request_limits: Mapping[LLMProvider, int],
        *,
        optional_reserve_fraction: float = DEFAULT_OPTIONAL_RESERVE_FRACTION,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._ledger = ledger
        self._limits = dict(daily_request_limits)
        self._reserve = optional_reserve_fraction
        self._clock = clock
        self._day: datetime | None = None
        self._used: dict[LLMProvider, int] = {}

    def _refresh_if_new_day(self) -> None:
        day_start = self._clock().replace(hour=0, minute=0, second=0, microsecond=0)
        if self._day != day_start:
            # Propagates DatabaseUnavailableError: with an unknown budget we fail safe
            # rather than risk exceeding provider quotas (plan.md §19).
            totals = self._ledger.totals_since(day_start)
            self._used = {t.provider: t.requests for t in totals}
            self._day = day_start

    def remaining(self, provider: LLMProvider) -> int:
        self._refresh_if_new_day()
        return max(self._limits.get(provider, 0) - self._used.get(provider, 0), 0)

    def allows(self, provider: LLMProvider, *, essential: bool) -> bool:
        remaining = self.remaining(provider)
        if essential:
            return remaining > 0
        return remaining > self._limits.get(provider, 0) * self._reserve

    def record(self, usage: LLMUsageRecord) -> None:
        """Count the call locally and persist it.

        A ledger write failure is logged, not raised. The model output it describes must not
        be lost, and the local count still enforces the budget for this process.
        """
        self._refresh_if_new_day()
        self._used[usage.provider] = self._used.get(usage.provider, 0) + 1
        try:
            self._ledger.record(usage)
        except AppError:
            log.exception(
                "Failed to persist LLM usage record",
                extra={"provider": usage.provider.value, "task_name": usage.task_name},
            )
