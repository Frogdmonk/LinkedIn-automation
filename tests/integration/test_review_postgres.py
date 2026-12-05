"""Review actions against real Postgres (T8.10, migration 0008).

Actions run in a throwaway schema that is rolled back: approvals and audit events are
append-only by design, so they could never be cleaned up from the real schema. The real
`ReviewRepository` sends its exact RPC payloads through `PsycopgRpc`, which calls the SQL
functions with the same named arguments PostgREST would.

Reads run against the real schema on a far-future post that is removed afterwards (reads
create no approvals or events).
"""

import json
import secrets
from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from postgrest.exceptions import APIError
from psycopg import sql

from app.core.config import Feature, load_settings
from app.core.exceptions import ReviewConflictError
from app.core.hashing import content_hash
from app.database.client import connect_postgres, create_supabase_client
from app.database.repositories.review import ReviewRepository
from app.schemas.generation import ContentFormat, ImageChoice, ScheduledSlot, render_post_text
from app.schemas.post import PostStatus
from app.schemas.review import ImageView, PostReview, PostVersionView
from app.services.approval_service import ApprovalService, PostEdit
from tests.support.db import throwaway_schema

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE] or _settings.supabase_db_url is None:
    pytest.skip("database not configured", allow_module_level=True)
DSN = _settings.supabase_db_url.get_secret_value()
REVIEWER = "reviewer@example.com"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350"/>'
TEXT = {"hook": "Hook", "body": "Body", "takeaway": "Takeaway", "cta": "Why?"}
TAGS = ["AIEngineering", "LLM", "AgenticAI"]


class _Result:
    def __init__(self, data: Any) -> None:
        self.data = data


class _Call:
    def __init__(self, conn: psycopg.Connection, function: str, params: dict[str, Any]) -> None:
        self._conn, self._function, self._params = conn, function, params

    def execute(self) -> _Result:
        arguments = sql.SQL(", ").join(
            sql.SQL("{} => {}").format(sql.Identifier(name), sql.Placeholder(name))
            for name in self._params
        )
        query = sql.SQL("select {}({})").format(sql.Identifier(self._function), arguments)
        values = {k: json.dumps(v) if isinstance(v, dict) else v for k, v in self._params.items()}
        try:
            with self._conn.transaction():
                row = self._conn.execute(query, values).fetchone()
        except psycopg.Error as exc:
            diag = exc.diag
            raise APIError({"code": diag.sqlstate, "message": diag.message_primary}) from None
        return (
            _Result(str(row[0]) if isinstance(row[0], UUID) else row[0]) if row else _Result(None)
        )


class PsycopgRpc:
    """Just enough of the Supabase client for `ReviewRepository`'s actions."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def rpc(self, function: str, params: dict[str, Any]) -> _Call:
        return _Call(self._conn, function, params)


@pytest.fixture(scope="module")
def conn() -> Generator[psycopg.Connection]:
    with throwaway_schema(DSN) as connection:
        yield connection


def seed_post(conn: psycopg.Connection) -> UUID:
    """A pending_review post with version 1 and a generated image, via migration 0007."""
    brief_id = conn.execute(
        "insert into daily_briefs (generation_date, scheduled_slot) values (%s, 'morning') "
        "returning id",
        (date(2100, 1, 1) + timedelta(days=secrets.randbelow(10_000)),),
    ).fetchone()
    assert brief_id is not None
    draft = {
        "brief_id": str(brief_id[0]),
        "thread_id": f"test-{uuid4()}",
        "topic": "Runtime guards",
        "content_format": "engineering_opinion",
        "research_summary": {},
        "source_ids": [],
        "image": {"provider": "generated", "license_code": "original", "svg_markup": SVG},
        **TEXT,
        "hashtags": TAGS,
        "content_hash": content_hash(render_post_text(**TEXT, hashtags=TAGS)),
        "quality_score": 84,
        "originality_score": 99,
        "quality_breakdown": {},
    }
    row = conn.execute("select save_generated_draft(%s)", (json.dumps(draft),)).fetchone()
    assert row is not None
    return UUID(str(row[0]))


def load(conn: psycopg.Connection, post_id: UUID) -> PostReview:
    """The reviewer's snapshot, read with plain SQL (reads go through PostgREST in prod)."""
    post = conn.execute(
        "select status, current_version, image_id, scheduled_for from generated_posts "
        "where id = %s",
        (post_id,),
    ).fetchone()
    assert post is not None
    status, version, image_id, scheduled_for = post
    v = conn.execute(
        "select hook, body, takeaway, cta, hashtags, content_hash, edited_by, created_at "
        "from post_versions where post_id = %s and version = %s",
        (post_id, version),
    ).fetchone()
    assert v is not None
    approval = conn.execute(
        "select id, approved_version, content_hash, image_id, approved_by, approved_at "
        "from approvals where post_id = %s and revoked_at is null",
        (post_id,),
    ).fetchone()
    return PostReview(
        post_id=post_id,
        generation_date=date(2100, 1, 1),
        slot=ScheduledSlot.MORNING,
        topic="Runtime guards",
        content_format=ContentFormat.ENGINEERING_OPINION,
        research_summary={},
        status=PostStatus(status),
        quality_score=84,
        originality_score=99,
        quality_breakdown={},
        hook_type=None,
        structure=None,
        scheduled_for=scheduled_for,
        version=PostVersionView(
            version=version,
            hook=v[0],
            body=v[1],
            takeaway=v[2],
            cta=v[3],
            hashtags=v[4],
            content_hash=v[5],
            edited_by=v[6],
            created_at=v[7],
        ),
        image=ImageView(
            id=image_id,
            provider="generated",
            license_code="original",
            image_url=None,
            landing_url=None,
            creator_name=None,
            attribution_text=None,
            svg_markup=SVG,
            width=None,
            height=None,
        ),
        sources=[],
        approval=(
            None
            if approval is None
            else {
                "id": approval[0],
                "approved_version": approval[1],
                "content_hash": approval[2],
                "image_id": approval[3],
                "approved_by": approval[4],
                "approved_at": approval[5],
            }
        ),
    )


