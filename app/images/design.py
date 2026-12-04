"""Design system for generated graphics (D-020): canvases, themes, type scales and an SVG
builder that every layout uses, so all formats share one visual language.

Readability: LinkedIn shows a 1080px-wide image at roughly 555px in the feed (about 0.51x)
and a 1200px landscape image at about 0.46x. At 11px displayed, the minimum source font is
22px for portrait and square and 24px for landscape. The type scales never go below it,
and the quality checker enforces it.

The builder annotates every text line with `data-box` (its container) and `data-bg` (the
colour behind it), so `quality.design_problems` can verify overflow and contrast from the
SVG alone.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

from app.images.icons import icon_markup
from app.images.text import FONT_FAMILY, FittedText, fit_text
from app.schemas.image import CanvasFormat, DesignTheme, IconName

LINE_HEIGHT = 1.22
ASCENT = 0.93  # baseline offset as a fraction of font size (IBM Plex Sans)
DESCENT = 0.27


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def inset(self, dx: float, dy: float | None = None) -> "Box":
        dy = dx if dy is None else dy
        return Box(self.x + dx, self.y + dy, self.w - 2 * dx, self.h - 2 * dy)

    def attr(self) -> str:
        return f"{self.x:.1f},{self.y:.1f},{self.w:.1f},{self.h:.1f}"


@dataclass(frozen=True, slots=True)
class TypeScale:
    headline: tuple[int, ...]
    editorial_headline: tuple[int, ...]
    subheadline: tuple[int, ...]
    label: tuple[int, ...]
    body: tuple[int, ...]
    eyebrow: int
    numeral: int
    stat: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class CanvasSpec:
    width: int
    height: int
    margin: int
    min_font: int
    max_words: int
    headline_lines: int
    types: TypeScale

    @property
    def content(self) -> Box:
        return Box(
            self.margin, self.margin, self.width - 2 * self.margin, self.height - 2 * self.margin
        )


_TALL = TypeScale(
    headline=(72, 66, 60, 54, 48, 44),
    editorial_headline=(104, 96, 88, 80, 72, 64, 56),
    subheadline=(34, 32, 30, 28, 26),
    label=(36, 34, 32, 30, 28, 26, 24),
    body=(30, 28, 26, 24, 22),
    eyebrow=24,
    numeral=96,
    stat=(150, 132, 116, 100, 88, 76, 64),
)
CANVASES: dict[CanvasFormat, CanvasSpec] = {
    CanvasFormat.PORTRAIT: CanvasSpec(1080, 1350, 84, 22, 120, 4, _TALL),
    CanvasFormat.SQUARE: CanvasSpec(1080, 1080, 76, 22, 95, 3, _TALL),
    CanvasFormat.LANDSCAPE: CanvasSpec(
        1200, 627, 56, 24, 70, 2,
        TypeScale(
            headline=(52, 48, 44, 40, 36),
            editorial_headline=(68, 62, 56, 50, 44),
            subheadline=(28, 26, 24),
            label=(30, 28, 26, 24),
            body=(26, 24),
            eyebrow=24,
            numeral=64,
            stat=(104, 92, 80, 68, 56),
        ),
    ),
}  # fmt: skip
CANVAS_BY_SIZE = {(c.width, c.height): c for c in CANVASES.values()}


@dataclass(frozen=True, slots=True)
class Theme:
    background: str
    panel: str
    ink: str
    muted: str
    accent: str
    on_accent: str
    soft: str  # tinted surface for accents
    line: str
    good: str
    good_soft: str
    bad: str
    bad_soft: str


THEMES: dict[DesignTheme, Theme] = {
    DesignTheme.EDITORIAL: Theme(
        background="#FAF8F4", panel="#FFFFFF", ink="#17191E", muted="#565D69",
        accent="#B3441A", on_accent="#FFFFFF", soft="#F5E7DD", line="#E2DCD2",
        good="#0F6B3B", good_soft="#E5F3EA", bad="#B42318", bad_soft="#FBEAE7",
    ),
    DesignTheme.TECHNICAL: Theme(
        background="#0D1424", panel="#152038", ink="#EDF2FA", muted="#A6B2C5",
        accent="#5B9BFF", on_accent="#0D1424", soft="#1C2C4F", line="#2C3C60",
        good="#43D995", good_soft="#13302A", bad="#FF8478", bad_soft="#3B1F27",
    ),
    DesignTheme.CREATIVE: Theme(
        background="#F5F3FA", panel="#FFFFFF", ink="#1D1B26", muted="#5A566E",
        accent="#6A3DD4", on_accent="#FFFFFF", soft="#ECE6FA", line="#DCD6EA",
        good="#0F6B3B", good_soft="#E5F3EA", bad="#B42318", bad_soft="#FBEAE7",
    ),
}  # fmt: skip


@dataclass(slots=True)
class SvgBuilder:
    canvas: CanvasSpec
    theme: Theme
    title: str  # accessible name (<title>): also the image's alt text
    _parts: list[str] = field(default_factory=list)

    def fit(
        self, text: str, width: float, max_lines: int, sizes: Sequence[int], *, bold: bool = False
    ) -> FittedText:
        """Fit text without ever going below the canvas's readable minimum."""
        allowed = tuple(s for s in sizes if s >= self.canvas.min_font) or (self.canvas.min_font,)
        return fit_text(text, max_width=width, max_lines=max_lines, sizes=allowed, bold=bold)

    def fit_group(
        self,
        texts: Sequence[str],
        width: float,
        max_lines: int,
        sizes: Sequence[int],
        *,
        bold: bool = False,
        fits: Callable[[list[FittedText]], bool] = lambda group: True,
    ) -> list[FittedText]:
        """One shared size for a group: the largest at which all fit cleanly and `fits`."""
        allowed = tuple(s for s in sizes if s >= self.canvas.min_font) or (self.canvas.min_font,)
        for size in allowed:
            group = [self.fit(t, width, max_lines, (size,), bold=bold) for t in texts]
            if all(f.clean for f in group) and fits(group):
                return group
        return [self.fit(t, width, max_lines, (allowed[-1],), bold=bold) for t in texts]

    def rect(
        self, box: Box, fill: str, *, stroke: str | None = None, radius: float = 0, width: float = 2
    ) -> None:
        outline = f' stroke="{stroke}" stroke-width="{width}"' if stroke else ""
        self._parts.append(
            f'<rect x="{box.x:.1f}" y="{box.y:.1f}" width="{box.w:.1f}" height="{box.h:.1f}" '
            f'rx="{radius}" fill="{fill}"{outline}/>'
        )

    def circle(
        self, cx: float, cy: float, r: float, fill: str, *, stroke: str | None = None
    ) -> None:
        outline = f' stroke="{stroke}" stroke-width="3"' if stroke else ""
        self._parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}"{outline}/>'
        )

    def line(
        self, x1: float, y1: float, x2: float, y2: float, color: str, *, width: float = 3
    ) -> None:
        self._parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" '
            f'stroke-width="{width}" stroke-linecap="round"/>'
        )

    def polyline(
        self, points: Sequence[tuple[float, float]], color: str, *, width: float = 3
    ) -> None:
        coords = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        self._parts.append(
            f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="{width}" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
        )

    def arrowhead(
        self, x: float, y: float, dx: float, dy: float, color: str, size: float = 14
    ) -> None:
        """A filled triangle with its tip at (x, y) pointing along unit vector (dx, dy)."""
        bx, by = x - dx * size, y - dy * size
        px, py = -dy * size * 0.6, dx * size * 0.6
        self._parts.append(
            f'<path d="M {x:.1f} {y:.1f} L {bx + px:.1f} {by + py:.1f} '
            f'L {bx - px:.1f} {by - py:.1f} Z" fill="{color}"/>'
        )

    def icon(self, name: IconName, cx: float, cy: float, size: float, color: str) -> None:
        self._parts.append(icon_markup(name, cx, cy, size, color))

    def text(
        self,
        fitted: FittedText,
        x: float,
        top: float,
        box: Box,
        *,
        color: str,
        background: str,
        bold: bool = False,
        anchor: str = "start",
    ) -> float:
        """Emit the lines and return the y just below the block."""
        weight = ' font-weight="700"' if bold else ""
        # Mark degraded fits so the quality gate can trigger correction (D-020).
        fit = ""
        if fitted.broken or fitted.truncated:
            fit = f' data-fit="{"broken" if fitted.broken else "truncated"}"'
        for i, line in enumerate(fitted.lines):
            y = top + fitted.size * ASCENT + i * fitted.size * LINE_HEIGHT
            self._parts.append(
                f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT_FAMILY}" '
                f'font-size="{fitted.size}"{weight} fill="{color}" text-anchor="{anchor}" '
                f'data-box="{box.attr()}" data-bg="{background}"{fit}>{escape(line)}</text>'
            )
        return top + block_height(fitted)

    def svg(self) -> str:
        w, h = self.canvas.width, self.canvas.height
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" role="img" aria-label={quoteattr(self.title)}>\n'
            f"<title>{escape(self.title)}</title>\n"
            f'<rect width="{w}" height="{h}" fill="{self.theme.background}"/>\n'
            + "\n".join(self._parts)
            + "\n</svg>"
        )


def block_height(fitted: FittedText) -> float:
    """Height of a fitted block from the top of its first line to below its last.
    `fit_text` always returns at least one line (an ellipsis for empty text)."""
    return fitted.size * (ASCENT + DESCENT) + (len(fitted.lines) - 1) * fitted.size * LINE_HEIGHT
