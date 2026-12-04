"""The two generation services that need no new capabilities: research context and
pattern selection (contracts in `app/graph/services.py`)."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from app.schemas.content import ContentPattern
from app.schemas.generation import (
    ContextSource,
    PatternHint,
    ResearchBrief,
    ResearchContext,
    RunInfo,
    ScheduledSlot,
)

DEFAULT_MAX_SOURCES = 12  # bounded context (D-014: ~6K tokens per Groq request)
DEFAULT_LOOKBACK_DAYS = 7
DEFAULT_AVOID_TOPICS_DAYS = 14
DEFAULT_MAX_PATTERNS = 6
NEVER_SUGGEST = ("device:personal_experience",)
FACTUAL_PATTERNS = ("device:numbers_benchmarks", "hook:statistic")


class SourceReader(Protocol):
    def top_sources(self, since: datetime, *, limit: int = ...) -> list[ContextSource]: ...


class TopicHistory(Protocol):
    def recent_topics(self, since: date) -> list[str]: ...

    def slot_topic(self, generation_date: date, slot: ScheduledSlot) -> str | None: ...


class PatternReader(Protocol):
    def list_patterns(
        self, *, topic: str | None = ..., offset: int = ..., limit: int = ...
    ) -> list[ContentPattern]: ...


class RepositoryContextLoader:
    """Top recent sources plus topic history: never the whole corpus (plan.md §8)."""

    def __init__(
        self,
        sources: SourceReader,
        history: TopicHistory,
        *,
        max_sources: int = DEFAULT_MAX_SOURCES,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        avoid_days: int = DEFAULT_AVOID_TOPICS_DAYS,
    ) -> None:
        self._sources = sources
        self._history = history
        self._max_sources = max_sources
        self._lookback = timedelta(days=lookback_days)
        self._avoid = timedelta(days=avoid_days)

    def load(self, run: RunInfo) -> ResearchContext:
        day_start = datetime.combine(run.generation_date, time.min, tzinfo=UTC)
        other = (
            ScheduledSlot.EVENING if run.slot is ScheduledSlot.MORNING else ScheduledSlot.MORNING
        )
        return ResearchContext(
            sources=self._sources.top_sources(day_start - self._lookback, limit=self._max_sources),
            recent_topics=self._history.recent_topics(run.generation_date - self._avoid),
            other_slot_topic=self._history.slot_topic(run.generation_date, other),
        )


class RepositoryPatternSelector:
    """The strongest evidence-backed writing patterns (T4.10) as hints for the writer."""

    def __init__(self, patterns: PatternReader, *, limit: int = DEFAULT_MAX_PATTERNS) -> None:
        self._patterns = patterns
        self._limit = limit

    def select(self, brief: ResearchBrief) -> list[PatternHint]:
        """Never suggest personal experience (it would be fabricated, plan.md §10), and no
        statistics-based patterns for opinion-only briefs, which may not state facts."""
        excluded = set(NEVER_SUGGEST) | (set(FACTUAL_PATTERNS) if brief.opinion_only else set())
        candidates = self._patterns.list_patterns(limit=self._limit + len(excluded))
        return [
            PatternHint(name=p.pattern_name, description=p.description)
            for p in candidates
            if p.pattern_name not in excluded
        ][: self._limit]
