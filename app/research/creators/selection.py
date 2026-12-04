"""Creator selection from candidate posts. Pure functions.

Relevance pre-filter (`post_topic`): a post qualifies only with a *practitioner* signal,
meaning at least one agentic, RAG or engineering term, or at least two general GenAI terms
plus a technical-depth term. A bare mention of "LLM" or "generative AI", typical of
cultural commentary, does not qualify. An optional LLM check refines this further
(`app/research/creators/relevance.py`).

Each creator's strength is the sum of `log1p(interactions)` over their *topical*
candidate posts, so both breadth and per-post engagement count but no single viral post
dominates. That strength becomes a percentile **within the creator's platform** before
platforms are merged, because raw counts are not comparable across platforms.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.research.creators.base import PlatformPost
from app.research.engagement import percentile_ranks
from app.research.ranking import has_depth_signal, topic_hits
from app.schemas.creator import CreatorCategory
from app.schemas.research import Platform, ResearchTopic

TOPIC_TO_CATEGORY: Mapping[ResearchTopic, CreatorCategory] = {
    ResearchTopic.AGENTIC_AI: CreatorCategory.AGENTIC_AI,
    ResearchTopic.RAG_VECTOR_DB: CreatorCategory.RAG_VECTOR_DB,
    ResearchTopic.AI_ENGINEERING: CreatorCategory.AI_ENGINEERING,
    ResearchTopic.GENERATIVE_AI: CreatorCategory.GENERATIVE_AI,
    ResearchTopic.AI_RESEARCH: CreatorCategory.AI_RESEARCH,
}


@dataclass(frozen=True, slots=True)
class CreatorCandidate:
    platform: Platform
    handle: str
    display_name: str
    profile_url: str
    score: float  # percentile within platform, 0-1
    relevant_posts: int
    discovered_via: str
    categories: frozenset[CreatorCategory]

    @property
    def key(self) -> tuple[Platform, str]:
        return (self.platform, self.handle)


_PRACTITIONER_GROUPS = (
    ResearchTopic.AGENTIC_AI,
    ResearchTopic.RAG_VECTOR_DB,
    ResearchTopic.AI_ENGINEERING,
)
_MIN_GENERAL_TERMS = 2


def post_topic(post: PlatformPost) -> ResearchTopic | None:
    """The post's topic if it carries a practitioner signal, else None."""
    hits = topic_hits(post.text)
    practitioner = any(hits[group] for group in _PRACTITIONER_GROUPS)
    general = len(hits[ResearchTopic.GENERATIVE_AI]) >= _MIN_GENERAL_TERMS and has_depth_signal(
        post.text
    )
    if not (practitioner or general):
        return None
    return max(hits, key=lambda topic: len(hits[topic]))


def interactions(post: PlatformPost) -> int:
    return sum(v for v in (post.reactions, post.comments, post.reposts) if v is not None)


def select_creators(posts: Sequence[PlatformPost], limit: int) -> list[CreatorCandidate]:
    """The `limit` strongest creators among authors of topical candidate posts."""
    groups: dict[tuple[Platform, str], list[tuple[PlatformPost, ResearchTopic]]] = defaultdict(list)
    for post in posts:
        topic = post_topic(post)
        if topic is not None:
            groups[(post.platform, post.author_handle)].append((post, topic))
    if not groups:
        return []

    strength = {
        key: sum(math.log1p(interactions(p)) for p, _ in items) for key, items in groups.items()
    }
    by_platform: dict[Platform, dict[tuple[Platform, str], float]] = defaultdict(dict)
    for key, value in strength.items():
        by_platform[key[0]][key] = value
    percentile: dict[tuple[Platform, str], float] = {}
    for per_platform in by_platform.values():
        labels = {f"{key[0]}:{key[1]}": key for key in per_platform}
        ranks = percentile_ranks({label: per_platform[key] for label, key in labels.items()})
        percentile.update({labels[label]: rank for label, rank in ranks.items()})

    candidates = []
    for key, items in groups.items():
        best_post = max(items, key=lambda item: interactions(item[0]))[0]
        candidates.append(
            CreatorCandidate(
                platform=key[0],
                handle=key[1],
                display_name=best_post.author_name,
                profile_url=best_post.author_url,
                score=percentile[key],
                relevant_posts=len(items),
                discovered_via=best_post.discovered_via,
                categories=frozenset(TOPIC_TO_CATEGORY[topic] for _, topic in items),
            )
        )
    candidates.sort(key=lambda c: (c.score, strength[c.key], c.handle), reverse=True)
    return candidates[:limit]
