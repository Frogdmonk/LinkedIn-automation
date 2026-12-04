"""Text measurement and fitting for diagrams (plan.md §9: readable text, no clipped labels).

Widths come from the same bundled TTF that resvg renders with (`fonts/`, OFL), measured
with Pillow. A live comparison showed Pillow within about 1% of resvg's output, so
`WIDTH_SAFETY` adds 3%. `fit_text` tries font sizes from large to small, word-wrapping at
each, and at the smallest size truncates with an ellipsis, so text never overflows.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

FONT_DIR = Path(__file__).parent / "fonts"
REGULAR_FONT = FONT_DIR / "IBMPlexSans-Regular.ttf"
BOLD_FONT = FONT_DIR / "IBMPlexSans-Bold.ttf"
FONT_FAMILY = "IBM Plex Sans"
WIDTH_SAFETY = 1.03
ELLIPSIS = "…"
# Typographic characters the bundled font draws beyond Latin. Anything else (emoji,
# symbols) would render as missing glyphs, so it is dropped.
_EXTRA_GLYPHS = frozenset(
    chr(code)
    for code in (
        0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D,  # dashes and curly quotes
        0x2022, 0x2026, 0x2190, 0x2191, 0x2192, 0x2193, 0x2194,  # bullet, ellipsis, arrows
        0x2713,  # check mark
        0x00B7, 0x00D7, 0x2248, 0x2260, 0x2264, 0x2265, 0x221E, 0x20AC, 0x00A3,  # math, currency
        0x2030, 0x2032, 0x2122,  # per mille, prime, trade mark
    )
)  # fmt: skip
_MARKDOWN = re.compile(r"[*_`]+|^#+\s+")  # emphasis markers; '# ' headings
_SPACE = re.compile(r"\s+")
# Unicode hyphen/space variants that models emit (e.g. U+2011 in "cross-encoder"),
# normalised to ASCII so the glyph filter below does not silently delete them.
_TYPOGRAPHIC = {
    0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2212: "-",  # hyphens and minus
    0x00A0: " ", 0x2009: " ", 0x202F: " ", 0x200B: "",  # no-break, thin, zero-width spaces
}  # fmt: skip


@lru_cache(maxsize=128)
def _font(size: int, *, bold: bool) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(BOLD_FONT if bold else REGULAR_FONT), size)


def text_width(text: str, size: int, *, bold: bool = False) -> float:
    return _font(size, bold=bold).getlength(text) * WIDTH_SAFETY


def clean_text(text: str) -> str:
    """Drop markdown markers and glyphs the font cannot draw; collapse whitespace."""
    kept = "".join(
        ch
        for ch in unicodedata.normalize("NFC", _MARKDOWN.sub("", text.translate(_TYPOGRAPHIC)))
        if (ord(ch) < 0x0250 and unicodedata.category(ch)[0] != "C") or ch in _EXTRA_GLYPHS
    )
    return _SPACE.sub(" ", kept).strip()


def _break_long_word(word: str, size: int, bold: bool, max_width: float) -> list[str]:
    pieces: list[str] = []
    current = ""
    for ch in word:
        if current and text_width(current + ch, size, bold=bold) > max_width:
            pieces.append(current)
            current = ch
        else:
            current += ch
    return [*pieces, current] if current else pieces


def wrap(text: str, size: int, max_width: float, *, bold: bool = False) -> list[str]:
    """Greedy word wrap. A single word wider than the line is broken by characters."""
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        candidate = f"{current} {word}".strip()
        if text_width(candidate, size, bold=bold) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
        if text_width(word, size, bold=bold) <= max_width:
            current = word
        else:
            *full, current = _break_long_word(word, size, bold, max_width)
            lines.extend(full)
    if current:
        lines.append(current)
    return lines


@dataclass(frozen=True, slots=True)
class FittedText:
    size: int
    lines: tuple[str, ...]
    broken: bool = False  # a word had to be split across lines
    truncated: bool = False  # text was cut and ended with an ellipsis

    @property
    def clean(self) -> bool:
        return not (self.broken or self.truncated)


def fit_text(
    text: str, *, max_width: float, max_lines: int, sizes: Sequence[int], bold: bool = False
) -> FittedText:
    """The largest size from `sizes` (descending) at which `text` fits in `max_lines`
    lines of `max_width`. Otherwise the smallest size, truncated with an ellipsis."""
    cleaned = clean_text(text) or ELLIPSIS
    words = cleaned.split()
    for size in sizes:
        lines = wrap(cleaned, size, max_width, bold=bold)
        broken = " ".join(lines).split() != words
        if len(lines) <= max_lines and not broken:
            return FittedText(size, tuple(lines))
    # Last resort at the smallest size: break long words, then truncate if still too long.
    size = sizes[-1]
    lines = wrap(cleaned, size, max_width, bold=bold)
    broken = " ".join(lines).split() != words
    if len(lines) <= max_lines:
        return FittedText(size, tuple(lines), broken=broken)
    kept = lines[:max_lines]
    last = kept[-1]
    while last and text_width(last + ELLIPSIS, size, bold=bold) > max_width:
        last = last[:-1].rstrip()
    kept[-1] = last + ELLIPSIS
    return FittedText(size, tuple(kept), broken=broken, truncated=True)
