"""Shared request execution for repositories: one place for error translation."""

from typing import Any, Protocol

import httpx
from postgrest.exceptions import APIError

from app.core.exceptions import DatabaseUnavailableError, RepositoryError

MAX_PAGE_SIZE = 100


class _Executable(Protocol):
    def execute(self) -> Any: ...  # postgrest's untyped response (external boundary)


def execute(query: _Executable) -> Any:
    """Run a PostgREST query and translate failures into application errors.

    Only the PostgREST error code and primary message are kept. `details` can echo row
    values, so it is dropped.
    """
    try:
        return query.execute()
    except APIError as exc:
        raise RepositoryError(
            f"Supabase request failed ({exc.code}): {exc.message}", code=exc.code
        ) from None
    except httpx.HTTPError as exc:
        raise DatabaseUnavailableError(f"Supabase unreachable: {type(exc).__name__}") from None


def page_bounds(offset: int, limit: int) -> tuple[int, int]:
    """Clamp pagination to [1, MAX_PAGE_SIZE] and return inclusive range bounds."""
    start = max(offset, 0)
    size = max(1, min(limit, MAX_PAGE_SIZE))
    return start, start + size - 1
