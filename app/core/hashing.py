"""Deterministic hashing and canonicalisation.

Used for research deduplication (plan.md §5, Agent 2) and approval integrity (plan.md §11).
All functions are pure.
"""

import hashlib
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_URL_IN_TEXT = re.compile(r"https?://\S+", re.IGNORECASE)
_WHITESPACE = re.compile(r"\s+")

# Query parameters that only track the click and never identify the resource.
_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "trk",
        "trackingid",
        "li_fat_id",
        "rcm",
        "ref_src",
    }
)
_DEFAULT_PORTS = {"http": 80, "https": 443}
_WWW_PREFIX = "www."


def content_hash(text: str) -> str:
    """SHA-256 of the exact text.

    Any edit, including whitespace, changes the hash. That is what approval invalidation
    relies on.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_text(text: str) -> str:
    """Fold a text to a comparison form.

    Applies Unicode NFKC, strips URLs, case-folds and collapses whitespace.
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _URL_IN_TEXT.sub(" ", normalized)
    normalized = normalized.casefold()
    return _WHITESPACE.sub(" ", normalized).strip()


def normalized_text_hash(text: str) -> str:
    """SHA-256 of `normalize_text(text)`; catches near-identical copies of the same post."""
    return content_hash(normalize_text(text))


def _is_tracking_param(name: str) -> bool:
    lowered = name.lower()
    return lowered in _TRACKING_PARAMS or lowered.startswith(_TRACKING_PARAM_PREFIXES)


def canonicalize_url(url: str) -> str:
    """Return a canonical form of an absolute http(s) URL for deduplication.

    The scheme and host are lowercased, a leading `www.` and the default port are dropped,
    the fragment and tracking parameters are removed, the remaining query parameters are
    sorted, and any trailing slash on the path is dropped.

    Raises:
        ValueError: if the URL is not an absolute http(s) URL or its port is invalid.
    """
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = parts.hostname
    if scheme not in _DEFAULT_PORTS or not host:
        raise ValueError(f"Not an absolute http(s) URL: {url!r}")

    host = host.removeprefix(_WWW_PREFIX)
    netloc = f"[{host}]" if ":" in host else host
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in URL: {url!r}") from exc
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"

    path = parts.path.rstrip("/") or "/"
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    query = urlencode(sorted((k, v) for k, v in query_pairs if not _is_tracking_param(k)))
    return urlunsplit((scheme, netloc, path, query, ""))
