"""Hugging Face Hub: trending models (D-012). Plain HTTP, no `huggingface_hub` dependency.

The anonymous limit is 500 requests per 5 minutes; this provider makes one request. The
`sort=trendingScore` listing was verified live; it is not in the published OpenAPI spec.
"""

import json
from datetime import datetime
from typing import Any

from app.core.http import safe_get
from app.research.ingestion import FetchContext
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    ResearchSourceIn,
    RetrievalStatus,
    SourceType,
)

MODELS_URL = "https://huggingface.co/api/models"
ALLOWED_HOSTS = frozenset({"huggingface.co"})


class HuggingFaceProvider:
    name = "huggingface"

    def __init__(self, search: str | None = None) -> None:
        """`search`: a reviewer's topic (D-023); the Hub matches it against model IDs."""
        self._search = search

    def fetch(self, context: FetchContext) -> list[ResearchSourceIn]:
        params: dict[str, str | int] = {"sort": "trendingScore", "limit": context.limit}
        if self._search:
            params["search"] = self._search
        response = safe_get(
            context.http,
            MODELS_URL,
            allowed_hosts=ALLOWED_HOSTS,
            params=params,
            resolver=context.resolver,
        )
        return [
            _to_source(item)
            for item in json.loads(response.content)
            if isinstance(item, dict) and item.get("id") and not item.get("private")
        ]


def _to_source(item: dict[str, Any]) -> ResearchSourceIn:
    model_id = str(item["id"])
    raw_tags = item.get("tags")
    tags = [t for t in raw_tags if isinstance(t, str)] if isinstance(raw_tags, list) else []
    pipeline = item.get("pipeline_tag")
    created = str(item.get("createdAt") or "") or None
    return ResearchSourceIn(
        source_type=SourceType.PRIMARY,
        source_url=f"https://huggingface.co/{model_id}",
        source_title=model_id,
        publisher="Hugging Face",
        summary=f"{pipeline or 'model'}; tags: {', '.join(tags[:15])}",
        publication_date=datetime.fromisoformat(created) if created else None,
        collection_method=CollectionMethod.HUGGINGFACE_API,
        permission_status=PermissionStatus.PUBLIC_METADATA,
        retrieval_status=RetrievalStatus.RETRIEVED,
        metadata={
            "likes": item.get("likes"),
            "downloads": item.get("downloads"),
            "trending_score": item.get("trendingScore"),
            "pipeline_tag": pipeline,
            "library": item.get("library_name"),
        },
    )