def events(conn: psycopg.Connection, post_id: UUID) -> list[str]:
    rows = conn.execute(
        "select event from post_events where post_id = %s order by id", (post_id,)
    ).fetchall()
    return [r[0] for r in rows]


@pytest.fixture
def service(conn: psycopg.Connection) -> ApprovalService:
    repository = ReviewRepository(PsycopgRpc(conn))
    return ApprovalService(repository, frozenset({REVIEWER}))


def test_edit_after_approval_requires_reapproval(
    conn: psycopg.Connection, service: ApprovalService
) -> None:
    post_id = seed_post(conn)
    first = load(conn, post_id)
    service.approve(REVIEWER, first)
    approved = load(conn, post_id)
    assert approved.status is PostStatus.APPROVED
    assert approved.approval_matches

    edit = PostEdit(
        hook="Sharper hook", body="Body", takeaway="Takeaway", cta="Why?", hashtags=TAGS
    )
    assert service.edit(REVIEWER, approved, edit) == 2
    edited = load(conn, post_id)
    assert (edited.status, edited.approval, edited.version.edited_by) == (
        PostStatus.PENDING_REVIEW,
        None,
        REVIEWER,
    )
    assert edited.version.content_hash == content_hash(edit.rendered_text())

    with pytest.raises(ReviewConflictError):  # the stale version-1 screen
        service.approve(REVIEWER, first)
    service.approve(REVIEWER, edited)
    assert load(conn, post_id).approval_matches
    assert events(conn, post_id) == ["approved", "edited", "approved"]


def test_stale_screens_cannot_overwrite(conn: psycopg.Connection, service: ApprovalService) -> None:
    post_id = seed_post(conn)
    screen = load(conn, post_id)
    edit = PostEdit(hook="New", body="Body", takeaway="Takeaway", cta="Why?", hashtags=TAGS)
    service.edit(REVIEWER, screen, edit)
    with pytest.raises(ReviewConflictError):  # same status, but version 1 is gone
        service.edit(REVIEWER, screen, edit)
    with pytest.raises(ReviewConflictError, match="does not exist"):
        service.reject(REVIEWER, screen.model_copy(update={"post_id": uuid4()}), "gone")


def test_schedule_reject_and_image_change(
    conn: psycopg.Connection, service: ApprovalService
) -> None:
    post_id = seed_post(conn)
    service.approve(REVIEWER, load(conn, post_id))
    when = datetime.now(UTC) + timedelta(days=1)
    service.schedule(REVIEWER, load(conn, post_id), when)
    scheduled = load(conn, post_id)
    assert scheduled.status is PostStatus.SCHEDULED
    assert scheduled.scheduled_for is not None

    photo = ImageChoice(
        provider="openverse",
        license_code="cc0",
        asset_id=f"asset-{uuid4()}",
        image_url="https://img.example/a.jpg",
        landing_url="https://openverse.org/a",
        relevance_score=70,
    )
    image_id = service.change_image(REVIEWER, scheduled, photo)
    changed = load(conn, post_id)
    assert (changed.status, changed.approval, changed.scheduled_for) == (
        PostStatus.PENDING_REVIEW,
        None,
        None,
    )
    assert changed.image is not None
    ranks = conn.execute(
        "select image_id, rank from image_candidates where post_id = %s order by rank", (post_id,)
    ).fetchall()
    assert [r[1] for r in ranks] == [1, 2]
    assert ranks[1][0] == image_id

    service.reject(REVIEWER, load(conn, post_id), "Off-topic")
    assert load(conn, post_id).status is PostStatus.REJECTED
    assert events(conn, post_id) == ["approved", "scheduled", "image_changed", "rejected"]


