"""SVG to PNG rasterisation with resvg (D-011). LinkedIn accepts JPG/PNG/GIF, not SVG.

Only the bundled fonts are loaded (`skip_system_fonts=True`), so output is identical on
Windows, GitHub runners and Streamlit Cloud. Exports render at `EXPORT_SCALE` (2x) for a
crisp, high-resolution PNG: 2160x2700 for portrait, well under LinkedIn's pixel limit.
"""

import resvg_py

from app.core.exceptions import ImageRenderError
from app.images.text import BOLD_FONT, FONT_FAMILY, REGULAR_FONT

EXPORT_SCALE = 2.0


def render_png(svg_markup: str, *, scale: float = EXPORT_SCALE) -> bytes:
    try:
        return resvg_py.svg_to_bytes(
            svg_string=svg_markup,
            skip_system_fonts=True,
            font_files=[str(REGULAR_FONT), str(BOLD_FONT)],
            font_family=FONT_FAMILY,
            sans_serif_family=FONT_FAMILY,
            zoom=scale,
        )
    except Exception as exc:  # noqa: BLE001 - the Rust binding raises untyped errors
        raise ImageRenderError(f"SVG rendering failed: {type(exc).__name__}") from None
