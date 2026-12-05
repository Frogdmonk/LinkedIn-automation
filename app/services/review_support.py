"""Read-side helpers for reviewing a post (T8.4): advisory checks on the current text and
validated replacement photos. Neither writes anything; actions go through
`ApprovalService`.
"""

from collections.abc import Sequence
from typing import Protocol

from app.core.exceptions import AppError
from app.schemas.generation import BriefFact, ImageChoice, PostDraft, ResearchBrief
from app.schemas.image import PhotoCandidate
from app.schemas.review import PostReview
from app.services.post_validation import grounding_issues, style_issues

MAX_PHOTO_OPTIONS = 6
MAX_SEARCH_PHRASES = 3


def review_checks(post: PostReview) -> list[str]:
    """The deterministic writing and grounding rules applied to the text as it stands now,
    including any human edits. Advisory: the reviewer decides (plan.md §11)."""
    summary = post.research_summary
    content_format = post.content_format
    if content_format is None:
        return []
    brief = ResearchBrief(
        topic=post.topic,
        angle=str(summary.get("angle", "")),
        content_format=content_format,
        facts=[BriefFact.model_validate(f) for f in summary.get("facts", [])],
        inferences=list(summary.get("inferences", [])),
        opinions=list(summary.get("opinions", [])),
        source_ids=[s.id for s in post.sources],
        opinion_only=bool(summary.get("opinion_only", False)),
    )
    v = post.version
    # Stored text, not model output: wrap it without re-validating, because a human edit
    # may legitimately use fewer hashtags than the generator's 3-5.
    draft = PostDraft.model_construct(
        hook=v.hook,
        body=v.body,
        takeaway=v.takeaway or "",
        cta=v.cta or "",
        hashtags=v.hashtags,
        source_ids=brief.source_ids,
        content_format=content_format,
    )
    return grounding_issues(draft, brief) + style_issues(draft)


class PhotoSearch(Protocol):
    def search(self, phrases: Sequence[str]) -> list[PhotoCandidate]: ...


class ImageChecker(Protocol):
    def problem(self, image: ImageChoice) -> str | None: ...


class PhotoFinder:
    """Openverse CC0/PDM photos for a reviewer's query, each checked by the SSRF-safe
    image validator before it is offered (D-015)."""

    def __init__(self, photos: PhotoSearch, checker: ImageChecker) -> None:
        self._photos = photos
        self._checker = checker

    def find(self, query: str) -> list[ImageChoice]:
        phrases = [p.strip() for p in query.split(",") if p.strip()][:MAX_SEARCH_PHRASES]
        if not phrases:
            return []
        try:
            candidates = self._photos.search(phrases)
        except AppError:
            return []
        valid: list[ImageChoice] = []
        for candidate in candidates:
            choice = candidate.to_choice()
            if self._checker.problem(choice) is None:
                valid.append(choice)
            if len(valid) == MAX_PHOTO_OPTIONS:
                break
        return valid
