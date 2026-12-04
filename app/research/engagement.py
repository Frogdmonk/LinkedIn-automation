"""Engagement scoring (plan.md §5 Agent 3). Pure, deterministic functions.

Method `engagement-v1`:
1. **Creator lift.** For each metric, `log1p(value) - log1p(creator_median)`, where the
   median comes from the creator's own posts *before* the scoring window (at least
   `MIN_BASELINE_POSTS` of them). This normalises away audience size, so a small creator's
   breakout post can outrank a large creator's average one. A creator without enough
   history is measured against the window's median for that metric instead, so every
   post in a window is ranked on the same kind of quantity (lift). Mixing raw counts
   with lifts would favour creators with no history. The method string records which
   baseline was used.
2. **Comparable window.** Lifts are converted to percentile ranks among the candidate posts
   from the same observation window (ties get averaged ranks), giving values in [0, 1].
3. **Weighting.** `E = 0.40·R + 0.30·C + 0.30·S`. A missing metric is dropped and the
   remaining weights are renormalised; nothing is ever estimated. A post with no metrics
   gets no score and is not ranked.

Velocity (interactions per hour since posting) is reported separately and used only as
a tie-breaker.
"""

import heapq
import math
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

METHOD_VERSION = "engagement-v1"
METRIC_WEIGHTS: Mapping[str, float] = {"reactions": 0.40, "comments": 0.30, "reposts": 0.30}
MIN_BASELINE_POSTS = 3
_MIN_AGE_HOURS = 1.0  # avoids exploding velocity for posts minutes old


@dataclass(frozen=True, slots=True)
class EngagementInput:
    post_key: str
    creator_key: str
    posted_at: datetime
    observed_at: datetime
    reactions: int | None
    comments: int | None
    reposts: int | None

    def metric(self, name: str) -> int | None:
        value: int | None = getattr(self, name)
        return value


@dataclass(frozen=True, slots=True)
class EngagementScore:
    post_key: str
    score: float | None
    velocity: float | None
    method: str


def creator_baselines(history: Iterable[EngagementInput]) -> dict[str, dict[str, float]]:
    """Median of each metric per creator, from posts outside the scoring window."""
    values: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for post in history:
        for name in METRIC_WEIGHTS:
            value = post.metric(name)
            if value is not None:
                values[post.creator_key][name].append(value)
    return {
        creator: {
            name: float(statistics.median(samples))
            for name, samples in metrics.items()
            if len(samples) >= MIN_BASELINE_POSTS
        }
        for creator, metrics in values.items()
    }


def percentile_ranks(values: Mapping[str, float]) -> dict[str, float]:
    """Map key → percentile in [0, 1]; ties share their average rank."""
    if len(values) == 1:
        return dict.fromkeys(values, 1.0)
    ordered = sorted(values.items(), key=lambda item: item[1])
    ranks: dict[str, float] = {}
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        average_rank = (i + j) / 2 / (len(ordered) - 1)
        for k in range(i, j + 1):
            ranks[ordered[k][0]] = average_rank
        i = j + 1
    return ranks


def _velocity(post: EngagementInput) -> float | None:
    present = [v for name in METRIC_WEIGHTS if (v := post.metric(name)) is not None]
    if not present:
        return None
    hours = max((post.observed_at - post.posted_at).total_seconds() / 3600, _MIN_AGE_HOURS)
    return sum(present) / hours


def score_posts(
    candidates: Sequence[EngagementInput], baselines: Mapping[str, Mapping[str, float]]
) -> list[EngagementScore]:
    """Score posts from one observation window. Output order matches input order."""
    window_median = {
        name: float(statistics.median(values))
        for name in METRIC_WEIGHTS
        if (values := [v for p in candidates if (v := p.metric(name)) is not None])
    }
    lifts: dict[str, dict[str, float]] = defaultdict(dict)  # metric → post → lift
    for post in candidates:
        baseline = baselines.get(post.creator_key, {})
        for name in METRIC_WEIGHTS:
            value = post.metric(name)
            if value is None:
                continue
            reference = baseline.get(name, window_median[name])
            lifts[name][post.post_key] = math.log1p(value) - math.log1p(reference)
    percentiles = {name: percentile_ranks(per_post) for name, per_post in lifts.items()}

    scores: list[EngagementScore] = []
    for post in candidates:
        available = [name for name in METRIC_WEIGHTS if post.post_key in percentiles.get(name, {})]
        baseline = baselines.get(post.creator_key, {})
        normalisation = (
            "creator-lift"
            if available and all(n in baseline for n in available)
            else "window-median"
        )
        if available:
            total_weight = sum(METRIC_WEIGHTS[name] for name in available)
            score: float | None = (
                sum(METRIC_WEIGHTS[name] * percentiles[name][post.post_key] for name in available)
                / total_weight
            )
        else:
            score = None
        method = (
            f"{METHOD_VERSION}; metrics={','.join(available) or 'none'}; "
            f"normalisation={normalisation}; window_size={len(candidates)}"
        )
        scores.append(EngagementScore(post.post_key, score, _velocity(post), method))
    return scores


def top_posts(scores: Iterable[EngagementScore], k: int) -> list[EngagementScore]:
    """The k best-scoring posts, using a heap (O(n log k)). Ties are broken by velocity,
    then by post key so the result is deterministic. Unscored posts are excluded."""
    ranked = (s for s in scores if s.score is not None)
    return heapq.nlargest(k, ranked, key=lambda s: (s.score, s.velocity or 0.0, s.post_key))
