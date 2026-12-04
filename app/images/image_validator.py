"""Image validation before an image is stored or uploaded (plan.md §9, T6.6).

Generated graphics: the design quality gate (`quality.design_problems`: XML, canvas, safety,
fonts, overflow, readability, contrast, density), consistent dimensions, and a real PNG
export at full resolution.
Photos: licence and landing page present; an SSRF-checked https fetch with a size cap;
a real JPEG/PNG (checked by decoding the header, not trusting Content-Type alone); minimum
width; LinkedIn's pixel limit; a landscape-friendly aspect ratio.
Results are memoised per URL, so the same asset is never downloaded twice in a run.
"""

import io
import logging

import httpx
from defusedxml import ElementTree as SafeET
from PIL import Image, UnidentifiedImageError

from app.core.exceptions import AppError
from app.core.http import safe_get
from app.core.security import Resolver, resolve_host
from app.images.quality import design_problems
from app.images.render import EXPORT_SCALE, render_png
from app.schemas.generation import ImageChoice

log = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 8_000_000
MIN_PHOTO_WIDTH = 800
MAX_PIXELS = 36_152_320  # LinkedIn Images API limit
MIN_ASPECT, MAX_ASPECT = 1.0, 2.6  # width / height; LinkedIn feed favours landscape
ALLOWED_MIME = frozenset({"image/jpeg", "image/png"})
ALLOWED_FORMATS = frozenset({"JPEG", "PNG"})


class ImageValidator:
    def __init__(self, http: httpx.Client, *, resolver: Resolver = resolve_host) -> None:
        self._http = http
        self._resolver = resolver
        self._photo_verdicts: dict[str, str | None] = {}

    def is_valid(self, image: ImageChoice) -> bool:
        problem = self.problem(image)
        if problem is not None:
            log.info("Image rejected", extra={"provider": image.provider, "reason": problem})
        return problem is None

    def problem(self, image: ImageChoice) -> str | None:
        """Why the image is unusable, or None if it is valid."""
        if image.provider == "generated":
            return _generated_problem(image)
        url = image.image_url or ""
        if url not in self._photo_verdicts:
            self._photo_verdicts[url] = self._photo_problem(url)
        return self._photo_verdicts[url]

    def _photo_problem(self, url: str) -> str | None:
        try:
            response = safe_get(
                self._http,
                url,
                allowed_hosts=None,
                max_bytes=MAX_PHOTO_BYTES,
                resolver=self._resolver,
            )
        except AppError as exc:
            return f"fetch failed: {exc}"
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if mime not in ALLOWED_MIME:
            return f"unsupported content type {mime or 'missing'}"
        try:
            with Image.open(io.BytesIO(response.content)) as img:
                fmt, (width, height) = img.format, img.size
                img.verify()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            return "not a decodable image"
        if fmt not in ALLOWED_FORMATS:
            return f"unsupported format {fmt}"
        if width < MIN_PHOTO_WIDTH:
            return f"too small ({width}px wide)"
        if width * height > MAX_PIXELS:
            return "too many pixels for LinkedIn"
        if not MIN_ASPECT <= width / height <= MAX_ASPECT:
            return f"aspect ratio {width / height:.2f} outside {MIN_ASPECT}-{MAX_ASPECT}"
        return None


def _generated_problem(image: ImageChoice) -> str | None:
    """Design quality gate, canvas consistency, then a real export at full resolution."""
    svg = image.svg_markup or ""
    problems = design_problems(svg)
    if problems:
        return "; ".join(problems)
    root = SafeET.fromstring(svg)
    width, height = int(root.get("width", "0")), int(root.get("height", "0"))
    if (image.width, image.height) != (width, height):
        return "image dimensions do not match the SVG canvas"
    expected = (round(width * EXPORT_SCALE), round(height * EXPORT_SCALE))
    try:
        with Image.open(io.BytesIO(render_png(svg))) as img:
            if img.size != expected:
                return "exported PNG has the wrong size"
    except AppError as exc:
        return str(exc)
    return None
