"""arXiv API: recent papers on LLMs and agents (D-012).

Terms of use: at most one request every 3 seconds over a single connection; metadata is
CC0; link to the abstract page and never host the PDFs. One request per run. The required
acknowledgement ("Thank you to arXiv for use of its open access interoperability.") is
shown in the dashboard footer.
"""

import re

from pydantic import JsonValue

from app.core.http import safe_get
from app.research.feeds import ATOM, parse_feed
from app.research.ingestion import FetchContext
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    ResearchSourceIn,
    RetrievalStatus,
    SourceType,
)

QUERY_URL = "https://export.arxiv.org/api/query"
ALLOWED_HOSTS = frozenset({"export.arxiv.org"})
ARXIV = "{http://arxiv.org/schemas/atom}"
CATEGORIES = "(cat:cs.AI OR cat:cs.CL OR cat:cs.LG OR cat:cs.MA)"
SEARCH_QUERY = (
    f"{CATEGORIES} AND "
    '(abs:agent OR abs:agentic OR abs:"language model" OR abs:"retrieval augmented")'
)
_VERSION_SUFFIX = re.compile(r"v\d+$")


class ArxivProvider:
    name = "arxiv"

    def __init__(self, search: str | None = None) -> None:
        """`search`: a reviewer's topic phrase, kept within the AI categories (D-023)."""
        self._query = (
            f'{CATEGORIES} AND all:"{search.replace(chr(34), " ").strip()}"'
            if search
            else SEARCH_QUERY
        )

    def fetch(self, context: FetchContext) -> list[ResearchSourceIn]:
        response = safe_get(
            context.http,
            QUERY_URL,
            allowed_hosts=ALLOWED_HOSTS,
            params={
                "search_query": self._query,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": context.limit,
            },
            resolver=context.resolver,
        )
        sources = []
        for entry in parse_feed(response.content):
            if entry.published is not None and entry.published < context.since:
                continue
            abstract_url = _VERSION_SUFFIX.sub("", entry.link.replace("http://", "https://", 1))
            authors: list[JsonValue] = [
                name.text
                for author in entry.element.findall(f"{ATOM}author")
                if (name := author.find(f"{ATOM}name")) is not None and name.text
            ]
            primary = entry.element.find(f"{ARXIV}primary_category")
            sources.append(
                ResearchSourceIn(
                    source_type=SourceType.PRIMARY,
                    source_url=abstract_url,
                    source_title=entry.title,
                    publisher="arXiv",
                    summary=entry.summary or None,
                    publication_date=entry.published,
                    collection_method=CollectionMethod.ARXIV_API,
                    permission_status=PermissionStatus.PUBLIC_LICENSE,  # metadata is CC0
                    retrieval_status=RetrievalStatus.RETRIEVED,
                    metadata={
                        "authors": authors[:10],
                        "primary_category": primary.get("term") if primary is not None else None,
                        "peer_reviewed": False,  # preprint
                    },
                )
            )
        return sources
