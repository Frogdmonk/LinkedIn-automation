"""On-demand generation against real Postgres (D-023, migrations 0009-0010): two runs on
the same day, each saving its own post, with the live task events the dashboard shows.

A scripted LLM stands in for the providers. The run date is far in the future with its own
research source, and everything created is removed. Skipped without a database.
"""

import secrets
from collections.abc import Generator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Feature, load_settings
from app.database.client import connect_postgres, create_supabase_client
from app.database.repositories.generation import GenerationRepository, WorkflowRunRepository
from app.graph.checkpoint import open_checkpointer
from app.graph.workflow import GenerationWorkflow, TaskEvent
from app.services.content_service import build_generation_services
from app.services.generation_runner import run_on_demand
from tests.integration.test_generation_postgres import ScriptedGateway

SECOND_BODY = (
    "Most guardrails I see are bolted on at the end of a run, like a customs desk after the "
    "flight has landed. By then the expensive tool call has already happened and the only "
    "option left is to throw the whole transcript away.\n\n"
    "A better pattern is a running risk score that every step can read and raise. Cheap "
    "steps continue while it stays low, and a human is pulled in the moment it climbs. "
    "That keeps autonomy where it is safe and attention where it matters most."
)


class SecondDraftGateway(ScriptedGateway):
    """A different draft for the second run, so originality does not reject a copy."""

    def generate_structured(self, **kwargs: Any) -> BaseModel:
        output = super().generate_structured(**kwargs)
        if kwargs["task_name"] == "post_generation":
            return output.model_copy(
                update={"hook": "Guardrails at the end are too late.", "body": SECOND_BODY}
            )
        return output


pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE] or _settings.supabase_db_url is None:
    pytest.skip("database not configured", allow_module_level=True)
DSN = _settings.supabase_db_url.get_secret_value()
TOPIC = "Signal-based runtime guards"


@pytest.fixture
def run_date() -> Generator[date]:
    day = date(2099, 1, 1) + timedelta(days=secrets.randbelow(3_000))
    source_id = uuid4()
    url = f"https://example.com/on-demand/{source_id}"
    published = datetime.combine(day - timedelta(days=1), time.min, tzinfo=UTC)
    with connect_postgres(DSN, autocommit=True) as conn:
        conn.execute(
            "insert into research_sources (id, source_type, source_url, canonical_url, "
            "source_title, summary, publication_date, collection_method, permission_status, "
            "retrieval_status, research_score) values (%s, 'primary', %s, %s, "
            "'PrismGuard runtime signals', 'Signals, not verdicts.', %s, 'rss', "
            "'public_metadata', 'retrieved', 99)",
            (source_id, url, url, published),
        )
    yield day
    with connect_postgres(DSN, autocommit=True) as conn:
        briefs = conn.execute(
            "select id, execution_id from daily_briefs where generation_date = %s", (day,)
        ).fetchall()
        for brief_id, execution_id in briefs:
            row = conn.execute(
                "delete from generated_posts where brief_id = %s returning image_id", (brief_id,)
            ).fetchone()
            if row is not None and row[0] is not None:
                conn.execute("delete from images where id = %s", (row[0],))
            conn.execute("delete from daily_briefs where id = %s", (brief_id,))
            conn.execute("delete from workflow_runs where id = %s", (execution_id,))
            with open_checkpointer(DSN) as saver:
                saver.delete_thread(f"post-{day.isoformat()}-on_demand-{brief_id}")
        conn.execute("delete from research_sources where id = %s", (source_id,))


def test_two_on_demand_posts_on_one_day(run_date: date) -> None:
    client = create_supabase_client(_settings)
    briefs = GenerationRepository(client)
    post_ids: list[UUID] = []
    with open_checkpointer(DSN) as checkpointer:
        for gateway in (ScriptedGateway(), SecondDraftGateway()):
            events: list[TaskEvent] = []
            services = build_generation_services(_settings, client, gateway, httpx.Client())
            result = run_on_demand(
                TOPIC,
                run_date,
                uuid4(),
                briefs=briefs,
                ledger=WorkflowRunRepository(client),
                workflow=GenerationWorkflow(services, checkpointer),
                on_task=events.append,
            )
            assert result.outcome is not None
            assert result.outcome.status == "awaiting_approval", result.outcome.detail
            post_ids.append(UUID(str(result.outcome.post_id)))
            finished = [e.node for e in events if e.finished]
            assert finished[0] == "load_research_context"
            assert "save_draft" in finished
            evidence = next(e for e in events if e.finished and e.node == "load_research_context")
            assert len(evidence.result["research"]["sources"]) >= 1  # any-word fallback found it

    assert len(set(post_ids)) == 2
    with connect_postgres(DSN, autocommit=True) as conn:
        rows = conn.execute(
            "select b.scheduled_slot, b.requested_topic, b.topic, b.generation_status, r.status "
            "from daily_briefs b join workflow_runs r on r.id = b.execution_id "
            "where b.generation_date = %s",
            (run_date,),
        ).fetchall()
    assert rows == [("on_demand", TOPIC, TOPIC, "completed", "succeeded")] * 2
