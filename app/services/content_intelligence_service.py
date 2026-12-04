"""Content intelligence use-case (T4.10): classify new top posts, then rebuild patterns.

1. Load retained platform posts. Posts without cached features are classified by the LLM
   (closed taxonomy) and the validated features are cached on the row.
2. Aggregate every classified post into evidence-backed patterns (`aggregate_patterns`)
   and replace the stored pattern set.
If the LLM is unavailable or out of budget, classification is skipped and patterns are
rebuilt from the cached features alone; the report says so.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from pydantic import ValidationError

from app.core.exceptions import AppError
from app.research.patterns import AnalysedPost, aggregate_patterns
from app.schemas.content import ContentFeatures, ContentPatternIn
from app.schemas.research import AnalysisPost

log = logging.getLogger(__name__)


class AnalysisStore(Protocol):
    def posts_for_analysis(self, since: datetime) -> list[AnalysisPost]: ...

    def save_content_features(self, post_id: UUID, features: dict[str, Any]) -> None: ...


class PatternStore(Protocol):
    def replace_patterns(self, patterns: Sequence[ContentPatternIn]) -> int: ...


class FeatureExtractor(Protocol):
    def extract(self, texts: Sequence[str]) -> dict[int, ContentFeatures]: ...


@dataclass(frozen=True, slots=True)
class ContentIntelligenceReport:
    newly_classified: int
    classified_total: int
    patterns: int
    extraction: str  # "llm", "disabled", "nothing new" or "skipped: <reason>"


def _cached(post: AnalysisPost) -> ContentFeatures | None:
    if post.content_features is None:
        return None
    try:
        return ContentFeatures.model_validate(post.content_features)
    except ValidationError:  # taxonomy changed since caching: reclassify
        return None


def run_content_intelligence(
    store: AnalysisStore,
    patterns: PatternStore,
    extractor: FeatureExtractor | None,
    *,
    since: datetime,
) -> ContentIntelligenceReport:
    posts = store.posts_for_analysis(since)
    features = {post.id: f for post in posts if (f := _cached(post)) is not None}
    pending = [post for post in posts if post.id not in features]

    status = "disabled" if extractor is None else ("nothing new" if not pending else "llm")
    newly = 0
    if extractor is not None and pending:
        try:
            extracted = extractor.extract([post.content for post in pending])
        except AppError as exc:
            status = f"skipped: {exc}"
            log.warning("Content feature extraction unavailable; using cached features")
            extracted = {}
        for index, value in extracted.items():
            post = pending[index]
            store.save_content_features(post.id, value.model_dump(mode="json"))
            features[post.id] = value
            newly += 1

    analysed = [
        AnalysedPost(
            post_id=post.id,
            features=features[post.id],
            engagement_score=post.engagement_score,
            topic=post.topic,
            post_date=post.post_date,
        )
        for post in posts
        if post.id in features
    ]
    stored = patterns.replace_patterns(aggregate_patterns(analysed))
    return ContentIntelligenceReport(
        newly_classified=newly,
        classified_total=len(analysed),
        patterns=stored,
        extraction=status,
    )
