"""Deterministic SVG diagrams, 1200x627 (plan.md §9, T6.5).

Three templates cover the plan's examples: a takeaway card (key points), a pipeline
(RAG flows, agent loops, request lifecycles) and a comparison (two approaches).
- **Fitting.** Every text element is fitted against its box with `fit_text`. A group of
  texts shares one font size: the largest at which all of them fit without breaking a
  word or truncating, so nothing is clipped and sizes stay consistent.
- **Safety.** Output is escaped XML with no external references, scripts or images.
"""

from collections.abc import Callable, Sequence
from xml.sax.saxutils import escape

from app.images.text import FONT_FAMILY, FittedText, fit_text
from app.schemas.image import GENERATED_HEIGHT, GENERATED_WIDTH, DiagramSpec, DiagramTemplate

W, H = GENERATED_WIDTH, GENERATED_HEIGHT
MARGIN = 64
CONTENT_W = W - 2 * MARGIN
FOOTER_RESERVE = 40  # vertical space kept free for the footer line
LINE_HEIGHT = 1.25
ASCENT = 0.93  # baseline offset as a fraction of font size (IBM Plex Sans)

# Neutral, professional palette (plan.md §21: no gradients or decoration).
BACKGROUND = "#F7F7F5"
TEXT = "#1F2328"
MUTED = "#57606A"
ACCENT = "#2F6FEB"
PANEL = "#FFFFFF"
BORDER = "#D0D7DE"
ON_ACCENT = "#FFFFFF"

TITLE_SIZES = (56, 52, 48, 44, 40, 36, 32)
BODY_SIZES = (30, 28, 26, 24, 22, 20, 18)
BOX_SIZES = (28, 26, 24, 22, 20, 18, 16)
HEADER_SIZES = (28, 24, 20)
FOOTER_SIZE = 20
ITEM_GAP = 18
CELL_PADDING = 24
COMPARISON_SEPARATOR = "|"


def _text(
    fitted: FittedText, x: float, top: float, *, bold: bool, color: str, anchor: str = "start"
) -> str:
    weight = ' font-weight="700"' if bold else ""
    spans = []
    for i, line in enumerate(fitted.lines):
        y = top + fitted.size * ASCENT + i * fitted.size * LINE_HEIGHT
        spans.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT_FAMILY}" '
            f'font-size="{fitted.size}"{weight} fill="{color}" text-anchor="{anchor}">'
            f"{escape(line)}</text>"
        )
    return "\n".join(spans)


def _fit_group(
    texts: Sequence[str],
    *,
    width: float,
    max_lines: int,
    sizes: Sequence[int],
    bold: bool,
    fits: Callable[[list[FittedText]], bool],
) -> list[FittedText]:
    """The largest shared size at which every text is clean (no broken words, no
    truncation) and `fits` accepts the group. Otherwise the smallest size."""
    for size in sizes:
        group = [
            fit_text(t, max_width=width, max_lines=max_lines, sizes=(size,), bold=bold)
            for t in texts
        ]
        if all(f.clean for f in group) and fits(group):
            return group
    return [
        fit_text(t, max_width=width, max_lines=max_lines, sizes=(sizes[-1],), bold=bold)
        for t in texts
    ]


def _title(spec: DiagramSpec, max_lines: int) -> tuple[str, float]:
    fitted = fit_text(
        spec.title, max_width=CONTENT_W, max_lines=max_lines, sizes=TITLE_SIZES, bold=True
    )
    bottom = MARGIN + fitted.height(LINE_HEIGHT)
    return _text(fitted, MARGIN, MARGIN, bold=True, color=TEXT), bottom


def _footer(spec: DiagramSpec) -> str:
    if not spec.footer:
        return ""
    fitted = fit_text(spec.footer, max_width=CONTENT_W, max_lines=1, sizes=(FOOTER_SIZE,))
    return _text(fitted, MARGIN, H - MARGIN + 8, color=MUTED, bold=False)


def _frame(body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}">\n'
        f'<rect width="{W}" height="{H}" fill="{BACKGROUND}"/>\n'
        f'<rect x="0" y="0" width="10" height="{H}" fill="{ACCENT}"/>\n'
        f"{body}\n</svg>"
    )


def _takeaway_card(spec: DiagramSpec) -> str:
    title, bottom = _title(spec, max_lines=3)
    top = bottom + 36
    available = H - MARGIN - FOOTER_RESERVE - top

    def fits(group: list[FittedText]) -> bool:
        total = sum(f.height(LINE_HEIGHT) for f in group) + ITEM_GAP * (len(group) - 1)
        return total <= available

    items = _fit_group(
        spec.items, width=CONTENT_W - 60, max_lines=2, sizes=BODY_SIZES, bold=False, fits=fits
    )
    parts = [title]
    y = top
    for index, item in enumerate(items, start=1):
        cy = y + item.size * 0.6
        parts.append(f'<circle cx="{MARGIN + 20}" cy="{cy:.1f}" r="20" fill="{ACCENT}"/>')
        parts.append(
            f'<text x="{MARGIN + 20}" y="{cy + 7:.1f}" font-family="{FONT_FAMILY}" '
            f'font-size="20" font-weight="700" fill="{ON_ACCENT}" text-anchor="middle">'
            f"{index}</text>"
        )
        parts.append(_text(item, MARGIN + 60, y, bold=False, color=TEXT))
        y += item.height(LINE_HEIGHT) + ITEM_GAP
    parts.append(_footer(spec))
    return _frame("\n".join(parts))


