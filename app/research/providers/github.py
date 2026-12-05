"""GitHub REST search: new AI repositories gaining stars (D-012).

Unauthenticated search allows 10 requests/min. One request is made per topic, so the
default 5 topics fit easily. A token, when configured, raises the limit to 30/min.
"""

import json
from datetime import datetime
from typing import Any

from pydantic import SecretStr

from app.core.http import safe_get
from app.research.ingestion import FetchContext
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    ResearchSourceIn,
    RetrievalStatus,
    SourceType,
)

SEARCH_URL = "https://api.github.com/search/repositories"
ALLOWED_HOSTS = frozenset({"api.github.com"})
DEFAULT_TOPICS = ("llm", "ai-agents", "agentic-ai", "rag", "mcp")
MIN_STARS = 20
MIN_STARS_FOR_SEARCH = 3  # a reviewer's niche topic: fewer stars in a one-week window
MAX_PER_PAGE = 100


class GitHubProvider:
    name = "github"

    def __init__(
        self,
        *,
        token: SecretStr | None = None,
        topics: tuple[str, ...] = DEFAULT_TOPICS,
        search: str | None = None,
    ) -> None:
        """`search`: free text (a reviewer's topic, D-023) instead of the default topics."""
        self._token = token
        self._topics = topics
        self._search = search

    def _queries(self, context: FetchContext) -> list[str]:
        created = f"created:>{context.since:%Y-%m-%d}"
        if self._search:
            terms = self._search.replace('"', " ")
            return [f"{terms} in:name,description,readme {created} stars:>={MIN_STARS_FOR_SEARCH}"]
        return [f"topic:{topic} {created} stars:>={MIN_STARS}" for topic in self._topics]

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token.get_secret_value()}"
        return headers

    def fetch(self, context: FetchContext) -> list[ResearchSourceIn]:
        sources: dict[str, ResearchSourceIn] = {}
        for query in self._queries(context):
            response = safe_get(
                context.http,
                SEARCH_URL,
                allowed_hosts=ALLOWED_HOSTS,
                params={
                    "q": query,
                    "sort": "stars",
                    "order": "desc",
                    "per_page": min(context.limit, MAX_PER_PAGE),
                },
                headers=self._headers(),
                resolver=context.resolver,
            )
            for item in json.loads(response.content).get("items", []):
                source = _to_source(item)
                sources.setdefault(source.source_url, source)
        return list(sources.values())


def _to_source(item: dict[str, Any]) -> ResearchSourceIn:
    created = str(item.get("created_at") or "") or None
    return ResearchSourceIn(
        source_type=SourceType.PRIMARY,
        source_url=str(item["html_url"]),
        source_title=str(item.get("full_name") or ""),
        publisher="GitHub",
        summary=str(item.get("description") or "")[:2000] or None,
        publication_date=datetime.fromisoformat(created) if created else None,
        collection_method=CollectionMethod.GITHUB_API,
        permission_status=PermissionStatus.PUBLIC_METADATA,
        retrieval_status=RetrievalStatus.RETRIEVED,
        metadata={
            "stars": item.get("stargazers_count"),
            "forks": item.get("forks_count"),
            "language": item.get("language"),
            "topics": item.get("topics") or [],
            "pushed_at": item.get("pushed_at"),
        },
    )
