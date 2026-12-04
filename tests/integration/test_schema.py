"""Schema constraint tests against a real Postgres (Supabase).

Each test session creates a throwaway schema inside one transaction, applies every
migration into it, runs the checks using savepoints, and rolls the whole transaction back.
Postgres DDL is transactional, so nothing persists. Skipped when no database is configured
(e.g. in CI).
"""

import secrets
from collections.abc import Generator
from datetime import date

import psycopg
import pytest
from psycopg import errors

from app.core.config import Feature, load_settings
from app.database.client import connect_postgres
from app.database.migrator import discover_migrations

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE] or _settings.supabase_db_url is None:
    pytest.skip("database not configured", allow_module_level=True)


@pytest.fixture(scope="module")
def conn() -> Generator[psycopg.Connection]:
    assert _settings.supabase_db_url is not None
    connection = connect_postgres(_settings.supabase_db_url.get_secret_value())
    schema = f"test_{secrets.token_hex(6)}"
    try:
        connection.execute(f"create schema {schema}")
        connection.execute(f"set local search_path to {schema}, public, extensions")
        for migration in discover_migrations():
            connection.execute(migration.sql.encode("utf-8"))
        yield connection
    finally:
        connection.rollback()  # drops the schema and everything in it
        connection.close()


def violates(conn: psycopg.Connection, sql: str, params: tuple[object, ...] = ()) -> type:
    """Run `sql` in a savepoint and return the exception class it raised."""
    with pytest.raises(psycopg.Error) as excinfo, conn.transaction():
        conn.execute(sql.encode("utf-8"), params)
    return type(excinfo.value)


def insert_returning_id(conn: psycopg.Connection, sql: str, params: tuple[object, ...]) -> object:
    row = conn.execute(sql.encode("utf-8"), params).fetchone()
    assert row is not None
    return row[0]


POST_SQL = """
insert into research_posts (content, content_hash, normalized_hash, access_method,
                            provenance_status, reactions, metrics_observed_at)
values (%s, %s, %s, 'user_text', 'user_provided', %s, %s) returning id
"""


class TestResearchPosts:
    def test_null_metrics_are_allowed(self, conn: psycopg.Connection) -> None:
        insert_returning_id(conn, POST_SQL, ("post a", "h-a", "n-a", None, None))

    def test_duplicate_content_hash_is_rejected(self, conn: psycopg.Connection) -> None:
        insert_returning_id(conn, POST_SQL, ("post b", "h-b", "n-b", None, None))
        assert violates(conn, POST_SQL, ("post b2", "h-b", "n-b2", None, None)) is (
            errors.UniqueViolation
        )

    def test_duplicate_normalized_hash_is_rejected(self, conn: psycopg.Connection) -> None:
        insert_returning_id(conn, POST_SQL, ("post c", "h-c", "n-c", None, None))
        assert violates(conn, POST_SQL, ("Post  C", "h-c2", "n-c", None, None)) is (
            errors.UniqueViolation
        )

    def test_metrics_require_observation_time(self, conn: psycopg.Connection) -> None:
        assert violates(conn, POST_SQL, ("post d", "h-d", "n-d", 10, None)) is (
            errors.CheckViolation
        )

    def test_negative_metrics_are_rejected(self, conn: psycopg.Connection) -> None:
        assert violates(conn, POST_SQL, ("post e", "h-e", "n-e", -1, "2026-12-01")) is (
            errors.CheckViolation
        )

    def test_full_text_search_index_is_used(self, conn: psycopg.Connection) -> None:
        values = ("Agentic retrieval pipelines", "h-f", "n-f", None, None)
        insert_returning_id(conn, POST_SQL, values)
        row = conn.execute(
            b"select count(*) from research_posts "
            b"where fts @@ plainto_tsquery('english', 'retrieval')"
        ).fetchone()
        assert row is not None
        assert row[0] >= 1


def make_post(conn: psycopg.Connection, slot: str, day: date) -> object:
    brief_id = insert_returning_id(
        conn,
        "insert into daily_briefs (generation_date, scheduled_slot) values (%s, %s) returning id",
        (day, slot),
    )
    post_id = insert_returning_id(
        conn,
        "insert into generated_posts (brief_id, thread_id) values (%s, %s) returning id",
        (brief_id, f"post-{day}-{slot}"),
    )
    conn.execute(
        b"insert into post_versions (post_id, version, hook, body, content_hash) "
        b"values (%s, 1, 'hook', 'body text', 'hash-v1')",
        (post_id,),
    )
    return post_id


class TestGenerationIdempotency:
    def test_one_brief_per_slot_per_day(self, conn: psycopg.Connection) -> None:
        day = date(2026, 1, 1)
        make_post(conn, "morning", day)
        assert (
            violates(
                conn,
                "insert into daily_briefs (generation_date, scheduled_slot) values (%s, 'morning')",
                (day,),
            )
            is errors.UniqueViolation
        )

    def test_invalid_status_is_rejected(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "evening", date(2026, 1, 1))
        assert (
            violates(conn, "update generated_posts set status = 'live' where id = %s", (post_id,))
            is errors.CheckViolation
        )

    def test_scheduled_requires_time(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "morning", date(2026, 1, 2))
        assert (
            violates(
                conn, "update generated_posts set status = 'scheduled' where id = %s", (post_id,)
            )
            is errors.CheckViolation
        )


