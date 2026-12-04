"""Deterministic SVG rendering of a `VisualDesign` (plan.md §9, D-020).

Ten layouts share one design system (`design.py`): a header (accent rule, eyebrow,
headline, subheadline), a body laid out by format, and a hashtag footer.
- **Text.** Every line is fitted to its container and annotated for the quality checker.
- **Inputs.** The LLM supplies only text and closed-set choices. All geometry, colours and
  icons come from code, so the SVG cannot contain scripts, images or external references.
"""

import math
import re
from collections.abc import Callable, Sequence
from functools import partial

from app.images.design import CANVASES, THEMES, Box, SvgBuilder, block_height
from app.images.text import FittedText
from app.schemas.image import CanvasFormat, IconName, VisualDesign, VisualFormat, VisualNode

FORMAT_LABELS: dict[VisualFormat, str] = {
    VisualFormat.ARCHITECTURE: "Architecture",
    VisualFormat.BEFORE_AFTER: "Before and after",
    VisualFormat.THREE_STEP: "Three steps",
    VisualFormat.PROCESS_FLOW: "How it flows",
    VisualFormat.TIMELINE: "Timeline",
    VisualFormat.CONCEPT: "The big idea",
    VisualFormat.STATISTICS: "By the numbers",
    VisualFormat.MYTH_VS_FACT: "Myth vs fact",
    VisualFormat.TECHNICAL_BREAKDOWN: "Breakdown",
    VisualFormat.EDITORIAL: "Perspective",
}
# Node limits per format: a format below its minimum is a spec problem (quality.py);
# anything above the maximum is trimmed before rendering.
NODE_LIMITS: dict[VisualFormat, tuple[int, int]] = {
    VisualFormat.ARCHITECTURE: (2, 9),
    VisualFormat.BEFORE_AFTER: (2, 8),
    VisualFormat.THREE_STEP: (3, 3),
    VisualFormat.PROCESS_FLOW: (3, 6),
    VisualFormat.TIMELINE: (3, 6),
    VisualFormat.CONCEPT: (3, 7),
    VisualFormat.STATISTICS: (1, 4),
    VisualFormat.MYTH_VS_FACT: (2, 6),
    VisualFormat.TECHNICAL_BREAKDOWN: (3, 6),
    VisualFormat.EDITORIAL: (0, 1),
}
PERCENT = re.compile(r"^\d{1,3}(?:\.\d+)?%$")
SECTION_GAP = 28
MAX_PAIR_HEIGHT = 320.0  # beyond this a myth/fact panel is mostly empty space
MAX_PANEL_HEIGHT = 440.0  # the same for stacked before/after panels
ITEM_GAP = 10

type Layout = Callable[[SvgBuilder, VisualDesign, Box], None]


def alt_text(design: VisualDesign) -> str:
    return f"{design.headline}. {design.central_message}".strip()


def render_svg(design: VisualDesign, footer: str | None) -> str:
    builder = SvgBuilder(CANVASES[design.canvas], THEMES[design.theme], alt_text(design))
    content = builder.canvas.content
    footer_top = _footer(builder, footer, content)
    if design.format is VisualFormat.EDITORIAL:
        _editorial(builder, design, Box(content.x, content.y, content.w, footer_top - content.y))
    else:
        body_top = _header(builder, design, content)
        area = Box(content.x, body_top, content.w, footer_top - SECTION_GAP - body_top)
        _LAYOUTS[design.format](builder, design, area)
    return builder.svg()


# ---------------------------------------------------------------- shared components
def _is_wide(b: SvgBuilder) -> bool:
    return b.canvas is CANVASES[CanvasFormat.LANDSCAPE]


def _header(b: SvgBuilder, d: VisualDesign, content: Box) -> float:
    t, types = b.theme, b.canvas.types
    b.rect(Box(content.x, content.y, 48, 6), t.accent)
    y = content.y + 22
    eyebrow = b.fit(
        (d.eyebrow or FORMAT_LABELS[d.format]).upper(), content.w, 1, (types.eyebrow,), bold=True
    )
    y = (
        b.text(eyebrow, content.x, y, content, color=t.accent, background=t.background, bold=True)
        + 14
    )
    headline = b.fit(d.headline, content.w, b.canvas.headline_lines, types.headline, bold=True)
    y = b.text(headline, content.x, y, content, color=t.ink, background=t.background, bold=True)
    if d.subheadline:
        lines = 1 if _is_wide(b) else 2
        sub = b.fit(d.subheadline, content.w, lines, types.subheadline)
        y = b.text(sub, content.x, y + 14, content, color=t.muted, background=t.background)
    return y + (24 if _is_wide(b) else 44)


