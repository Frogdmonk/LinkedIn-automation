from typing import Any

import httpx
import pytest
from postgrest.exceptions import APIError

from app.core.exceptions import DatabaseUnavailableError, RepositoryError
from app.core.hashing import content_hash, normalized_text_hash
from app.database.repositories.base import MAX_PAGE_SIZE, execute, page_bounds
from app.database.repositories.research import InsertResult, dedupe_rows, post_row
from app.schemas.research import PostAccessMethod, ProvenanceStatus, ResearchPostIn

pytestmark = pytest.mark.unit


def make_post(content: str, url: str | None = None, platform_id: str | None = None) -> Any:
    return ResearchPostIn(
        content=content,
        source_url=url,
        platform_post_id=platform_id,
        access_method=PostAccessMethod.CSV_IMPORT,
        provenance_status=ProvenanceStatus.USER_PROVIDED,
    )


class TestPostRow:
    def test_derives_dedup_keys(self) -> None:
        row = post_row(make_post("Agents need evals", "https://www.example.com/p/?utm_source=x"))
        assert row["canonical_url"] == "https://example.com/p"
        assert row["content_hash"] == content_hash("Agents need evals")
        assert row["normalized_hash"] == normalized_text_hash("Agents need evals")
        assert row["reactions"] is None

    def test_no_url_means_no_canonical_url(self) -> None:
        assert post_row(make_post("text only"))["canonical_url"] is None


class TestDedupeRows:
    def test_drops_rows_sharing_any_unique_key(self) -> None:
        rows = [
            post_row(make_post("first post", "https://a.com/1", "p1")),
            post_row(make_post("FIRST   post")),  # same normalized text
            post_row(make_post("other", "https://a.com/1")),  # same URL
            post_row(make_post("third", platform_id="p1")),  # same platform id
            post_row(make_post("unique", "https://a.com/2", "p2")),
        ]
        kept = dedupe_rows(rows)
        assert [r["content"] for r in kept] == ["first post", "unique"]

    def test_none_keys_do_not_collide(self) -> None:
        rows = [post_row(make_post("alpha")), post_row(make_post("beta"))]
        assert len(dedupe_rows(rows)) == 2


def test_insert_result_counts_skips() -> None:
    assert InsertResult(submitted=5, inserted=3).skipped_duplicates == 2


@pytest.mark.parametrize(
    ("offset", "limit", "expected"),
    [(0, 50, (0, 49)), (-5, 10, (0, 9)), (20, 0, (20, 20)), (0, 10_000, (0, MAX_PAGE_SIZE - 1))],
)
def test_page_bounds_are_clamped(offset: int, limit: int, expected: tuple[int, int]) -> None:
    assert page_bounds(offset, limit) == expected


class _Raises:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def execute(self) -> Any:
        raise self._exc


class _Returns:
    def execute(self) -> Any:
        return "ok"


def test_execute_passes_through_success() -> None:
    assert execute(_Returns()) == "ok"


def test_api_error_drops_details() -> None:
    error = APIError(
        {"code": "23505", "message": "duplicate key", "details": "Key (content)=(SECRET ROW)"}
    )
    with pytest.raises(RepositoryError, match=r"\(23505\): duplicate key") as excinfo:
        execute(_Raises(error))
    assert "SECRET ROW" not in str(excinfo.value)


def test_network_error_becomes_unavailable() -> None:
    with pytest.raises(DatabaseUnavailableError, match="ConnectError"):
        execute(_Raises(httpx.ConnectError("boom")))


class _NoCallClient:
    """A client stand-in that fails if any request is attempted."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"unexpected client call: {name}")


def test_empty_inputs_make_no_requests() -> None:
    from app.database.repositories.creators import CreatorRepository
    from app.database.repositories.research import ResearchRepository

    client: Any = _NoCallClient()
    assert ResearchRepository(client).upsert_sources([]) == {}
    assert ResearchRepository(client).insert_new_posts([]).inserted == 0
    assert CreatorRepository(client).upsert_creators([]) == {}
    assert ResearchRepository(client).upsert_platform_posts([]) == 0
    assert ResearchRepository(client).source_texts([]) == {}


def test_supabase_client_requires_configuration() -> None:
    from app.core.config import Settings
    from app.core.exceptions import ConfigurationError
    from app.database.client import create_supabase_client

    with pytest.raises(ConfigurationError, match="SUPABASE_URL"):
        create_supabase_client(Settings(_env_file=None))


def test_platform_posts_require_platform_id() -> None:
    from app.database.repositories.research import ResearchRepository

    with pytest.raises(ValueError, match="platform_post_id"):
        ResearchRepository(_NoCallClient()).upsert_platform_posts([make_post("no id")])
