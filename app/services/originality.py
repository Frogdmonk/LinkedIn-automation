"""Originality check (T7.6, D-SIMILARITY): implements OriginalityChecker.

Deterministic copy detection, with no embeddings (D-009):
- Texts are normalised (`normalize_text`) and split into word 5-grams ("shingles").
- Similarity between the draft and another text is the overlap coefficient, |A ∩ B| /
  min(|A|, |B|). Lifting a short source summary into a long post therefore scores high,
  while restating an idea in new words shares almost no 5-grams and scores near zero.
- The draft is compared with every cited source (title + summary) and with every post from
  the last `originality_recent_days`. The highest similarity must stay below
  `originality_max_similarity` (default 0.3).

Texts with fewer than `MIN_SHINGLES` 5-grams are skipped: a few shared words in a title
are not evidence of copying.
"""

import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from app.core.hashing import normalize_text
from app.schemas.generation import OriginalityResult, PostDraft, ResearchBrief

SHINGLE_WORDS = 5
MIN_SHINGLES = 6
_WORD = re.compile(r"\w+")

type Shingles = frozenset[tuple[str, ...]]


class SourceTextReader(Protocol):
    def source_texts(self, ids: Sequence[UUID]) -> dict[UUID, str]: ...


class RecentPostReader(Protocol):
    def recent_post_texts(self, since: datetime, *, limit: int = ...) -> list[str]: ...


def shingles(text: str) -> Shingles:
    words = _WORD.findall(normalize_text(text))
    return frozenset(
        tuple(words[i : i + SHINGLE_WORDS]) for i in range(len(words) - SHINGLE_WORDS + 1)
    )


def similarity(first: Shingles, second: Shingles) -> float:
    if len(first) < MIN_SHINGLES or len(second) < MIN_SHINGLES:
        return 0.0
    return len(first & second) / min(len(first), len(second))


class ShingleOriginalityChecker:
    def __init__(
        self,
        sources: SourceTextReader,
        posts: RecentPostReader,
        *,
        max_similarity: float,
        recent_days: int,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sources = sources
        self._posts = posts
        self._max = max_similarity
        self._recent = timedelta(days=recent_days)
        self._now = now

    def check(self, draft: PostDraft, brief: ResearchBrief) -> OriginalityResult:
        mine = shingles(f"{draft.hook}\n{draft.body}\n{draft.takeaway}")
        best, best_source = 0.0, None
        for source_id, text in self._sources.source_texts(brief.source_ids).items():
            score = similarity(mine, shingles(text))
            if score > best:
                best, best_source = score, source_id
        for text in self._posts.recent_post_texts(self._now() - self._recent):
            score = similarity(mine, shingles(text))
            if score > best:
                best, best_source = score, None  # a past post, not a research source
        return OriginalityResult(
            passed=best < self._max,
            max_similarity=round(best, 4),
            most_similar_source=best_source,
        )