def _footer(b: SvgBuilder, footer: str | None, content: Box) -> float:
    if not footer:
        return content.bottom
    fitted = b.fit(footer, content.w, 1, (b.canvas.min_font,))
    top = content.bottom - block_height(fitted)
    b.line(content.x, top - 18, content.right, top - 18, b.theme.line, width=2)
    b.text(fitted, content.x, top, content, color=b.theme.muted, background=b.theme.background)
    return top - 18


def _allowed(b: SvgBuilder, sizes: Sequence[int]) -> tuple[int, ...]:
    return tuple(s for s in sizes if s >= b.canvas.min_font) or (b.canvas.min_font,)


type Pair = tuple[FittedText, FittedText | None]


def _fit_pairs(
    b: SvgBuilder,
    nodes: Sequence[VisualNode],
    width: float,
    height: float,
    *,
    label_lines: int = 2,
    detail_lines: int = 2,
) -> list[Pair]:
    """Label (bold) and detail for each node, with shared sizes, each pair at most
    `height` tall. Larger labels win, then larger details; details never exceed labels."""
    types = b.canvas.types
    for label_size in _allowed(b, types.label):
        labels = [b.fit(n.label, width, label_lines, (label_size,), bold=True) for n in nodes]
        if not all(f.clean for f in labels):
            continue
        for body_size in [s for s in _allowed(b, types.body) if s < label_size] or [
            b.canvas.min_font
        ]:
            details = [
                b.fit(n.detail, width, detail_lines, (body_size,)) if n.detail else None
                for n in nodes
            ]
            if all(d is None or d.clean for d in details) and all(
                _pair_height((label, detail)) <= height
                for label, detail in zip(labels, details, strict=True)
            ):
                return list(zip(labels, details, strict=True))
    smallest = b.canvas.min_font
    return [
        (
            b.fit(n.label, width, label_lines, (smallest,), bold=True),
            b.fit(n.detail, width, 1, (smallest,)) if n.detail else None,
        )
        for n in nodes
    ]


def _all_within(group: Sequence[FittedText], limit: float) -> bool:
    return all(block_height(f) <= limit for f in group)


def _pair_height(pair: Pair) -> float:
    label, detail = pair
    return block_height(label) + (ITEM_GAP + block_height(detail) if detail else 0)


def _draw_pair(
    b: SvgBuilder,
    pair: Pair,
    x: float,
    top: float,
    box: Box,
    background: str,
    *,
    anchor: str = "start",
) -> None:
    label, detail = pair
    y = b.text(
        label, x, top, box, color=b.theme.ink, background=background, bold=True, anchor=anchor
    )
    if detail:
        b.text(
            detail, x, y + ITEM_GAP, box, color=b.theme.muted, background=background, anchor=anchor
        )


def _badge(
    b: SvgBuilder, node: VisualNode, number: int, cx: float, cy: float, diameter: float
) -> None:
    """Icon in a tinted circle, or the step number when the node has no icon."""
    t = b.theme
    b.circle(cx, cy, diameter / 2, t.soft)
    if node.icon is not None:
        b.icon(node.icon, cx, cy, diameter * 0.5, t.accent)
        return
    box = Box(cx - diameter / 2, cy - diameter / 2, diameter, diameter)
    digit = b.fit(str(number), diameter, 1, _allowed(b, (int(diameter * 0.45),)), bold=True)
    b.text(
        digit,
        cx,
        cy - block_height(digit) / 2,
        box,
        color=t.accent,
        background=t.soft,
        bold=True,
        anchor="middle",
    )


def _arrow(b: SvgBuilder, x1: float, y1: float, x2: float, y2: float) -> None:
    length = math.hypot(x2 - x1, y2 - y1) or 1.0
    dx, dy = (x2 - x1) / length, (y2 - y1) / length
    b.line(x1, y1, x2 - dx * 10, y2 - dy * 10, b.theme.accent)
    b.arrowhead(x2, y2, dx, dy, b.theme.accent)


