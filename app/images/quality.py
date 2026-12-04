"""Visual quality gate and deterministic corrections (D-020).

`design_problems` inspects a rendered SVG on its own terms. It checks:
- well-formed XML and a supported canvas size;
- no scripts, images, links or external references;
- only the bundled font;
- each text line inside its annotated container and the canvas, with no broken words or
  truncation;
- readable font sizes;
- WCAG contrast against the annotated background;
- word density.

`spec_problems` checks the design against the post: enough nodes for the format, and every
statistic quoted from the post, never invented.

The corrections are deterministic: `trim_design` enforces format limits and drops invalid
edges; `corrections` lists compacted (secondary text removed) and portrait-reframed
variants for a design that is too dense for its canvas.
"""

import re

from defusedxml import ElementTree as SafeET

from app.images.design import ASCENT, CANVAS_BY_SIZE, DESCENT, Box
from app.images.svg_generator import NODE_LIMITS
from app.images.text import FONT_FAMILY, text_width
from app.schemas.image import CanvasFormat, VisualDesign, VisualFormat

SVG_NS = "{http://www.w3.org/2000/svg}"
FORBIDDEN_TAGS = frozenset({"script", "image", "foreignObject", "use", "a", "iframe", "style"})
TOLERANCE = 1.5  # px, for rounding in emitted coordinates
NORMAL_CONTRAST, LARGE_CONTRAST = 4.5, 3.0  # WCAG AA
MAX_REPORTED = 8
COMPARISON_FORMATS = frozenset({VisualFormat.BEFORE_AFTER, VisualFormat.MYTH_VS_FACT})
MIN_ITEM_WORDS = 3  # comparison items must carry a point, not just name a side
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_SPACE = re.compile(r"\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(foreground: str, background: str) -> float:
    high, low = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _required_contrast(size: int, bold: bool) -> float:
    large = size >= 24 or (bold and size >= 19)  # WCAG "large text" in CSS px
    return LARGE_CONTRAST if large else NORMAL_CONTRAST


def _parse_box(value: str | None) -> Box | None:
    try:
        x, y, w, h = (float(part) for part in (value or "").split(","))
    except ValueError:
        return None
    return Box(x, y, w, h)


def design_problems(svg: str) -> list[str]:
    try:
        root = SafeET.fromstring(svg)
    except (SafeET.ParseError, ValueError):
        return ["SVG is not well-formed XML"]
    if root.tag != f"{SVG_NS}svg":
        return ["not an SVG document"]
    try:
        size = (int(root.get("width", "")), int(root.get("height", "")))
    except ValueError:
        return ["SVG has no numeric canvas size"]
    canvas = CANVAS_BY_SIZE.get(size)
    if canvas is None:
        return [f"canvas {size[0]}x{size[1]} is not a supported LinkedIn size"]

    problems: list[str] = []
    for element in root.iter():
        tag = str(element.tag).removeprefix(SVG_NS)
        if tag in FORBIDDEN_TAGS:
            problems.append(f"forbidden element <{tag}>")
        for name, value in element.attrib.items():
            local = name.rsplit("}", 1)[-1]
            if "href" in local or local.startswith("on") or "url(" in value:
                problems.append(f"forbidden attribute {local}")

    words = 0
    for node in root.iter(f"{SVG_NS}text"):
        text = node.text or ""
        words += len(text.split())
        problems.extend(
            _text_problems(node.attrib, text, canvas.width, canvas.height, canvas.min_font)
        )
    if words > canvas.max_words:
        problems.append(f"too dense: {words} words (limit {canvas.max_words})")
    return list(dict.fromkeys(problems))[:MAX_REPORTED]


def _text_problems(
    attrs: dict[str, str], text: str, width: int, height: int, min_font: int
) -> list[str]:
    snippet = repr(text[:32])
    if attrs.get("font-family") != FONT_FAMILY:
        return [f"text {snippet} uses a font that is not bundled"]
    box, background, fill = (
        _parse_box(attrs.get("data-box")),
        attrs.get("data-bg", ""),
        attrs.get("fill", ""),
    )
    if box is None or not _HEX.match(background) or not _HEX.match(fill):
        return [f"text {snippet} lacks layout annotations"]
    size, bold = int(float(attrs.get("font-size", "0"))), attrs.get("font-weight") == "700"
    problems = []
    degraded = attrs.get("data-fit")
    if degraded == "broken":
        problems.append(f"text {snippet} only fits by breaking a word")
    elif degraded == "truncated":
        problems.append(f"text {snippet} was truncated to fit")
    if size < min_font:
        problems.append(f"text {snippet} is {size}px, below the readable minimum {min_font}px")
    measured = text_width(text, size, bold=bold)
    x, baseline = float(attrs.get("x", "0")), float(attrs.get("y", "0"))
    left = x - measured / 2 if attrs.get("text-anchor") == "middle" else x
    top, bottom = baseline - size * ASCENT, baseline + size * DESCENT
    if (
        left < box.x - TOLERANCE
        or left + measured > box.right + TOLERANCE
        or top < box.y - TOLERANCE
        or bottom > box.bottom + TOLERANCE
    ):
        problems.append(f"text {snippet} overflows its container")
    if left < 0 or left + measured > width or top < 0 or bottom > height:
        problems.append(f"text {snippet} is outside the canvas")
    ratio = contrast_ratio(fill, background)
    if ratio < _required_contrast(size, bold):
        problems.append(f"text {snippet} has insufficient contrast ({ratio:.1f}:1)")
    return problems


def _normalise(text: str) -> str:
    return _SPACE.sub("", text.lower())


def _grounded(value: str, source_text: str) -> bool:
    """Every number in the value appears in the post. This allows "71% → 84%" or
    "< $0.002" built from quoted figures. A value without digits must appear verbatim."""
    numbers = _NUMBER.findall(value)
    if not numbers:
        return _normalise(value) in _normalise(source_text)
    return set(numbers) <= set(_NUMBER.findall(source_text))


def spec_problems(design: VisualDesign, source_text: str) -> list[str]:
    minimum, _ = NODE_LIMITS[design.format]
    problems = []
    if len(design.nodes) < minimum:
        problems.append(
            f"{design.format.value} needs at least {minimum} nodes, got {len(design.nodes)}"
        )
    if design.format in COMPARISON_FORMATS:
        problems.extend(
            f"item {n.label!r} is too vague: state the actual point "
            f"in at least {MIN_ITEM_WORDS} words"
            for n in design.nodes
            if len(n.label.split()) < MIN_ITEM_WORDS
        )
    if design.format is VisualFormat.STATISTICS:
        values = [n.value for n in design.nodes if n.value]
        if not values:
            problems.append("statistics format needs nodes with a value")
        problems.extend(
            f"statistic {value!r} uses a number that is not in the post "
            "(numbers must never be invented)"
            for value in values
            if not _grounded(value, source_text)
        )
    return problems


def trim_design(design: VisualDesign) -> VisualDesign:
    """Enforce the format's node limit and drop edges that do not connect two kept nodes."""
    _, maximum = NODE_LIMITS[design.format]
    nodes = design.nodes[:maximum]
    edges = [
        e
        for e in design.edges
        if e.source < len(nodes) and e.target < len(nodes) and e.source != e.target
    ]
    return design.model_copy(update={"nodes": nodes, "edges": edges})


def compact_design(design: VisualDesign) -> VisualDesign:
    """Deterministic correction for density and overflow: drop secondary text."""
    nodes = [n.model_copy(update={"detail": None}) for n in design.nodes]
    return design.model_copy(update={"nodes": nodes, "subheadline": None})


def corrections(design: VisualDesign) -> list[VisualDesign]:
    """The design, then deterministic corrections, least invasive first: drop secondary
    text; then move a dense square or landscape design to the taller portrait default,
    which keeps every word."""
    options = [design, compact_design(design)]
    if design.canvas is not CanvasFormat.PORTRAIT:
        tall = design.model_copy(update={"canvas": CanvasFormat.PORTRAIT})
        options += [tall, compact_design(tall)]
    return options
