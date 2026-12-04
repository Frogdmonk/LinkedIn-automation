"""Phase 5 against real Postgres: checkpoint persistence, cross-process resume (D-007),
slot claiming and the execution ledger. Everything is created in throwaway schemas or
with unique keys, and cleaned up. Skipped when the database is not configured."""

import secrets
from collections.abc import Generator
from datetime import date
from uuid import UUID, uuid4

import pytest
from psycopg import sql
from supabase import Client

from app.core.config import Feature, load_settings
from app.database.client import connect_postgres, create_supabase_client
from app.database.repositories.generation import (
    GenerationRepository,
    RunStatus,
    WorkflowRunRepository,
)
from app.graph.checkpoint import open_checkpointer, setup_checkpointer
from app.schemas.generation import ApprovalDecision, BriefStatus, ScheduledSlot
from tests.support.graph_fakes import RUN, Fakes, workflow

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE] or _settings.supabase_db_url is None:
    pytest.skip("database not configured", allow_module_level=True)
DSN = _settings.supabase_db_url.get_secret_value()


@pytest.fixture
def schema() -> Generator[str]:
    """A throwaway schema holding its own LangGraph checkpoint tables."""
    name = f"test_lg_{secrets.token_hex(5)}"
    with connect_postgres(DSN, autocommit=True) as conn:
        conn.execute(sql.SQL("create schema {}").format(sql.Identifier(name)))
    try:
        setup_checkpointer(DSN, schema=name)
        yield name
    finally:
        with connect_postgres(DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(name)))


def test_paused_run_resumes_from_another_process(schema: str) -> None:
    fakes = Fakes()
    with open_checkpointer(DSN, schema=schema) as saver:  # "GitHub Actions job"
        assert workflow(fakes, checkpointer=saver).start(RUN).status == "awaiting_approval"

    decision = ApprovalDecision(approved=True, decided_by="me@example.com", approval_id=uuid4())
    with open_checkpointer(DSN, schema=schema) as saver:  # "dashboard", new connection
        resumed = workflow(fakes, checkpointer=saver)
        outcome = resumed.resume(RUN.thread_id, decision)
        assert outcome.status == "published"
        assert fakes.calls["publish"] == 1
        assert fakes.calls["write"] == 1  # nothing regenerated on resume

        resumed.reset(RUN.thread_id)
        assert resumed.outcome(RUN.thread_id).status == "incomplete"  # thread gone


def test_checkpoint_tables_have_rls(schema: str) -> None:
    with connect_postgres(DSN, autocommit=True) as conn:
        rows = conn.execute(
            "select c.relname, c.relrowsecurity from pg_class c join pg_namespace n "
            "on n.oid = c.relnamespace where n.nspname = %s and c.relkind = 'r'",
            (schema,),
        ).fetchall()
    assert rows
    assert all(rls for _, rls in rows)


@pytest.fixture
def client() -> Client:
    return create_supabase_client(_settings)


def far_future_day() -> date:
    return date(2099, 1 + secrets.randbelow(12), 1 + secrets.randbelow(28))


def test_slot_claim_lifecycle(client: Client) -> None:
    """A slot can only be claimed by an execution that already has a ledger row (FK),
    which is exactly the runner's order: ledger.start(), then claim_slot()."""
    repo, runs = GenerationRepository(client), WorkflowRunRepository(client)
    day = far_future_day()
    executions: list[UUID] = []

    def execution() -> UUID:
        execution_id = uuid4()
        runs.start(execution_id, "integration_test", day)
        executions.append(execution_id)
        return execution_id

    try:
        first = repo.claim_slot(day, ScheduledSlot.MORNING, execution())
        assert (first.claimed, first.retry, first.status) == (True, False, BriefStatus.CLAIMED)

        again = repo.claim_slot(day, ScheduledSlot.MORNING, execution())
        assert (again.claimed, again.brief_id) == (False, first.brief_id)

        evening = repo.claim_slot(day, ScheduledSlot.EVENING, execution())
        assert evening.claimed
        assert evening.brief_id != first.brief_id  # slots are independent

        repo.set_brief_status(first.brief_id, BriefStatus.FAILED)
        retry = repo.claim_slot(day, ScheduledSlot.MORNING, execution())
        assert (retry.claimed, retry.retry, retry.brief_id) == (True, True, first.brief_id)

        # As the DraftStore will: record the topic before completion (CHECK constraint).
        client.table("daily_briefs").update({"topic": "Agent evals"}).eq(
            "id", str(first.brief_id)
        ).execute()
        repo.set_brief_status(first.brief_id, BriefStatus.COMPLETED)
        done = repo.claim_slot(day, ScheduledSlot.MORNING, execution())
        assert (done.claimed, done.status) == (False, BriefStatus.COMPLETED)
        assert repo.slot_topic(day, ScheduledSlot.MORNING) == "Agent evals"
        assert "Agent evals" in repo.recent_topics(day)
        assert isinstance(repo.recent_topics(date(2099, 1, 1)), list)
    finally:
        client.table("daily_briefs").delete().eq("generation_date", day.isoformat()).execute()
        for execution_id in executions:
            client.table("workflow_runs").delete().eq("id", str(execution_id)).execute()


def test_run_ledger_and_dead_letters(client: Client) -> None:
    runs = WorkflowRunRepository(client)
    execution_id = uuid4()
    try:
        runs.start(execution_id, "integration_test", far_future_day(), ScheduledSlot.EVENING)
        runs.dead_letter(execution_id, "integration_test", {"thread_id": "t"}, "boom" * 400)
        runs.finish(
            execution_id, RunStatus.FAILED, stage="workflow_failed", failure_reason="x" * 5000
        )
        row = (
            client.table("workflow_runs").select("*").eq("id", str(execution_id)).execute().data[0]
        )
        assert (row["status"], row["stage"], row["input_tokens"]) == (
            "failed",
            "workflow_failed",
            0,
        )
        assert len(row["failure_reason"]) == 1000  # bounded
        assert row["completed_at"] is not None
        letters = (
            client.table("dead_letters")
            .select("error")
            .eq("execution_id", str(execution_id))
            .execute()
            .data
        )
        assert len(letters[0]["error"]) == 1000
    finally:
        client.table("dead_letters").delete().eq("execution_id", str(execution_id)).execute()
        client.table("workflow_runs").delete().eq("id", str(execution_id)).execute()


def test_finished_run_without_failure_has_no_reason(client: Client) -> None:
    runs = WorkflowRunRepository(client)
    execution_id = uuid4()
    try:
        runs.start(execution_id, "integration_test")
        runs.finish(execution_id, RunStatus.SKIPPED, stage="slot_already_completed")
        row = (
            client.table("workflow_runs")
            .select("status,failure_reason")
            .eq("id", str(execution_id))
            .execute()
            .data[0]
        )
        assert row == {"status": "skipped", "failure_reason": None}
    finally:
        client.table("workflow_runs").delete().eq("id", str(execution_id)).execute()


def test_top_sources_reads_real_research(client: Client) -> None:
    from datetime import UTC, datetime, timedelta

    from app.database.repositories.research import ResearchRepository

    sources = ResearchRepository(client).top_sources(
        datetime.now(UTC) - timedelta(days=30), limit=5
    )
    assert len(sources) <= 5
    scores = [s.research_score or 0 for s in sources]
    assert scores == sorted(scores, reverse=True)