def _pipeline(spec: DiagramSpec) -> str:
    title, bottom = _title(spec, max_lines=2)
    steps = spec.items
    arrow_gap = 44
    box_w = (CONTENT_W - arrow_gap * (len(steps) - 1)) / len(steps)
    box_h = 230
    text_h = box_h - 70
    box_top = bottom + max((H - MARGIN - FOOTER_RESERVE - bottom - box_h) / 2, 24)
    labels = _fit_group(
        steps,
        width=box_w - 28,
        max_lines=4,
        sizes=BOX_SIZES,
        bold=True,
        fits=lambda group: all(f.height(LINE_HEIGHT) <= text_h for f in group),
    )
    parts = [title]
    for i, label in enumerate(labels):
        x = MARGIN + i * (box_w + arrow_gap)
        parts.append(
            f'<rect x="{x:.1f}" y="{box_top:.1f}" width="{box_w:.1f}" height="{box_h}" '
            f'rx="14" fill="{PANEL}" stroke="{BORDER}" stroke-width="2"/>'
        )
        parts.append(
            f'<text x="{x + 16:.1f}" y="{box_top + 34:.1f}" font-family="{FONT_FAMILY}" '
            f'font-size="18" font-weight="700" fill="{ACCENT}">STEP {i + 1}</text>'
        )
        text_top = box_top + 52 + (text_h - label.height(LINE_HEIGHT)) / 2
        parts.append(_text(label, x + box_w / 2, text_top, bold=True, color=TEXT, anchor="middle"))
        if i < len(labels) - 1:
            ax, ay = x + box_w + 8, box_top + box_h / 2
            tip = ax + arrow_gap - 16
            parts.append(
                f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{tip - 6:.1f}" y2="{ay:.1f}" '
                f'stroke="{ACCENT}" stroke-width="4"/>'
            )
            parts.append(
                f'<path d="M {tip:.1f} {ay:.1f} L {tip - 12:.1f} {ay - 9:.1f} '
                f'L {tip - 12:.1f} {ay + 9:.1f} Z" fill="{ACCENT}"/>'
            )
    parts.append(_footer(spec))
    return _frame("\n".join(parts))


def _row_heights(group: Sequence[FittedText]) -> list[float]:
    """Each comparison row is as tall as its taller cell plus padding."""
    return [
        max(group[i].height(LINE_HEIGHT), group[i + 1].height(LINE_HEIGHT)) + CELL_PADDING
        for i in range(0, len(group), 2)
    ]


def _comparison(spec: DiagramSpec) -> str:
    rows = [item.split(COMPARISON_SEPARATOR, 1) for item in spec.items]
    if not all(len(row) == 2 for row in rows):
        return _takeaway_card(spec)  # malformed rows: degrade to a card rather than mislead
    title, bottom = _title(spec, max_lines=2)
    col_gap = 32
    col_w = (CONTENT_W - col_gap) / 2
    header_top = bottom + 28
    rows_top = header_top + 72
    available = H - MARGIN - FOOTER_RESERVE - rows_top
    row_gap = 6
    cells = [cell.strip() for row in rows for cell in row]
    fitted = _fit_group(
        cells,
        width=col_w - 32,
        max_lines=2,
        sizes=BODY_SIZES,
        bold=False,
        fits=lambda group: sum(_row_heights(group)) + row_gap * (len(rows) - 1) <= available,
    )
    parts = [title]
    for c, label in enumerate((spec.left_label or "Option A", spec.right_label or "Option B")):
        x = MARGIN + c * (col_w + col_gap)
        parts.append(
            f'<rect x="{x:.1f}" y="{header_top:.1f}" width="{col_w:.1f}" height="56" '
            f'rx="10" fill="{ACCENT}"/>'
        )
        header = fit_text(label, max_width=col_w - 32, max_lines=1, sizes=HEADER_SIZES, bold=True)
        header_y = header_top + (56 - header.size) / 2 - 2
        parts.append(
            _text(header, x + col_w / 2, header_y, bold=True, color=ON_ACCENT, anchor="middle")
        )
    y = rows_top
    for r, height in enumerate(_row_heights(fitted)):
        for c in range(2):
            x = MARGIN + c * (col_w + col_gap)
            fill = PANEL if r % 2 == 0 else BACKGROUND
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{col_w:.1f}" height="{height:.1f}" '
                f'rx="8" fill="{fill}" stroke="{BORDER}"/>'
            )
            cell = fitted[r * 2 + c]
            cell_top = y + (height - cell.height(LINE_HEIGHT)) / 2
            parts.append(_text(cell, x + 16, cell_top, bold=False, color=TEXT))
        y += height + row_gap
    parts.append(_footer(spec))
    return _frame("\n".join(parts))


_RENDERERS = {
    DiagramTemplate.TAKEAWAY_CARD: _takeaway_card,
    DiagramTemplate.PIPELINE: _pipeline,
    DiagramTemplate.COMPARISON: _comparison,
}


def render_svg(spec: DiagramSpec) -> str:
    return _RENDERERS[spec.template](spec)
