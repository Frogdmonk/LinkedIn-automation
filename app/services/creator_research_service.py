"""Creator research use-case (D-017; user decision 2026-12-04: 20 creators, top 10 posts
from the last 48 hours).

1. Each platform returns its highest-engagement topical posts in the window.
2. Posts must carry a practitioner signal (`post_topic`). When an LLM classifier is
   available, a shortlist of `POOL_FACTOR` x `creator_limit` creators has its best posts
   checked for genuine practitioner relevance, and the `creator_limit` strongest authors
   among the relevant posts are selected. If the LLM is unavailable or out of budget, the
   run degrades to the deterministic filter and reports that it did.
3. Each creator's recent feed supplies more window posts plus older posts for their
   engagement baseline (creator lift).
4. Window posts with at least `MIN_TOP_INTERACTIONS` interactions are scored with
   engagement-v1 *per platform* (comparable windows), and the overall `top_k` are kept.
5. Full text is fetched for those posts only. Creators and posts are stored.

Platform failures are isolated: a failing platform or creator feed is reported and the
run continues with the rest. Only if every platform fails does the run fail.
"""

import logging
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from app.core.exceptions import AppError, FetchError
from app.core.hashing import canonicalize_url
from app.research.creators.base import CreatorPlatform, PlatformPost
from app.research.creators.bluesky import BlueskyPlatform
from app.research.creators.devto import DevToPlatform
from app.research.creators.relevance import RelevanceClassifier
from app.research.creators.selection import (
    CreatorCandidate,
    interactions,
    post_topic,
    select_creators,
)
from app.research.engagement import (
    EngagementInput,
    EngagementScore,
    creator_baselines,
    score_posts,
    top_posts,
)
from app.research.ingestion import FetchContext
from app.schemas.creator import CreatorAccessStatus, CreatorIn
from app.schemas.research import (
    Platform,
    PostAccessMethod,
    ProvenanceStatus,
    ResearchPostIn,
)

log = logging.getLogger(__name__)

POOL_FACTOR = 2  # shortlist size relative to creator_limit for the LLM relevance check
POSTS_PER_SHORTLISTED_CREATOR = 2
# A post needs this many interactions to count as "performed very well". Percentiles alone
# can make a 6-reaction post look strong on a quiet platform.
MIN_TOP_INTERACTIONS = 10


MAX_TOPIC_TAGS = 3
_TAG_WORD = re.compile(r"[a-z0-9]+")
_TAG_STOPWORDS = frozenset({"and", "for", "the", "with", "how", "why", "what", "in", "of", "to"})


def topic_tags(topic: str) -> tuple[str, ...]:
    """dev.to has no free-text search: a topic becomes up to three of its words as tags."""
    words = [w for w in _TAG_WORD.findall(topic.lower()) if len(w) >= 3 and w not in _TAG_STOPWORDS]
    return tuple(dict.fromkeys(words))[:MAX_TOPIC_TAGS]


def creator_platforms(search: str | None = None) -> list[CreatorPlatform]:
    """Bluesky and dev.to (D-017). With `search` (a reviewer's topic, D-023) both look for
    it instead of their default AI queries and tags."""
    if not search:
        return [BlueskyPlatform(), DevToPlatform()]
    tags = topic_tags(search)
    platforms: list[CreatorPlatform] = [BlueskyPlatform(queries=(search,))]
    if tags:
        platforms.append(DevToPlatform(tags=tags))
    return platforms


class CreatorStore(Protocol):
    def upsert_creators(self, creators: Sequence[CreatorIn]) -> dict[str, UUID]: ...


class PlatformPostStore(Protocol):
    def upsert_platform_posts(self, posts: Sequence[ResearchPostIn]) -> int: ...


@dataclass(frozen=True, slots=True)
class TopPost:
    platform: Platform
    author_handle: str
    url: str
    score: float
    reactions: int | None
    comments: int | None
    reposts: int | None


