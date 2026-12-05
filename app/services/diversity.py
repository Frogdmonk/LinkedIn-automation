"""Content diversity ledger (T7.8, plan.md §10): avoid repeating a topic, format, hook or
structure within a configurable window.

Everything here is deterministic. The ledger is a query over existing tables
(`GenerationRepository.diversity_entries`), read once per run and cached.
- Formats rotate within each slot: the slot's least recently used format comes next.
- Topics are compared by content-word overlap, so "RAG evaluation" and "Evaluating RAG
  pipelines" count as the same topic while "RAG chunking" does not.
"""

import re
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Protocol

from app.database.repositories.generation import DiversityEntry
from app.schemas.generation import ContentFormat, ScheduledSlot

# plan.md §5: the morning is educational and research-driven; the evening is opinion,
# lessons and perspective. Each slot rotates through its own five formats.
SLOT_FORMATS: dict[ScheduledSlot, tuple[ContentFormat, ...]] = {
    ScheduledSlot.MORNING: (
        ContentFormat.TECHNICAL_EXPLAINER,
        ContentFormat.RESEARCH_SUMMARY,
        ContentFormat.ARCHITECTURE_BREAKDOWN,
        ContentFormat.TECHNICAL_COMPARISON,
        ContentFormat.RELEASE_LESSONS,
    ),
    ScheduledSlot.EVENING: (
        ContentFormat.ENGINEERING_OPINION,
        ContentFormat.INDUSTRY_OBSERVATION,
        ContentFormat.IMPLEMENTATION_LESSON,
        ContentFormat.PROJECT_LESSON,
        ContentFormat.MYTH_VS_REALITY,
    ),
}
# An on-demand post can take any format: whichever was used least recently overall.
SLOT_FORMATS[ScheduledSlot.ON_DEMAND] = (
    *SLOT_FORMATS[ScheduledSlot.MORNING],
    *SLOT_FORMATS[ScheduledSlot.EVENING],
)
TOPIC_OVERLAP_LIMIT = 0.5  # Jaccard similarity of content words that makes topics "the same"
STEM_CHARS = 6
RECENT_STYLES = 4  # hook/structure combinations of the last N posts are not reused
_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "to",
        "vs",
        "what",
        "when",
        "why",
        "with",
        "without",
        "your",
        "you",
        "we",
        "our",
        "ai",
    ]
)


class DiversityReader(Protocol):
    def diversity_entries(self, since: date) -> list[DiversityEntry]: ...


def _stem(word: str) -> str:
    """Light stemming for short topic titles, with no NLP dependency: fold a plural "s",
    then truncate to `STEM_CHARS`, so "evaluating"/"evaluation" and "pipelines"/"pipeline"
    match."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word[:STEM_CHARS]


def topic_words(topic: str) -> frozenset[str]:
    return frozenset(
        _stem(w) for w in _WORD.findall(topic.lower()) if w not in _STOPWORDS and len(w) > 1
    )


def topic_overlap(a: str, b: str) -> float:
    """Jaccard similarity of the topics' content words (0 when either has none), so a
    single shared term such as "RAG" does not make two topics the same."""
    first, second = topic_words(a), topic_words(b)
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def repeated_topic(topic: str, others: Sequence[str]) -> str | None:
    """The first earlier topic this one repeats, if any."""
    return next((o for o in others if topic_overlap(topic, o) >= TOPIC_OVERLAP_LIMIT), None)


class DiversityLedger:
    def __init__(self, reader: DiversityReader, *, window_days: int) -> None:
        self._reader = reader
        self._window = timedelta(days=window_days)
        self._cache: dict[date, list[DiversityEntry]] = {}

    def entries(self, today: date) -> list[DiversityEntry]:
        """Entries in the window before and including `today`, newest first (cached)."""
        if today not in self._cache:
            self._cache[today] = self._reader.diversity_entries(today - self._window)
        return self._cache[today]

    def next_format(self, slot: ScheduledSlot, today: date) -> ContentFormat:
        """The slot's format that was used least recently (never-used formats first, in
        rotation order). Deterministic, so a resumed run picks the same format."""
        last_used: dict[ContentFormat, date] = {}
        for entry in self.entries(today):
            if entry.content_format is not None:
                last_used.setdefault(entry.content_format, entry.generation_date)
        formats = SLOT_FORMATS[slot]
        return min(formats, key=lambda f: (last_used.get(f, date.min), formats.index(f)))

    def repeated_topic(self, topic: str, others: Sequence[str]) -> str | None:
        return repeated_topic(topic, others)

    def recent_styles(self, today: date) -> list[str]:
        """ "hook + structure" of the most recent posts, which a new post must not repeat."""
        styles = [
            f"{e.hook_type} + {e.structure}"
            for e in self.entries(today)
            if e.hook_type and e.structure
        ]
        return list(dict.fromkeys(styles))[:RECENT_STYLES]
