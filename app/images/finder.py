"""Image selection for a draft (D-015): implements the workflow's ImageFinder and
FallbackImageMaker contracts.

- `VisualImageFinder`: the LLM plans a visual. If it prefers a photo, Openverse is searched
  and the first relevant, valid candidate is used. Otherwise, or if no photo qualifies, the
  planned diagram is rendered. If planning fails, it returns None and the workflow uses the
  fallback.
- `TakeawayCardFallback`: a deterministic card built from the draft alone (no LLM, no
  network), so every draft always has a valid image (plan.md §7, §19).
"""

import logging
import re
from collections.abc import Sequence
from typing import Protocol

from app.core.exceptions import AppError
from app.images.svg_generator import render_svg
from app.schemas.generation import ImageChoice, PostDraft, ResearchBrief
from app.schemas.image import (
    GENERATED_HEIGHT,
    GENERATED_RELEVANCE,
    GENERATED_WIDTH,
    DiagramSpec,
    DiagramTemplate,
    PhotoCandidate,
    VisualPlan,
)

log = logging.getLogger(__name__)

MIN_PHOTO_RELEVANCE = 50.0
MAX_PHOTOS_TRIED = 3
MAX_FOOTER_TAGS = 3
MAX_CARD_POINTS = 3
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_MIN_POINT_CHARS, _MAX_POINT_CHARS = 20, 140


class Planner(Protocol):
    def plan(self, draft: PostDraft, brief: ResearchBrief) -> VisualPlan: ...


class PhotoSearch(Protocol):
    def search(self, phrases: Sequence[str]) -> list[PhotoCandidate]: ...


class Validator(Protocol):
    def is_valid(self, image: ImageChoice) -> bool: ...


def footer_for(draft: PostDraft) -> str:
    return " ".join(f"#{tag.lstrip('#')}" for tag in draft.hashtags[:MAX_FOOTER_TAGS])


def generated_choice(spec: DiagramSpec) -> ImageChoice:
    return ImageChoice(
        provider="generated",
        license_code="original",
        svg_markup=render_svg(spec),
        width=GENERATED_WIDTH,
        height=GENERATED_HEIGHT,
        relevance_score=GENERATED_RELEVANCE,
    )


class VisualImageFinder:
    def __init__(
        self,
        planner: Planner,
        validator: Validator,
        photos: PhotoSearch | None = None,
        *,
        min_photo_relevance: float = MIN_PHOTO_RELEVANCE,
    ) -> None:
        self._planner = planner
        self._validator = validator
        self._photos = photos
        self._min_relevance = min_photo_relevance

    def find(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice | None:
        try:
            plan = self._planner.plan(draft, brief)
        except AppError:
            log.warning("Visual planning unavailable; the fallback card will be used")
            return None
        if plan.prefer_photo:
            photo = self._best_photo(plan.search_phrases)
            if photo is not None:
                return photo
        return generated_choice(plan.to_spec(footer=footer_for(draft)))

    def _best_photo(self, phrases: Sequence[str]) -> ImageChoice | None:
        if self._photos is None:
            return None
        try:
            candidates = self._photos.search(phrases)
        except AppError:
            log.warning("Photo search unavailable; using the planned diagram")
            return None
        relevant = [c for c in candidates if c.relevance_score >= self._min_relevance]
        for candidate in relevant[:MAX_PHOTOS_TRIED]:
            choice = candidate.to_choice()
            if self._validator.is_valid(choice):
                return choice
        return None


def card_points(draft: PostDraft) -> list[str]:
    """The takeaway first, then up to two short, distinct sentences from the body."""
    points = [draft.takeaway]
    for sentence in _SENTENCE.split(draft.body):
        text = sentence.strip()
        if len(points) == MAX_CARD_POINTS:
            break
        if (
            _MIN_POINT_CHARS <= len(text) <= _MAX_POINT_CHARS
            and text not in points
            and text != draft.hook
        ):
            points.append(text)
    return points


class TakeawayCardFallback:
    def make(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice:
        """Deterministic; `brief` is part of the contract but the card uses the draft only."""
        del brief
        spec = DiagramSpec(
            template=DiagramTemplate.TAKEAWAY_CARD,
            title=draft.hook,
            items=card_points(draft),
            footer=footer_for(draft),
        )
        return generated_choice(spec)
