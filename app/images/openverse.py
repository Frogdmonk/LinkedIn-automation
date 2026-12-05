"""Openverse photo search, CC0 and Public Domain Mark only (D-015, T6.2).

- Anonymous access: 100 requests/min and 1,000/day, confirmed by response headers on
  2026-12-04. Search is AND-like, so short, concrete phrases (1-3 nouns) work best: "data
  center" returned 240+ results, "server rack data center" returned none.
- Filters: `license=cc0,pdm`, `category=photograph`, `mature=false`. Results showing people
  or brands are skipped (publicity and trademark rights survive CC0), as are images too small
  for LinkedIn.
- Relevance: token overlap between the search phrases and the title and tags (0-100).
- The dashboard shows each photo's landing page so the reviewer can verify the licence
  (Openverse disclaims licence accuracy) and credits Openverse without implying
  endorsement (T8.x).
"""

import json
import re
from collections.abc import Sequence
from typing import Any

import httpx

from app.core.http import safe_get
from app.core.security import Resolver, resolve_host
from app.schemas.image import PhotoCandidate

SEARCH_URL = "https://api.openverse.org/v1/images/"
ALLOWED_HOSTS = frozenset({"api.openverse.org"})
ALLOWED_LICENSES = frozenset({"cc0", "pdm"})
MIN_WIDTH = 800
MAX_PHRASES_SEARCHED = 3
DEFAULT_PAGE_SIZE = 20  # anonymous maximum
# Photos of people risk personal and publicity rights (D-015). Openverse has no machine
# tags, so detection is textual: these terms in the title or tags, or too few tags to know
# what a photo shows, exclude it. Heuristic by nature: the reviewer confirms (D-022).
EXCLUDED_TERMS = frozenset(
    {
        "person", "people", "man", "men", "woman", "women", "girl", "boy", "child",
        "children", "kid", "kids", "baby", "family", "human", "adult", "male", "female",
        "face", "portrait", "selfie", "crowd", "group", "team", "meeting", "panel",
        "speaker", "speaks", "audience", "conference", "event", "ceremony", "visit",
        "president", "mayor", "minister", "ceo", "student", "students", "worker",
        "workers", "santa", "claus", "logo", "brand", "trademark",
    }
)  # fmt: skip
MIN_TAGS = 3
_TOKEN = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset({"the", "and", "for", "with", "from", "into", "that", "this"})


def tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS}


def relevance(candidate_text: str, phrases: Sequence[str]) -> float:
    """Best share (0-100) of any phrase's tokens found in the candidate's text."""
    have = tokens(candidate_text)
    shares = [len(want & have) / len(want) for p in phrases if (want := tokens(p))]
    return round(100 * max(shares, default=0.0), 1)


class OpenverseClient:
    def __init__(
        self,
        http: httpx.Client,
        *,
        page_size: int = DEFAULT_PAGE_SIZE,
        resolver: Resolver = resolve_host,
    ) -> None:
        self._http = http
        self._page_size = page_size
        self._resolver = resolver

    def search(self, phrases: Sequence[str]) -> list[PhotoCandidate]:
        """Candidates for the first few phrases, de-duplicated, most relevant first."""
        found: dict[str, PhotoCandidate] = {}
        for phrase in phrases[:MAX_PHRASES_SEARCHED]:
            response = safe_get(
                self._http,
                SEARCH_URL,
                allowed_hosts=ALLOWED_HOSTS,
                params={
                    "q": phrase,
                    "license": ",".join(sorted(ALLOWED_LICENSES)),
                    "category": "photograph",
                    "mature": "false",
                    "page_size": self._page_size,
                },
                resolver=self._resolver,
            )
            for raw in json.loads(response.content).get("results", []):
                candidate = _to_candidate(raw, phrases)
                if candidate is not None:
                    found.setdefault(candidate.asset_id, candidate)
        return sorted(found.values(), key=lambda c: c.relevance_score, reverse=True)


def _to_candidate(raw: dict[str, Any], phrases: Sequence[str]) -> PhotoCandidate | None:
    license_code = str(raw.get("license") or "").lower()
    if license_code not in ALLOWED_LICENSES or raw.get("mature"):
        return None
    if not (raw.get("id") and raw.get("url") and raw.get("foreign_landing_url")):
        return None
    width, height = raw.get("width"), raw.get("height")
    if isinstance(width, int) and width < MIN_WIDTH:
        return None
    tag_names = [str(t.get("name", "")) for t in raw.get("tags") or [] if isinstance(t, dict)]
    text = f"{raw.get('title') or ''} {' '.join(tag_names)}"
    if len(tag_names) < MIN_TAGS or tokens(text) & EXCLUDED_TERMS:
        return None
    return PhotoCandidate(
        asset_id=str(raw["id"]),
        image_url=str(raw["url"]),
        landing_url=str(raw["foreign_landing_url"]),
        license_code="cc0" if license_code == "cc0" else "pdm",
        title=raw.get("title"),
        creator_name=raw.get("creator"),
        attribution_text=raw.get("attribution"),
        width=width if isinstance(width, int) else None,
        height=height if isinstance(height, int) else None,
        relevance_score=relevance(text, phrases),
    )