APPROVE_SQL = (
    "insert into approvals (post_id, approved_version, content_hash, approved_by) "
    "values (%s, 1, 'hash-v1', 'reviewer@example.com') returning id"
)


class TestApprovalsAuditTrail:
    def test_approval_must_reference_existing_version(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "morning", date(2026, 2, 1))
        assert (
            violates(
                conn,
                "insert into approvals (post_id, approved_version, content_hash, approved_by) "
                "values (%s, 2, 'x', 'r')",
                (post_id,),
            )
            is errors.ForeignKeyViolation
        )

    def test_only_one_active_approval(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "evening", date(2026, 2, 1))
        insert_returning_id(conn, APPROVE_SQL, (post_id,))
        assert violates(conn, APPROVE_SQL, (post_id,)) is errors.UniqueViolation

    def test_approvals_cannot_be_edited_or_deleted(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "morning", date(2026, 2, 2))
        approval_id = insert_returning_id(conn, APPROVE_SQL, (post_id,))
        assert (
            violates(
                conn, "update approvals set approved_by = 'mallory' where id = %s", (approval_id,)
            )
            is errors.RaiseException
        )
        assert violates(conn, "delete from approvals where id = %s", (approval_id,)) is (
            errors.RaiseException
        )

    def test_revocation_is_allowed_once_and_frees_the_slot(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "evening", date(2026, 2, 2))
        approval_id = insert_returning_id(conn, APPROVE_SQL, (post_id,))
        revoke = "update approvals set revoked_at = now(), revoke_reason = 'edited' where id = %s"
        conn.execute(revoke.encode("utf-8"), (approval_id,))
        assert violates(conn, revoke, (approval_id,)) is errors.RaiseException
        insert_returning_id(conn, APPROVE_SQL, (post_id,))  # re-approval after edit


PUBLISH_SQL = """
insert into publishing_logs (post_id, approval_id, idempotency_key, provider, status,
                             external_post_id, published_at)
values (%s, %s, %s, 'linkedin', %s, %s, %s)
"""


class TestPublishing:
    def test_success_requires_external_id(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "morning", date(2026, 3, 1))
        approval_id = insert_returning_id(conn, APPROVE_SQL, (post_id,))
        assert (
            violates(
                conn, PUBLISH_SQL, (post_id, approval_id, "k1", "succeeded", None, "2026-03-01")
            )
            is errors.CheckViolation
        )

    def test_post_can_succeed_only_once(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "evening", date(2026, 3, 1))
        approval_id = insert_returning_id(conn, APPROVE_SQL, (post_id,))
        conn.execute(
            PUBLISH_SQL.encode("utf-8"),
            (post_id, approval_id, "k2", "succeeded", "urn:li:share:1", "2026-03-01"),
        )
        assert (
            violates(
                conn,
                PUBLISH_SQL,
                (post_id, approval_id, "k3", "succeeded", "urn:li:share:2", "2026-03-01"),
            )
            is errors.UniqueViolation
        )

    def test_idempotency_key_is_unique(self, conn: psycopg.Connection) -> None:
        post_id = make_post(conn, "morning", date(2026, 3, 2))
        approval_id = insert_returning_id(conn, APPROVE_SQL, (post_id,))
        conn.execute(
            PUBLISH_SQL.encode("utf-8"), (post_id, approval_id, "k4", "failed", None, None)
        )
        assert violates(conn, PUBLISH_SQL, (post_id, approval_id, "k4", "started", None, None)) is (
            errors.UniqueViolation
        )


class TestImagesAndPatterns:
    def test_openverse_requires_cc0_or_pdm(self, conn: psycopg.Connection) -> None:
        assert (
            violates(
                conn,
                "insert into images (provider, asset_id, image_url, landing_url, license_code) "
                "values ('openverse', 'a1', 'https://x/i.jpg', 'https://x/p', 'by')",
            )
            is errors.CheckViolation
        )

    def test_generated_image_requires_svg(self, conn: psycopg.Connection) -> None:
        assert (
            violates(
                conn, "insert into images (provider, license_code) values ('generated', 'original')"
            )
            is errors.CheckViolation
        )

    def test_single_observation_is_not_a_pattern(self, conn: psycopg.Connection) -> None:
        assert (
            violates(
                conn,
                "insert into content_patterns (pattern_name, description, evidence_count, "
                "confidence_score) values ('p', 'd', 1, 0.5)",
            )
            is errors.CheckViolation
        )


def test_row_level_security_enabled_on_every_table(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        b"select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        b"where n.nspname = current_schema() and c.relkind = 'r' and not c.relrowsecurity"
    ).fetchall()
    assert rows == []
