"""Image models (plan.md §9, D-011, D-015, D-020).

`VisualDesign` is the structured JSON design specification between the LLM (content
interpretation and visual planning) and the deterministic renderer. The LLM never writes
SVG: it picks a format, canvas, theme and icons from closed sets and supplies short text.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.generation import ImageChoice

MAX_NODES = 9
MAX_EDGES = 12
MIN_PHRASES, MAX_PHRASES = 3, 5
# A diagram is built from the post itself, so its relevance is high by construction.
GENERATED_RELEVANCE = 90.0


class VisualFormat(StrEnum):
    """How each format reads `nodes` (and `edges`):
    - architecture: boxes grouped into layers by `group`; `edges` connect node indices.
    - before_after: nodes with group "before" / "after".
    - three_step: the first three nodes, numbered.
    - process_flow: 3-6 ordered stages.
    - timeline: ordered events; `group` holds the date or phase.
    - concept: node 0 is the central idea, the rest surround it.
    - statistics: 1-4 nodes whose `value` is a number quoted in the post.
    - myth_vs_fact: nodes with group "myth" / "fact", paired in order.
    - technical_breakdown: 3-6 components with icon and detail.
    - editorial: typography-led; at most one node, used as a pull quote.
    """

    ARCHITECTURE = "architecture"
    BEFORE_AFTER = "before_after"
    THREE_STEP = "three_step"
    PROCESS_FLOW = "process_flow"
    TIMELINE = "timeline"
    CONCEPT = "concept"
    STATISTICS = "statistics"
    MYTH_VS_FACT = "myth_vs_fact"
    TECHNICAL_BREAKDOWN = "technical_breakdown"
    EDITORIAL = "editorial"


class CanvasFormat(StrEnum):
    PORTRAIT = "portrait"  # 1080x1350, the default: most feed space
    SQUARE = "square"  # 1080x1080
    LANDSCAPE = "landscape"  # 1200x627


class DesignTheme(StrEnum):
    EDITORIAL = "editorial"  # warm paper, ink, burnt-orange accent
    TECHNICAL = "technical"  # dark navy, blue accent
    CREATIVE = "creative"  # light lavender-grey, violet accent


class IconName(StrEnum):
    DATABASE = "database"
    SERVER = "server"
    AGENT = "agent"
    DOCUMENT = "document"
    SEARCH = "search"
    GEAR = "gear"
    CODE = "code"
    CLOUD = "cloud"
    LOCK = "lock"
    CHART = "chart"
    LIGHTNING = "lightning"
    CHECK = "check"
    CROSS = "cross"
    LAYERS = "layers"
    LINK = "link"
    MESSAGE = "message"
    TARGET = "target"
    CLOCK = "clock"
    NETWORK = "network"
    WARNING = "warning"
    CHIP = "chip"


class VisualNode(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str
    detail: str | None
    icon: IconName | None
    group: str | None
    value: str | None


class VisualEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source: int = Field(ge=0)
    target: int = Field(ge=0)


class VisualDesign(BaseModel):
    """The renderer's complete input. Strings carry no length limits in the schema
    (providers' strict modes differ on `maxLength`); the renderer fits any length."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    central_message: str  # one sentence: what the reader should take away
    audience: str  # who the graphic speaks to; drives tone and depth
    format: VisualFormat
    canvas: CanvasFormat
    theme: DesignTheme
    eyebrow: str | None
    headline: str
    subheadline: str | None
    nodes: list[VisualNode] = Field(max_length=MAX_NODES)
    edges: list[VisualEdge] = Field(max_length=MAX_EDGES)


class VisualPlan(BaseModel):
    """LLM output (T6.4): a design spec plus photo-search intent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    design: VisualDesign
    prefer_photo: bool
    search_phrases: list[str] = Field(min_length=MIN_PHRASES, max_length=MAX_PHRASES)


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
