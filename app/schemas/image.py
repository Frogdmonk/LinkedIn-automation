"""Image models (plan.md §9, D-011, D-015)."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.generation import ImageChoice

MAX_ITEMS = 6
MIN_PHRASES, MAX_PHRASES = 3, 5
GENERATED_WIDTH, GENERATED_HEIGHT = 1200, 627  # LinkedIn landscape (plan.md §9)
# A diagram is built from the post itself, so its relevance is high by construction.
GENERATED_RELEVANCE = 90.0


class DiagramTemplate(StrEnum):
    TAKEAWAY_CARD = "takeaway_card"  # title plus key points
    PIPELINE = "pipeline"  # ordered stages left to right
    COMPARISON = "comparison"  # two columns; items are "left | right"


class DiagramSpec(BaseModel):
    """Everything the deterministic SVG renderer needs. No LLM involvement."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    template: DiagramTemplate
    title: str = Field(min_length=1)
    items: list[str] = Field(min_length=1, max_length=MAX_ITEMS)
    left_label: str | None = None
    right_label: str | None = None
    footer: str | None = None


class VisualPlan(BaseModel):
    """LLM output (T6.4): a diagram spec plus photo-search phrases.

    Strings carry no length constraints in the schema, because provider strict modes
    differ on `maxLength`. The renderer fits any length without clipping instead.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    template: DiagramTemplate
    title: str
    items: list[str] = Field(min_length=2, max_length=MAX_ITEMS)
    left_label: str | None
    right_label: str | None
    prefer_photo: bool
    search_phrases: list[str] = Field(min_length=MIN_PHRASES, max_length=MAX_PHRASES)

    def to_spec(self, footer: str | None) -> DiagramSpec:
        return DiagramSpec(
            template=self.template,
            title=self.title,
            items=self.items,
            left_label=self.left_label,
            right_label=self.right_label,
            footer=footer,
        )


class PhotoCandidate(BaseModel):
    """An Openverse result that passed licence and content filters (D-015)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    asset_id: str
    image_url: str
    landing_url: str
    license_code: Literal["cc0", "pdm"]
    title: str | None
    creator_name: str | None
    attribution_text: str | None
    width: int | None
    height: int | None
    relevance_score: float = Field(ge=0, le=100)

    def to_choice(self) -> ImageChoice:
        return ImageChoice(
            provider="openverse",
            license_code=self.license_code,
            asset_id=self.asset_id,
            image_url=self.image_url,
            landing_url=self.landing_url,
            creator_name=self.creator_name,
            attribution_text=self.attribution_text,
            width=self.width,
            height=self.height,
            relevance_score=self.relevance_score,
        )