@dataclass(frozen=True, slots=True)
class CreatorResearchReport:
    candidates: int
    creators: int
    scored_posts: int
    stored_posts: int
    top: tuple[TopPost, ...]
    classification: str  # "llm", "disabled", or "skipped: <reason>"
    errors: dict[str, str] = field(default_factory=dict)


def _engagement_input(post: PlatformPost, context: FetchContext) -> EngagementInput:
    return EngagementInput(
        post_key=post.post_id,
        creator_key=f"{post.platform}:{post.author_handle}",
        posted_at=post.created_at,
        observed_at=context.now,
        reactions=post.reactions,
        comments=post.comments,
        reposts=post.reposts,
    )


def run_creator_research(
    platforms: Sequence[CreatorPlatform],
    creators_store: CreatorStore,
    posts_store: PlatformPostStore,
    context: FetchContext,
    *,
    creator_limit: int,
    top_k: int,
    classifier: RelevanceClassifier | None = None,
) -> CreatorResearchReport:
    errors: dict[str, str] = {}
    by_platform = {p.platform: p for p in platforms}

    candidates: list[PlatformPost] = []
    for platform in platforms:
        try:
            candidates.extend(platform.search_top_posts(context))
        except AppError as exc:
            errors[f"search:{platform.platform}"] = str(exc)
            log.warning(
                "Creator platform search failed", extra={"platform": platform.platform.value}
            )
    if platforms and len(errors) == len(platforms):
        raise FetchError("Every creator platform failed: " + "; ".join(errors.values()))

    topical = [p for p in candidates if post_topic(p) is not None]
    judge = _Judge(classifier)
    if judge.active:
        shortlist = select_creators(topical, creator_limit * POOL_FACTOR)
        sample = _best_posts_per_creator(topical, shortlist, POSTS_PER_SHORTLISTED_CREATOR)
        judged = judge.filter(sample)
        if judge.active:  # the LLM may have failed during the call
            topical = judged
    selected = select_creators(topical, creator_limit)
    window_posts, baseline_posts = _collect_creator_posts(
        selected, topical, by_platform, context, errors
    )

    relevant = judge.filter([p for p in window_posts if post_topic(p) is not None])
    eligible = [p for p in relevant if interactions(p) >= MIN_TOP_INTERACTIONS]
    scores = _score_per_platform(eligible, baseline_posts, context)
    best = top_posts(scores, top_k)
    posts_by_id = {p.post_id: p for p in eligible}
    chosen = [(posts_by_id[s.post_key], s) for s in best]

    ids = creators_store.upsert_creators([_creator_in(c) for c in selected])
    records = [_post_in(post, score, ids, by_platform, context, errors) for post, score in chosen]
    stored = posts_store.upsert_platform_posts(records)

    return CreatorResearchReport(
        candidates=len(candidates),
        creators=len(selected),
        scored_posts=sum(1 for s in scores if s.score is not None),
        stored_posts=stored,
        top=tuple(
            TopPost(
                platform=post.platform,
                author_handle=post.author_handle,
                url=post.url,
                score=round(score.score or 0.0, 4),
                reactions=post.reactions,
                comments=post.comments,
                reposts=post.reposts,
            )
            for post, score in chosen
        ),
        classification=judge.status,
        errors=errors,
    )


class _Judge:
    """Wraps the optional classifier and degrades gracefully if it fails mid-run."""

    def __init__(self, classifier: RelevanceClassifier | None) -> None:
        self._classifier = classifier
        self._verdicts: dict[str, bool] = {}
        self.status = "llm" if classifier is not None else "disabled"

    @property
    def active(self) -> bool:
        return self.status == "llm"

    def filter(self, posts: Sequence[PlatformPost]) -> list[PlatformPost]:
        if not self.active or self._classifier is None:
            return list(posts)
        unjudged = [p for p in posts if p.post_id not in self._verdicts]
        if unjudged:
            try:
                relevant = self._classifier.relevant_post_ids(unjudged)
            except AppError as exc:
                self.status = f"skipped: {exc}"
                log.warning("LLM relevance check unavailable; using deterministic filter only")
                return list(posts)
            self._verdicts.update({p.post_id: p.post_id in relevant for p in unjudged})
        return [p for p in posts if self._verdicts[p.post_id]]


