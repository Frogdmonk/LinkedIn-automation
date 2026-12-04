"""Research discovery use-case: fetch from every provider, rank, keep the best, store."""

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.core.exceptions import AppError, FetchError
from app.research.ingestion import FetchContext, ResearchProvider
from app.research.ranking import rank_source
from app.schemas.research import CollectionMethod, ResearchSourceIn

# No single provider may supply more than this share of a run's stored sources, so fresh
# preprints (high recency, long abstracts) cannot crowd out lab announcements and repos.
MAX_PROVIDER_SHARE = 0.4

log = logging.getLogger(__name__)


class SourceStore(Protocol):
    def upsert_sources(self, sources: Sequence[ResearchSourceIn]) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class ProviderOutcome:
    provider: str
    fetched: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class DiscoveryReport:
    outcomes: tuple[ProviderOutcome, ...]
    relevant: int
    stored: int


def run_topic_discovery(
    providers: Sequence[ResearchProvider],
    store: SourceStore,
    context: FetchContext,
    *,
    max_sources: int,
) -> DiscoveryReport:
    """Collect from each provider in isolation. A failing provider is reported, not fatal,
    unless every provider fails. Off-topic items are dropped, and the top `max_sources` by
    research score are stored."""
    collected: list[ResearchSourceIn] = []
    outcomes: list[ProviderOutcome] = []
    for provider in providers:
        try:
            items = provider.fetch(context)
        except AppError as exc:
            log.warning(
                "Research provider failed", extra={"provider": provider.name, "reason": str(exc)}
            )
            outcomes.append(ProviderOutcome(provider.name, 0, str(exc)))
            continue
        outcomes.append(ProviderOutcome(provider.name, len(items)))
        collected.extend(items)

    if providers and all(o.error is not None for o in outcomes):
        raise FetchError(
            "Every research provider failed: " + "; ".join(str(o.error) for o in outcomes)
        )

    ranked = [rank_source(source, context.now) for source in collected]
    relevant = [source for source in ranked if source.topic is not None]
    best = select_diverse(relevant, max_sources)
    stored = store.upsert_sources(best)
    return DiscoveryReport(outcomes=tuple(outcomes), relevant=len(relevant), stored=len(stored))


def select_diverse(sources: Sequence[ResearchSourceIn], limit: int) -> list[ResearchSourceIn]:
    """Highest research score first, with at most MAX_PROVIDER_SHARE of `limit` per
    collection method."""
    cap = max(1, math.ceil(limit * MAX_PROVIDER_SHARE))
    taken: dict[CollectionMethod, int] = {}
    selected: list[ResearchSourceIn] = []
    for source in sorted(sources, key=lambda s: s.research_score or 0.0, reverse=True):
        if len(selected) == limit:
            break
        if taken.get(source.collection_method, 0) < cap:
            taken[source.collection_method] = taken.get(source.collection_method, 0) + 1
            selected.append(source)
    return selected
