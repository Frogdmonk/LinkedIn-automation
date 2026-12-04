"""Untrusted RSS 2.0 / Atom parsing (D-012).

Feed XML comes from third parties, so it is parsed with `defusedxml`, which rejects entity
expansion and external entities. Summaries are reduced to plain text and truncated.
"""

import html
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET

from app.core.exceptions import FetchError

ATOM = "{http://www.w3.org/2005/Atom}"
MAX_SUMMARY_CHARS = 2_000
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class FeedEntry:
    title: str
    link: str
    summary: str
    published: datetime | None
    element: Element  # for format-specific fields (e.g. arXiv categories)


def plain_text(markup: str | None, limit: int = MAX_SUMMARY_CHARS) -> str:
    """Strip tags and entities, collapse whitespace, truncate."""
    if not markup:
        return ""
    text = _SPACE.sub(" ", html.unescape(_TAG.sub(" ", markup))).strip()
    return text[:limit]


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _text(element: Element, path: str) -> str | None:
    found = element.find(path)
    return found.text if found is not None and found.text else None


def parse_feed(content: bytes) -> list[FeedEntry]:
    """Parse RSS 2.0 or Atom into entries. Entries without a link are skipped."""
    try:
        root = SafeET.fromstring(content)
    except SafeET.ParseError as exc:
        raise FetchError(f"Feed is not well-formed XML: {exc}") from None
    except ValueError as exc:  # defusedxml raises DTDForbidden/EntitiesForbidden (ValueErrors)
        raise FetchError(f"Feed rejected by safe XML parser: {type(exc).__name__}") from None

    if root.tag == f"{ATOM}feed":
        return [entry for item in root.iter(f"{ATOM}entry") if (entry := _atom_entry(item))]
    return [entry for item in root.iter("item") if (entry := _rss_entry(item))]


def _rss_entry(item: Element) -> FeedEntry | None:
    link = (_text(item, "link") or "").strip()
    if not link:
        return None
    return FeedEntry(
        title=plain_text(_text(item, "title"), 300),
        link=link,
        summary=plain_text(_text(item, "description")),
        published=_parse_date(_text(item, "pubDate")),
        element=item,
    )


def _atom_entry(item: Element) -> FeedEntry | None:
    links = item.findall(f"{ATOM}link")
    preferred = next((lk for lk in links if lk.get("rel", "alternate") == "alternate"), None)
    link = (preferred.get("href") if preferred is not None else None) or _text(item, f"{ATOM}id")
    if not link:
        return None
    return FeedEntry(
        title=plain_text(_text(item, f"{ATOM}title"), 300),
        link=link.strip(),
        summary=plain_text(_text(item, f"{ATOM}summary") or _text(item, f"{ATOM}content")),
        published=_parse_date(_text(item, f"{ATOM}published") or _text(item, f"{ATOM}updated")),
        element=item,
    )