# ---------------------------------------------------------------- layouts
def _process_flow(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    if _is_wide(b):
        _flow_horizontal(b, d.nodes, area)
        return
    t, nodes = b.theme, d.nodes
    gap = 40
    row_h = min((area.h - gap * (len(nodes) - 1)) / len(nodes), 210)
    top = area.y + (area.h - (row_h * len(nodes) + gap * (len(nodes) - 1))) / 2
    badge = min(72.0, row_h - 32)
    text_x = area.x + 28 + badge + 28
    text_w = area.right - 24 - text_x
    pairs = _fit_pairs(b, nodes, text_w, row_h - 28)
    for i, (node, pair) in enumerate(zip(nodes, pairs, strict=True)):
        y = top + i * (row_h + gap)
        row = Box(area.x, y, area.w, row_h)
        b.rect(row, t.panel, stroke=t.line, radius=14)
        cx, cy = area.x + 28 + badge / 2, y + row_h / 2
        _badge(b, node, i + 1, cx, cy, badge)
        _draw_pair(
            b,
            pair,
            text_x,
            y + (row_h - _pair_height(pair)) / 2,
            Box(text_x, y, text_w, row_h),
            t.panel,
        )
        if i < len(nodes) - 1:
            _arrow(b, cx, y + row_h + 6, cx, y + row_h + gap - 6)


def _flow_horizontal(b: SvgBuilder, nodes: Sequence[VisualNode], area: Box) -> None:
    t = b.theme
    gap = 44
    box_w = (area.w - gap * (len(nodes) - 1)) / len(nodes)
    badge = min(56.0, area.h * 0.3)
    inner = Box(0, 0, box_w - 24, area.h - badge - 44)
    labels = b.fit_group(
        [n.label for n in nodes], inner.w, 4, b.canvas.types.label, bold=True,
        fits=lambda group: all(block_height(f) <= inner.h for f in group),
    )  # fmt: skip
    for i, (node, label) in enumerate(zip(nodes, labels, strict=True)):
        x = area.x + i * (box_w + gap)
        box = Box(x, area.y, box_w, area.h)
        b.rect(box, t.panel, stroke=t.line, radius=14)
        _badge(b, node, i + 1, x + box_w / 2, area.y + 16 + badge / 2, badge)
        text_box = Box(x + 12, area.y + badge + 28, box_w - 24, area.h - badge - 40)
        top = text_box.y + (text_box.h - block_height(label)) / 2
        b.text(
            label,
            x + box_w / 2,
            top,
            text_box,
            color=t.ink,
            background=t.panel,
            bold=True,
            anchor="middle",
        )
        if i < len(nodes) - 1:
            _arrow(b, x + box_w + 6, area.y + area.h / 2, x + box_w + gap - 6, area.y + area.h / 2)


def _three_step(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    t, nodes = b.theme, d.nodes[:3]
    numerals = [f"{i:02d}" for i in range(1, 4)]
    numeral_size = b.canvas.types.numeral
    if _is_wide(b):
        col_w = (area.w - 2 * SECTION_GAP) / 3
        pairs = _fit_pairs(
            b, nodes, col_w, area.h - numeral_size - 20, label_lines=2, detail_lines=2
        )
        for i, pair in enumerate(pairs):
            x = area.x + i * (col_w + SECTION_GAP)
            column = Box(x, area.y, col_w, area.h)
            n = b.fit(numerals[i], col_w, 1, (numeral_size,), bold=True)
            y = b.text(n, x, area.y, column, color=t.accent, background=t.background, bold=True)
            _draw_pair(b, pair, x, y + 12, column, t.background)
        return
    section_h = (area.h - 2 * SECTION_GAP) / 3
    numeral_w = numeral_size * 1.45
    text_x = area.x + numeral_w + 24
    text_w = area.right - text_x
    pairs = _fit_pairs(b, nodes, text_w, section_h - 16, label_lines=2, detail_lines=3)
    for i, pair in enumerate(pairs):
        y = area.y + i * (section_h + SECTION_GAP)
        if i:
            b.line(area.x, y - SECTION_GAP / 2, area.right, y - SECTION_GAP / 2, t.line, width=2)
        n = b.fit(numerals[i], numeral_w, 1, (numeral_size,), bold=True)
        b.text(
            n,
            area.x,
            y,
            Box(area.x, y, numeral_w, section_h),
            color=t.accent,
            background=t.background,
            bold=True,
        )
        top = y + numeral_size * 0.18  # align the label's cap height with the numeral's
        _draw_pair(b, pair, text_x, top, Box(text_x, y, text_w, section_h), t.background)


def _timeline(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    t, nodes = b.theme, d.nodes
    marker = b.canvas.min_font
    if _is_wide(b):
        spine_y = area.y + 14
        b.line(area.x, spine_y, area.right, spine_y, t.line, width=4)
        col_w = area.w / len(nodes)
        pairs = _fit_pairs(
            b, nodes, col_w - 24, area.h - 40 - marker * 1.5, label_lines=2, detail_lines=2
        )
        for i, (node, pair) in enumerate(zip(nodes, pairs, strict=True)):
            x = area.x + i * col_w
            b.circle(x + 12, spine_y, 10, t.panel, stroke=t.accent)
            column = Box(x, spine_y + 24, col_w - 24, area.h - 38)
            y = column.y
            if node.group:
                tag = b.fit(node.group, column.w, 1, (marker,), bold=True)
                y = (
                    b.text(tag, x, y, column, color=t.accent, background=t.background, bold=True)
                    + 6
                )
            _draw_pair(b, pair, x, y, column, t.background)
        return
    spine_x = area.x + 14
    b.line(spine_x, area.y + 10, spine_x, area.bottom - 10, t.line, width=4)
    row_h = area.h / len(nodes)
    text_x = area.x + 52
    text_w = area.right - text_x
    pairs = _fit_pairs(b, nodes, text_w, row_h - marker * 1.6 - 16)
    for i, (node, pair) in enumerate(zip(nodes, pairs, strict=True)):
        y = area.y + i * row_h
        row = Box(text_x, y, text_w, row_h)
        b.circle(spine_x, y + 18, 12, t.panel, stroke=t.accent)
        if node.group:
            tag = b.fit(node.group, text_w, 1, (marker,), bold=True)
            y = b.text(tag, text_x, y, row, color=t.accent, background=t.background, bold=True) + 6
        _draw_pair(b, pair, text_x, y, row, t.background)


def _architecture(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    """Layers are horizontal bands on tall canvases and vertical columns on wide ones."""
    t = b.theme
    order: dict[str, list[int]] = {}
    for index, node in enumerate(d.nodes):
        order.setdefault((node.group or "").strip(), []).append(index)
    named = len(order) > 1 or "" not in order
    columns = _is_wide(b)
    per_layer = 3 if columns else 4
    layers = [
        (name, idx[i : i + per_layer])
        for name, idx in order.items()
        for i in range(0, len(idx), per_layer)
    ][:4]
    gap = 56
    count = len(layers)
    tag_h = (b.canvas.min_font * 1.3 + 12) if named else 0.0
    bands: list[Box] = []
    slots: list[list[Box]] = []
    for r, (_, idx) in enumerate(layers):
        if columns:
            band_w = (area.w - gap * (count - 1)) / count
            band = Box(area.x + r * (band_w + gap), area.y, band_w, area.h)
            inner = Box(band.x + 14, band.y + 12 + tag_h, band.w - 28, band.h - 24 - tag_h)
            box_h = (inner.h - 14 * (len(idx) - 1)) / len(idx)
            slots.append(
                [Box(inner.x, inner.y + k * (box_h + 14), inner.w, box_h) for k in range(len(idx))]
            )
        else:
            band_h = (area.h - gap * (count - 1)) / count
            band = Box(area.x, area.y + r * (band_h + gap), area.w, band_h)
            label_w = 170.0 if named else 0.0
            inner_w = band.w - label_w - 32
            widest = max(len(row_idx) for _, row_idx in layers)
            box_w = min((inner_w - 20 * (widest - 1)) / widest, 300.0)
            row_w = len(idx) * box_w + (len(idx) - 1) * 20
            x0 = band.x + label_w + 16 + (inner_w - row_w) / 2
            slots.append(
                [
                    Box(x0 + k * (box_w + 20), band.y + 16, box_w, band.h - 32)
                    for k in range(len(idx))
                ]
            )
        bands.append(band)
    smallest = min((s for row in slots for s in row), key=lambda s: s.w * s.h)
    texts = [d.nodes[i].label for _, idx in layers for i in idx]
    for icon in (min(40.0, smallest.h * 0.3), 0.0):  # drop icons before labels overflow
        room = smallest.h - icon - 28
        labels = b.fit_group(
            texts, smallest.w - 20, 3, b.canvas.types.label, bold=True,
            fits=partial(_all_within, limit=room),
        )  # fmt: skip
        if all(f.clean for f in labels) and _all_within(labels, room):
            break
    fitted = iter(labels)
    boxes: dict[int, Box] = {}
    band_of: dict[int, Box] = {}
    for (name, idx), band, row in zip(layers, bands, slots, strict=True):
        b.rect(band, t.soft, radius=16)
        if named and columns:
            tag_box = Box(band.x + 14, band.y + 10, band.w - 28, tag_h)
            tag = b.fit(name.upper() or "SYSTEM", tag_box.w, 1, (b.canvas.min_font,), bold=True)
            b.text(tag, tag_box.x, tag_box.y, tag_box, color=t.ink, background=t.soft, bold=True)
        elif named:
            tag_box = Box(band.x + 16, band.y, 154, band.h)
            tag = b.fit(name.upper() or "SYSTEM", tag_box.w, 3, (b.canvas.min_font,), bold=True)
            b.text(
                tag,
                tag_box.x,
                band.y + (band.h - block_height(tag)) / 2,
                tag_box,
                color=t.ink,
                background=t.soft,
                bold=True,
            )
        for node_index, box in zip(idx, row, strict=True):
            node = d.nodes[node_index]
            boxes[node_index], band_of[node_index] = box, band
            b.rect(box, t.panel, stroke=t.line, radius=12)
            label = next(fitted)
            mark = node.icon if icon > 0 else None
            content_h = block_height(label) + ((icon + 8) if mark is not None else 0)
            y = box.y + (box.h - content_h) / 2
            if mark is not None:
                b.icon(mark, box.x + box.w / 2, y + icon / 2, icon, t.accent)
                y += icon + 8
            text_box = Box(box.x + 10, box.y + 6, box.w - 20, box.h - 12)
            b.text(
                label,
                box.x + box.w / 2,
                y,
                text_box,
                color=t.ink,
                background=t.panel,
                bold=True,
                anchor="middle",
            )
    edges = [
        (e.source, e.target)
        for e in d.edges
        if e.source in boxes and e.target in boxes and e.source != e.target
    ]
    if not edges:
        edges = [(layers[r][1][0], layers[r + 1][1][0]) for r in range(len(layers) - 1)]
    for source, target in edges:
        _connect(b, boxes[source], boxes[target], band_of[source], band_of[target], columns=columns)


def _connect(b: SvgBuilder, s: Box, e: Box, s_band: Box, e_band: Box, *, columns: bool) -> None:
    """Orthogonal connector with an arrowhead, routed through the gap between layers."""
    color = b.theme.accent
    if s_band == e_band:  # same layer: connect along the layer's axis
        if columns:
            upper, lower = (s, e) if s.y < e.y else (e, s)
            x = s.x + s.w / 2
            b.line(x, upper.bottom + 4, x, lower.y - 14, color)
            tip_y, direction = (lower.y - 4, 1.0) if e is lower else (upper.bottom + 4, -1.0)
            b.arrowhead(x, tip_y, 0.0, direction, color)
        else:
            left, right = (s, e) if s.x < e.x else (e, s)
            y = s.y + s.h / 2
            b.line(left.right + 4, y, right.x - 14, y, color)
            tip_x, direction = (right.x - 4, 1.0) if e is right else (left.right + 4, -1.0)
            b.arrowhead(tip_x, y, direction, 0.0, color)
        return
    if columns:
        forward = e_band.x > s_band.x
        direction = 1.0 if forward else -1.0
        start_x = s.right if forward else s.x
        end_x = e.x if forward else e.right
        mid = (s_band.right + e_band.x) / 2 if forward else (e_band.right + s_band.x) / 2
        sy, ey = s.y + s.h / 2, e.y + e.h / 2
        b.polyline([(start_x, sy), (mid, sy), (mid, ey), (end_x - direction * 14, ey)], color)
        b.arrowhead(end_x - direction * 2, ey, direction, 0.0, color)
        return
    down = e_band.y > s_band.y
    direction = 1.0 if down else -1.0
    sx, ex = s.x + s.w / 2, e.x + e.w / 2
    start_y = s.bottom if down else s.y
    end_y = e.y if down else e.bottom
    mid = (s_band.bottom + e_band.y) / 2 if down else (e_band.bottom + s_band.y) / 2
    b.polyline([(sx, start_y), (sx, mid), (ex, mid), (ex, end_y - direction * 14)], color)
    b.arrowhead(ex, end_y - direction * 2, 0.0, direction, color)


def _split(
    nodes: Sequence[VisualNode], first: str, second: str
) -> tuple[list[VisualNode], list[VisualNode]]:
    a = [n for n in nodes if (n.group or "").strip().lower() == first]
    z = [n for n in nodes if (n.group or "").strip().lower() == second]
    if a and z:
        return a, z
    half = max(1, len(nodes) // 2)
    return list(nodes[:half]), list(nodes[half:])


def _before_after(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    t = b.theme
    before, after = _split(d.nodes, "before", "after")
    panels = [
        ("BEFORE", before[:4], t.bad, t.bad_soft, IconName.CROSS),
        ("AFTER", after[:4], t.good, t.good_soft, IconName.CHECK),
    ]
    side_by_side = _is_wide(b) or b.canvas.width == b.canvas.height  # square or landscape
    if side_by_side:
        w = (area.w - SECTION_GAP) / 2
        boxes = [Box(area.x, area.y, w, area.h), Box(area.x + w + SECTION_GAP, area.y, w, area.h)]
    else:
        h = min((area.h - SECTION_GAP) / 2, MAX_PANEL_HEIGHT)
        top = area.y + (area.h - 2 * h - SECTION_GAP) / 2  # centre the pair of panels
        boxes = [Box(area.x, top, area.w, h), Box(area.x, top + h + SECTION_GAP, area.w, h)]
    for (title, items, tone, surface, mark), box in zip(panels, boxes, strict=True):
        _verdict_panel(b, box, title, items, tone, surface, mark)


def _verdict_panel(
    b: SvgBuilder,
    box: Box,
    title: str,
    items: Sequence[VisualNode],
    tone: str,
    surface: str,
    mark: IconName,
) -> None:
    """A tinted panel with a verdict heading and its items, vertically centred."""
    t = b.theme
    b.rect(box, surface, radius=18)
    inner = box.inset(28, 24)
    heading = b.fit(title, inner.w - 56, 1, (b.canvas.types.eyebrow,), bold=True)
    list_room = inner.h - 56

    def fits(group: list[FittedText]) -> bool:
        return sum(block_height(f) for f in group) + 18 * (len(group) - 1) <= list_room

    texts = b.fit_group([n.label for n in items], inner.w - 44, 3, b.canvas.types.label, fits=fits)
    content_h = 56 + sum(block_height(f) for f in texts) + 18 * (len(texts) - 1)
    top = inner.y + max((inner.h - content_h) / 2, 0)
    b.circle(inner.x + 18, top + 18, 18, tone)
    b.icon(mark, inner.x + 18, top + 18, 20, surface)
    b.text(
        heading,
        inner.x + 48,
        top + 18 - block_height(heading) / 2,
        inner,
        color=tone,
        background=surface,
        bold=True,
    )
    y = top + 56
    for fitted in texts:
        b.icon(mark, inner.x + 12, y + fitted.size * 0.55, fitted.size * 0.8, tone)
        y = b.text(fitted, inner.x + 44, y, inner, color=t.ink, background=surface) + 18


def _myth_vs_fact(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    """One row per pair: the myth on the left, its correction on the right."""
    t = b.theme
    myths, facts = _split(d.nodes, "myth", "fact")
    pairs = list(zip(myths, facts, strict=False))[: 2 if _is_wide(b) else 3]
    gap = 20
    row_h = min((area.h - SECTION_GAP * (len(pairs) - 1)) / len(pairs), MAX_PAIR_HEIGHT)
    block = row_h * len(pairs) + SECTION_GAP * (len(pairs) - 1)
    top = area.y + (area.h - block) / 2  # centre the pairs as a group
    half = (area.w - gap) / 2
    for i, (myth, fact) in enumerate(pairs):
        y = top + i * (row_h + SECTION_GAP)
        _verdict_panel(
            b, Box(area.x, y, half, row_h), "MYTH", [myth], t.bad, t.bad_soft, IconName.CROSS
        )
        _verdict_panel(
            b,
            Box(area.x + half + gap, y, half, row_h),
            "FACT",
            [fact],
            t.good,
            t.good_soft,
            IconName.CHECK,
        )


def _concept(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    t = b.theme
    center, satellites = d.nodes[0], d.nodes[1:7]
    cx, cy = area.x + area.w / 2, area.y + area.h / 2
    sat_w = min(320.0, area.w * (0.27 if _is_wide(b) else 0.4))
    sat_h = min(150.0, area.h * (0.3 if _is_wide(b) else 0.2))
    rx, ry = area.w / 2 - sat_w / 2, area.h / 2 - sat_h / 2
    icon = 36.0
    labels = b.fit_group(
        [n.label for n in satellites], sat_w - icon - 44, 3, b.canvas.types.label, bold=True,
        fits=lambda group: all(block_height(f) <= sat_h - 24 for f in group),
    )  # fmt: skip
    boxes = []
    for i in range(len(satellites)):
        angle = -math.pi / 2 + 2 * math.pi * i / len(satellites)
        px, py = cx + rx * math.cos(angle), cy + ry * math.sin(angle)
        boxes.append(Box(px - sat_w / 2, py - sat_h / 2, sat_w, sat_h))
    # The core circle must clear every satellite box by a visible margin.
    clearance = min(
        math.hypot(max(box.x - cx, 0, cx - box.right), max(box.y - cy, 0, cy - box.bottom))
        for box in boxes
    )
    radius = max(min(min(area.w, area.h) * 0.2, clearance - 20), b.canvas.min_font * 2.5)
    for box in boxes:  # connectors first, so boxes sit on top
        b.line(cx, cy, box.x + box.w / 2, box.y + box.h / 2, t.line, width=3)
    side = radius * 1.4
    core = Box(cx - side / 2, cy - side / 2, side, side)
    b.circle(cx, cy, radius, t.accent)
    core_label = b.fit(center.label, core.w, 3, b.canvas.types.label, bold=True)
    b.text(
        core_label,
        cx,
        cy - block_height(core_label) / 2,
        core,
        color=t.on_accent,
        background=t.accent,
        bold=True,
        anchor="middle",
    )
    for box, node, label in zip(boxes, satellites, labels, strict=True):
        b.rect(box, t.panel, stroke=t.line, radius=14)
        text_x = box.x + 16
        if node.icon is not None:
            b.icon(node.icon, box.x + 16 + icon / 2, box.y + box.h / 2, icon, t.accent)
            text_x += icon + 12
        text_box = Box(text_x, box.y + 8, box.right - 16 - text_x, box.h - 16)
        b.text(
            label,
            text_x,
            box.y + (box.h - block_height(label)) / 2,
            text_box,
            color=t.ink,
            background=t.panel,
            bold=True,
        )


def _statistics(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    """Percentages become a bar chart; other figures become tiles: a centred hero for one,
    stacked rows for two or three on tall canvases, a grid for four, columns when wide."""
    stats = [n for n in d.nodes if n.value][:4]
    if len(stats) >= 2 and all(PERCENT.match((n.value or "").strip()) for n in stats):
        _percent_bars(b, stats, area)
        return
    t = b.theme
    count = len(stats)
    cols = count if _is_wide(b) else (2 if count == 4 else 1)
    rows = math.ceil(count / cols)
    tile_w = (area.w - SECTION_GAP * (cols - 1)) / cols
    tile_h = (area.h - SECTION_GAP * (rows - 1)) / rows
    inner_w, inner_h = tile_w - 64, tile_h - 48
    hero = count == 1
    values, captions = _fit_stat_text(b, stats, inner_w, inner_h)
    for i, (value, caption) in enumerate(zip(values, captions, strict=True)):
        x0 = area.x + (i % cols) * (tile_w + SECTION_GAP)
        y0 = area.y + (i // cols) * (tile_h + SECTION_GAP)
        box = Box(x0, y0, tile_w, tile_h)
        b.rect(box, t.panel, stroke=t.line, radius=16)
        if not hero:
            b.rect(Box(box.x, box.y + 24, 8, box.h - 48), t.accent, radius=4)
        inner = Box(box.x + 32, box.y + 24, inner_w, inner_h)
        x, anchor = (inner.x + inner.w / 2, "middle") if hero else (inner.x, "start")
        top = inner.y + (inner.h - block_height(value) - 16 - block_height(caption)) / 2
        y = b.text(
            value, x, top, inner, color=t.accent, background=t.panel, bold=True, anchor=anchor
        )
        b.text(caption, x, y + 16, inner, color=t.ink, background=t.panel, anchor=anchor)


def _percent_bars(b: SvgBuilder, stats: Sequence[VisualNode], area: Box) -> None:
    t = b.theme
    row_h = min(area.h / len(stats), 190.0)
    value_w = 150.0
    track_w = area.w - value_w - 24
    labels = b.fit_group(
        [n.label for n in stats], area.w, 2, b.canvas.types.label, bold=True,
        fits=lambda group: all(block_height(f) <= row_h - 64 for f in group),
    )  # fmt: skip
    for i, (node, label) in enumerate(zip(stats, labels, strict=True)):
        y = area.y + i * row_h
        row = Box(area.x, y, area.w, row_h)
        bar_y = b.text(label, area.x, y, row, color=t.ink, background=t.background, bold=True) + 12
        share = min(float((node.value or "0").strip().rstrip("%")), 100.0) / 100
        b.rect(Box(area.x, bar_y, track_w, 28), t.soft, radius=14)
        b.rect(Box(area.x, bar_y, max(track_w * share, 28), 28), t.accent, radius=14)
        value_box = Box(area.x + track_w + 24, bar_y - 10, value_w, 48)
        value = b.fit(node.value or "", value_w, 1, b.canvas.types.label, bold=True)
        b.text(
            value,
            value_box.x,
            bar_y + 14 - block_height(value) / 2,
            value_box,
            color=t.ink,
            background=t.background,
            bold=True,
        )


def _technical_breakdown(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    t, nodes = b.theme, d.nodes
    row_h = area.h / len(nodes)
    tile = min(68.0, row_h - 24)
    text_x = area.x + tile + 28
    text_w = area.right - text_x
    pairs = _fit_pairs(b, nodes, text_w, row_h - 20)
    for i, (node, pair) in enumerate(zip(nodes, pairs, strict=True)):
        y = area.y + i * row_h
        if i:
            b.line(area.x, y, area.right, y, t.line, width=2)
        tile_box = Box(area.x, y + (row_h - tile) / 2, tile, tile)
        b.rect(tile_box, t.soft, radius=14)
        if node.icon is not None:
            b.icon(node.icon, tile_box.x + tile / 2, tile_box.y + tile / 2, tile * 0.52, t.accent)
        else:
            digit = b.fit(f"{i + 1}", tile, 1, _allowed(b, (int(tile * 0.45),)), bold=True)
            b.text(
                digit,
                tile_box.x + tile / 2,
                tile_box.y + (tile - block_height(digit)) / 2,
                tile_box,
                color=t.accent,
                background=t.soft,
                bold=True,
                anchor="middle",
            )
        _draw_pair(
            b,
            pair,
            text_x,
            y + (row_h - _pair_height(pair)) / 2,
            Box(text_x, y, text_w, row_h),
            t.background,
        )


def _editorial(b: SvgBuilder, d: VisualDesign, area: Box) -> None:
    t, types = b.theme, b.canvas.types
    b.rect(Box(area.x, area.y, 120, 10), t.accent)
    y = area.y + 34
    eyebrow = b.fit(
        (d.eyebrow or FORMAT_LABELS[VisualFormat.EDITORIAL]).upper(),
        area.w,
        1,
        (types.eyebrow,),
        bold=True,
    )
    y = b.text(eyebrow, area.x, y, area, color=t.accent, background=t.background, bold=True) + 28
    quote = d.nodes[0].label if d.nodes else None
    quote_fit = b.fit(quote, area.w - 40, 3, types.subheadline, bold=True) if quote else None
    reserved = (block_height(quote_fit) + 48) if quote_fit else 0
    sub_fit = (
        b.fit(d.subheadline, area.w, 3 if not _is_wide(b) else 1, types.subheadline)
        if d.subheadline
        else None
    )
    sub_h = (block_height(sub_fit) + 28) if sub_fit else 0
    available = area.bottom - y - reserved - sub_h
    max_lines = 3 if _is_wide(b) else 7
    headline = b.fit_group(
        [d.headline], area.w, max_lines, types.editorial_headline, bold=True,
        fits=lambda group: block_height(group[0]) <= available,
    )[0]  # fmt: skip
    y = b.text(headline, area.x, y, area, color=t.ink, background=t.background, bold=True)
    if sub_fit:
        b.text(sub_fit, area.x, y + 28, area, color=t.muted, background=t.background)
    if quote_fit:
        top = area.bottom - block_height(quote_fit) - 8
        b.rect(Box(area.x, top - 8, 8, block_height(quote_fit) + 16), t.accent)
        b.text(
            quote_fit,
            area.x + 32,
            top,
            Box(area.x + 32, top - 8, area.w - 32, block_height(quote_fit) + 16),
            color=t.ink,
            background=t.background,
            bold=True,
        )


def _fit_stat_text(
    b: SvgBuilder, stats: Sequence[VisualNode], width: float, height: float
) -> tuple[list[FittedText], list[FittedText]]:
    """Largest value size, then caption size, at which every tile fits its box. A long value
    ("71% -> 84%") steps down through headline sizes, so it stays a display figure instead
    of dropping straight to body size."""
    types = b.canvas.types
    for value_size in _allowed(b, sorted({*types.stat, *types.headline}, reverse=True)):
        values = [b.fit(n.value or "", width, 1, (value_size,), bold=True) for n in stats]
        if not all(v.clean for v in values):
            continue
        room = height - block_height(values[0]) - 16
        captions = b.fit_group(
            [n.label for n in stats], width, 3, types.label,
            fits=partial(_all_within, limit=room),
        )  # fmt: skip
        if all(c.clean and block_height(c) <= room for c in captions):
            return values, captions
    smallest = b.canvas.min_font
    return (
        [b.fit(n.value or "", width, 1, (smallest,), bold=True) for n in stats],
        [b.fit(n.label, width, 2, (smallest,)) for n in stats],
    )


_LAYOUTS: dict[VisualFormat, Layout] = {
    VisualFormat.ARCHITECTURE: _architecture,
    VisualFormat.BEFORE_AFTER: _before_after,
    VisualFormat.THREE_STEP: _three_step,
    VisualFormat.PROCESS_FLOW: _process_flow,
    VisualFormat.TIMELINE: _timeline,
    VisualFormat.CONCEPT: _concept,
    VisualFormat.STATISTICS: _statistics,
    VisualFormat.MYTH_VS_FACT: _myth_vs_fact,
    VisualFormat.TECHNICAL_BREAKDOWN: _technical_breakdown,
}