def _best_posts_per_creator(
    posts: Sequence[PlatformPost], creators: Sequence[CreatorCandidate], per_creator: int
) -> list[PlatformPost]:
    wanted = {c.key for c in creators}
    grouped: dict[tuple[Platform, str], list[PlatformPost]] = defaultdict(list)
    for post in posts:
        if (post.platform, post.author_handle) in wanted:
            grouped[(post.platform, post.author_handle)].append(post)
    return [
        post
        for items in grouped.values()
        for post in sorted(items, key=interactions, reverse=True)[:per_creator]
    ]


def _collect_creator_posts(
    selected: Sequence[CreatorCandidate],
    candidates: Sequence[PlatformPost],
    by_platform: dict[Platform, CreatorPlatform],
    context: FetchContext,
    errors: dict[str, str],
) -> tuple[list[PlatformPost], list[PlatformPost]]:
    """Window posts (feed plus search hits, de-duplicated) and older baseline posts."""
    search_hits: dict[tuple[Platform, str], list[PlatformPost]] = defaultdict(list)
    for post in candidates:
        search_hits[(post.platform, post.author_handle)].append(post)

    window: dict[str, PlatformPost] = {}
    baseline: list[PlatformPost] = []
    for creator in selected:
        for post in search_hits[creator.key]:
            window[post.post_id] = post
        try:
            history = by_platform[creator.platform].recent_posts(creator.handle, context)
        except AppError as exc:
            errors[f"feed:{creator.platform}:{creator.handle}"] = str(exc)
            continue  # score from search hits alone, without a baseline
        for post in history:
            if post.created_at >= context.since:
                window[post.post_id] = post  # the feed copy is as fresh as the search copy
            else:
                baseline.append(post)
    return list(window.values()), baseline


def _score_per_platform(
    window: Sequence[PlatformPost], baseline: Sequence[PlatformPost], context: FetchContext
) -> list[EngagementScore]:
    baselines = creator_baselines(_engagement_input(p, context) for p in baseline)
    grouped: dict[Platform, list[EngagementInput]] = defaultdict(list)
    for post in window:
        grouped[post.platform].append(_engagement_input(post, context))
    return [score for inputs in grouped.values() for score in score_posts(inputs, baselines)]


def _creator_in(candidate: CreatorCandidate) -> CreatorIn:
    return CreatorIn(
        display_name=candidate.display_name,
        profile_url=candidate.profile_url,
        platform=candidate.platform,
        platform_handle=candidate.handle,
        categories=candidate.categories,
        discovery_source=candidate.discovered_via,
        relevance_score=round(candidate.score * 100, 2),
        access_status=CreatorAccessStatus.PUBLIC_API,
    )


def _post_in(
    post: PlatformPost,
    score: EngagementScore,
    creator_ids: dict[str, UUID],
    by_platform: dict[Platform, CreatorPlatform],
    context: FetchContext,
    errors: dict[str, str],
) -> ResearchPostIn:
    try:
        content = by_platform[post.platform].full_text(post, context)
    except AppError as exc:
        errors[f"text:{post.post_id}"] = str(exc)
        content = post.text
    topic = post_topic(post)
    return ResearchPostIn(
        content=content,
        access_method=PostAccessMethod.PUBLIC_API,
        provenance_status=ProvenanceStatus.PUBLIC_API,
        creator_id=creator_ids.get(canonicalize_url(post.author_url)),
        platform=post.platform,
        platform_post_id=post.post_id,
        source_url=post.url,
        post_date=post.created_at,
        metrics_observed_at=context.now,
        reactions=post.reactions,
        comments=post.comments,
        reposts=post.reposts,
        topic=topic.value if topic else None,
        engagement_score=score.score,
        engagement_method=score.method,
    )
