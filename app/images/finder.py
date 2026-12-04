"""Image selection for a draft (D-015, D-020): implements the workflow's ImageFinder and
FallbackImageMaker contracts.

`VisualImageFinder`:
1. The LLM plans a design spec (format, canvas, theme, text, icons).
2. If it prefers a photo, Openverse is searched and the first relevant, valid candidate is
   used.
3. Otherwise the design is rendered and passed through the quality gate, with controlled
   correction:
   - deterministic trimming, then compacting (dropping secondary text), then reframing a
     dense square/landscape design as portrait;
   - one LLM revision given the exact problems.
   A broken visual is never returned. If nothing passes, it returns None and the workflow
   uses the fallback.

`DeterministicVisualFallback`: a three-step or editorial graphic built from the draft alone
(no LLM, no network), so every draft always has a valid image (plan.md §7, §19).
"""

import logging
import re
from collections.abc import Sequence
from typing import Protocol

from app.core.exceptions import AppError
from app.images.design import CANVASES
from app.images.quality import corrections, spec_problems, trim_design
from app.images.svg_generator import render_svg
from app.schemas.generation import ImageChoice, PostDraft, ResearchBrief
from app.schemas.image import (
    GENERATED_RELEVANCE,
    CanvasFormat,
    DesignTheme,
    PhotoCandidate,
    VisualDesign,
    VisualFormat,
    VisualNode,
    VisualPlan,
)

log = logging.getLogger(__name__)

MIN_PHOTO_RELEVANCE = 50.0
MAX_PHOTOS_TRIED = 3
MAX_REVISIONS = 1
MAX_FOOTER_TAGS = 3
MAX_CARD_POINTS = 3
FALLBACK_AUDIENCE = "AI engineers and technical leaders"
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_MIN_POINT_CHARS, _MAX_POINT_CHARS = 20, 140


class Planner(Protocol):
    def plan(self, draft: PostDraft, brief: ResearchBrief) -> VisualPlan: ...

    def revise(
        self,
        draft: PostDraft,
        brief: ResearchBrief,
        previous: VisualDesign,
        problems: Sequence[str],
    ) -> VisualPlan: ...


class PhotoSearch(Protocol):
    def search(self, phrases: Sequence[str]) -> list[PhotoCandidate]: ...


class Validator(Protocol):
    def problem(self, image: ImageChoice) -> str | None: ...


def footer_for(draft: PostDraft) -> str:
    return " ".join(f"#{tag.lstrip('#')}" for tag in draft.hashtags[:MAX_FOOTER_TAGS])


def post_text(draft: PostDraft) -> str:
    return f"{draft.hook}\n{draft.body}\n{draft.takeaway}\n{draft.cta}"


def generated_choice(design: VisualDesign, footer: str | None) -> ImageChoice:
    canvas = CANVASES[design.canvas]
    return ImageChoice(
        provider="generated",
        license_code="original",
        svg_markup=render_svg(design, footer),
        width=canvas.width,
        height=canvas.height,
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
            log.warning("Visual planning unavailable; the fallback design will be used")
            return None
        if plan.prefer_photo:
            photo = self._best_photo(plan.search_phrases)
            if photo is not None:
                return photo
        return self._checked_design(plan.design, draft, brief)

    def _checked_design(
        self, design: VisualDesign, draft: PostDraft, brief: ResearchBrief
    ) -> ImageChoice | None:
        candidate = trim_design(design)
        choice, problems = self._first_passing(candidate, draft)
        revisions = 0
        while choice is None and revisions < MAX_REVISIONS:
            revisions += 1
            try:
                candidate = trim_design(
                    self._planner.revise(draft, brief, candidate, problems).design
                )
            except AppError:
                break
            choice, problems = self._first_passing(candidate, draft)
        if choice is None:
            log.warning(
                "No visual passed the quality gate; the fallback design will be used",
                extra={"problems": problems[:3]},
            )
        return choice

    def _first_passing(
        self, design: VisualDesign, draft: PostDraft
    ) -> tuple[ImageChoice | None, list[str]]:
        """The first of the design and its deterministic corrections that passes the gate,
        or None with the problems to send to a revision."""
        problems: list[str] = []
        for attempt in corrections(design):
            problems = spec_problems(attempt, post_text(draft))
            if problems:
                break  # content problems: layout corrections cannot fix them
            choice = generated_choice(attempt, footer_for(draft))
            problem = self._validator.problem(choice)
            if problem is None:
                return choice, []
            problems = [problem]
        return None, problems

    def _best_photo(self, phrases: Sequence[str]) -> ImageChoice | None:
        if self._photos is None:
            return None
        try:
            candidates = self._photos.search(phrases)
        except AppError:
            log.warning("Photo search unavailable; using the planned design")
            return None
        relevant = [c for c in candidates if c.relevance_score >= self._min_relevance]
        for candidate in relevant[:MAX_PHOTOS_TRIED]:
            choice = candidate.to_choice()
            if self._validator.problem(choice) is None:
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


def fallback_design(draft: PostDraft) -> VisualDesign:
    """Three steps when the draft yields three points, otherwise an editorial graphic."""
    points = card_points(draft)
    three = len(points) == MAX_CARD_POINTS
    nodes = (
        [VisualNode(label=p, detail=None, icon=None, group=None, value=None) for p in points]
        if three
        else []
    )
    return VisualDesign(
        central_message=draft.takeaway,
        audience=FALLBACK_AUDIENCE,
        format=VisualFormat.THREE_STEP if three else VisualFormat.EDITORIAL,
        canvas=CanvasFormat.PORTRAIT,
        theme=DesignTheme.EDITORIAL,
        eyebrow=None,
        headline=draft.hook,
        subheadline=None if three else draft.takeaway,
        nodes=nodes,
        edges=[],
    )


class DeterministicVisualFallback:
    def make(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice:
        """Deterministic; `brief` is part of the contract but the design uses the draft only."""
        del brief
        return generated_choice(fallback_design(draft), footer_for(draft))