def test_audit_events_are_append_only(conn: psycopg.Connection, service: ApprovalService) -> None:
    post_id = seed_post(conn)
    service.reject(REVIEWER, load(conn, post_id), "No")
    with pytest.raises(psycopg.Error, match="append-only"), conn.transaction():
        conn.execute("update post_events set actor = 'x' where post_id = %s", (post_id,))
    with pytest.raises(psycopg.Error, match="append-only"), conn.transaction():
        conn.execute("delete from post_events where post_id = %s", (post_id,))


# ---------------------------------------------------------------- reads (real schema)
@pytest.fixture
def stored_post() -> Generator[tuple[UUID, date]]:
    day = date(2099, 1, 1) + timedelta(days=secrets.randbelow(3_000))
    with connect_postgres(DSN, autocommit=True) as c:
        source = c.execute(
            "insert into research_sources (source_type, source_url, canonical_url, "
            "source_title, collection_method, permission_status, retrieval_status) values "
            "('primary', %s, %s, 'A source', 'rss', 'public_metadata', 'retrieved') "
            "returning id",
            (f"https://example.com/review/{uuid4()}",) * 2,
        ).fetchone()
        assert source is not None
        post_id = seed_post_public(c, day, UUID(str(source[0])))
    try:
        yield post_id, day
    finally:
        with connect_postgres(DSN, autocommit=True) as c:
            row = c.execute(
                "delete from generated_posts where id = %s returning image_id, brief_id",
                (post_id,),
            ).fetchone()
            assert row is not None
            c.execute("delete from images where id = %s", (row[0],))
            c.execute("delete from daily_briefs where id = %s", (row[1],))
            c.execute("delete from research_sources where id = %s", (source[0],))


def seed_post_public(c: psycopg.Connection, day: date, source_id: UUID) -> UUID:
    brief = c.execute(
        "insert into daily_briefs (generation_date, scheduled_slot) values (%s, 'evening') "
        "returning id",
        (day,),
    ).fetchone()
    assert brief is not None
    draft = {
        "brief_id": str(brief[0]),
        "thread_id": f"test-{uuid4()}",
        "topic": "Runtime guards",
        "content_format": "engineering_opinion",
        "research_summary": {"rationale": "why"},
        "source_ids": [str(source_id)],
        "image": {"provider": "generated", "license_code": "original", "svg_markup": SVG},
        **TEXT,
        "hashtags": TAGS,
        "content_hash": content_hash(render_post_text(**TEXT, hashtags=TAGS)),
        "quality_score": 84,
        "originality_score": 99,
        "quality_breakdown": {"originality": 16},
    }
    row = c.execute("select save_generated_draft(%s)", (json.dumps(draft),)).fetchone()
    assert row is not None
    return UUID(str(row[0]))


def test_reads_one_post_with_its_relations(stored_post: tuple[UUID, date]) -> None:
    post_id, day = stored_post
    repository = ReviewRepository(create_supabase_client(_settings))
    (post,) = repository.posts_for_date(day)
    assert post == repository.post(post_id)
    assert (post.slot, post.status, post.topic) == (
        ScheduledSlot.EVENING,
        PostStatus.PENDING_REVIEW,
        "Runtime guards",
    )
    assert post.version.rendered_text() == render_post_text(**TEXT, hashtags=TAGS)
    assert [s.title for s in post.sources] == ["A source"]
    assert post.research_summary == {"rationale": "why"}
    assert post.image is not None
    assert post.image.svg_markup == SVG
    assert post.approval is None
    assert repository.post(uuid4()) is None

    (candidate,) = repository.candidates(post_id)
    assert (candidate.rank, candidate.image.id) == (1, post.image.id)
    page, total = repository.history(
        statuses=[PostStatus.PENDING_REVIEW], since=day, until=day, limit=5
    )
    assert total == 1
    assert [p.post_id for p in page] == [post_id]
    assert repository.status_counts()[PostStatus.PENDING_REVIEW] >= 1
    by_format, count = repository.history(
        formats=[ContentFormat.ENGINEERING_OPINION], since=day, until=day
    )
    assert (count, [p.post_id for p in by_format]) == (1, [post_id])
    assert repository.history(formats=[ContentFormat.RESEARCH_SUMMARY], until=day)[1] >= 0
    newest, everything = repository.history(limit=1)  # no filters: still one page
    assert len(newest) == 1 <= everything
