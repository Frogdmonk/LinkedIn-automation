"""Common ingestion interface (plan.md §5 Agent 2).

A new research source is added by implementing `ResearchProvider`. The pipeline
(`app/services/research_service.py`) never changes for a new provider.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx

from app.core.security import Resolver, resolve_host
from app.schemas.research import ResearchSourceIn


@dataclass(frozen=True, slots=True)
class FetchContext:
    http: httpx.Client
    now: datetime
    since: datetime
    limit: int  # maximum items per provider (or per feed/query, as each provider documents)
    resolver: Resolver = field(default=resolve_host)


class ResearchProvider(Protocol):
    @property
    def name(self) -> str: ...

    def fetch(self, context: FetchContext) -> list[ResearchSourceIn]: ...
