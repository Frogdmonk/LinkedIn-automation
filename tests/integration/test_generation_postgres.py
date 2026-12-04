"""Phase 7 against real Postgres: a full slot run (`run_slot`) with a scripted LLM, the
atomic draft function (migration 0007), the diversity ledger and the originality reads.

The run uses a far-future date and its own research source, so it cannot touch real
slots, and everything it creates is deleted afterwards. Skipped when the database is not
configured. No LLM is called: `build_gateway` is replaced by a scripted gateway.
"""

import secrets
from collections.abc import Generator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel

from app.agents.content_generation import (
    BriefProposal,
    DraftProposal,
    FactProposal,
    TopicProposal,
)
from app.agents.post_judge import ClaimCheck, JudgeReport, RubricScores
from app.core.config import Feature, load_settings
from app.core.exceptions import LLMUnavailableError
from app.database.client import connect_postgres, create_supabase_client
from app.database.repositories.generation import GenerationRepository
from app.database.repositories.research import ResearchRepository
from app.graph.checkpoint import open_checkpointer
from app.schemas.content import HookStyle, Structure
from app.schemas.generation import ScheduledSlot
from app.services import content_service

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE] or _settings.supabase_db_url is None:
    pytest.skip("database not configured", allow_module_level=True)
DSN = _settings.supabase_db_url.get_secret_value()

PARAGRAPH = (
    "Runtime guards decide when an agent may call a tool. A single verdict at the end of a "
    "transcript sees the whole conversation at once, which is exactly when an early risk "
    "has already been acted on. Structured signals let each step carry its own warning."
)
BODY = f"{PARAGRAPH}\n\n{PARAGRAPH.replace('Runtime', 'Inline')}\n\nThe trade-off is design work."


class ScriptedGateway:
    def __init__(self) -> None:
        self.tasks: list[str] = []

    def generate_structured(self, **kwargs: Any) -> BaseModel:
        task = kwargs["task_name"]
        self.tasks.append(task)
        if task == "visual_plan":
            raise LLMUnavailableError("visual planning disabled in this test")
        outputs: dict[str, BaseModel] = {
            "topic_selection": TopicProposal(
                topic=f"Signal-based runtime guards {secrets.token_hex(3)}",
                angle="Signals beat single verdicts",
                rationale="Fewer false alarms in tool-using agents",
                source_indices=[0],
                opinion_only=False,
            ),
            "research_brief": BriefProposal(
                facts=[
                    FactProposal(statement="PrismGuard emits risk signals.", source_indices=[0])
                ],
                inferences=["Signals keep context across steps."],
                opinions=["Prefer signals to verdicts."],
            ),
            "post_generation": DraftProposal(
                hook="Is one final verdict enough to keep a tool-using agent safe?",
                body=BODY,
                takeaway="Guard each step with signals, not one verdict at the end.",
                cta="Where do your agents check risk today?",
                hashtags=["AIEngineering", "AgentSafety", "LLM"],
                fact_indices=[0],
                hook_type=HookStyle.QUESTION,
                structure=Structure.PROBLEM_SOLUTION,
            ),
            "post_review": JudgeReport(
                claims=[ClaimCheck(claim="PrismGuard emits risk signals.", support="F0")],
                scores=RubricScores(
                    technical_accuracy=18,
                    originality=16,
                    hook_quality=8,
                    readability=9,
                    practical_usefulness=8,
                    topic_relevance=10,
                    engagement_potential=4,
                ),
                issues=[],
            ),
        }
        return outputs[task]


@pytest.fixture
def run_date() -> date:
    return date(2099, 1, 1) + timedelta(days=secrets.randbelow(3_000))


@pytest.fixture
def research_source(run_date: date) -> Generator[UUID]:
    """A source only this run can see: published the day before the far-future run date."""
    source_id = uuid4()
    url = f"https://example.com/test/{source_id}"
    published = datetime.combine(run_date - timedelta(days=1), time.min, tzinfo=UTC)
    with connect_postgres(DSN, autocommit=True) as conn:
        conn.execute(
            "insert into research_sources (id, source_type, source_url, canonical_url, "
            "source_title, summary, publication_date, collection_method, permission_status, "
            "retrieval_status, research_score) values (%s, 'primary', %s, %s, %s, %s, %s, "
            "'rss', 'public_metadata', 'retrieved', 99)",
            (
                source_id,
                url,
                url,
                "PrismGuard runtime signals",
                "Signals, not verdicts.",
                published,
            ),
        )
    yield source_id
    with connect_postgres(DSN, autocommit=True) as conn:
        conn.execute("delete from research_sources where id = %s", (source_id,))


def _cleanup(run_date: date, execution_ids: list[UUID]) -> None:
    with connect_postgres(DSN, autocommit=True) as conn:
        briefs = conn.execute(
            "select id from daily_briefs where generation_date = %s", (run_date,)
        ).fetchall()
        for (brief_id,) in briefs:
            row = conn.execute(
                "delete from generated_posts where brief_id = %s returning image_id", (brief_id,)
            ).fetchone()
            if row is not None and row[0] is not None:
                conn.execute("delete from images where id = %s", (row[0],))
            conn.execute("delete from daily_briefs where id = %s", (brief_id,))
        for execution_id in execution_ids:
            conn.execute("delete from workflow_runs where id = %s", (execution_id,))
    with open_checkpointer(DSN) as saver:
        for slot in ScheduledSlot:
            saver.delete_thread(f"post-{run_date.isoformat()}-{slot.value}")


def test_slot_run_saves_one_complete_draft(
    run_date: date, research_source: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = ScriptedGateway()
    monkeypatch.setattr(content_service, "build_gateway", lambda *args, **kwargs: gateway)
    monkeypatch.setattr(content_service, "generation_date", lambda settings: run_date)
    executions: list[UUID] = []
    try:
        result = content_service.run_slot(ScheduledSlot.MORNING, _settings)
        executions.append(result.execution_id)
        assert result.outcome is not None
        assert result.outcome.status == "awaiting_approval", result.outcome.detail
        post_id = UUID(str(result.outcome.post_id))
        assert gateway.tasks == [
            "topic_selection",
            "research_brief",
            "post_generation",
            "post_review",
            "visual_plan",
        ]
        _assert_stored(post_id, research_source)

        client = create_supabase_client(_settings)
        repository = GenerationRepository(client)
        (entry,) = [
            e for e in repository.diversity_entries(run_date) if e.generation_date == run_date
        ]
        assert (entry.hook_type, entry.structure) == ("question", "problem_solution")
        assert entry.topic.startswith("Signal-based runtime guards")
        recent = repository.recent_post_texts(datetime.now(UTC) - timedelta(minutes=10))
        assert any(text.startswith("Is one final verdict enough") for text in recent)
        texts = ResearchRepository(client).source_texts([research_source])
        assert texts[research_source].startswith("PrismGuard runtime signals")

        brief_id = _brief_id(run_date)
        assert repository.save_draft({"brief_id": str(brief_id)}) == post_id  # idempotent

        again = content_service.run_slot(ScheduledSlot.MORNING, _settings)
        executions.append(again.execution_id)
        assert again.outcome is None
        assert again.skipped_reason == "slot already completed"
    finally:
        _cleanup(run_date, executions)


def _brief_id(run_date: date) -> UUID:
    with connect_postgres(DSN, autocommit=True) as conn:
        row = conn.execute(
            "select id from daily_briefs where generation_date = %s and scheduled_slot = 'morning'",
            (run_date,),
        ).fetchone()
    assert row is not None
    return UUID(str(row[0]))


def _assert_stored(post_id: UUID, source_id: UUID) -> None:
    with connect_postgres(DSN, autocommit=True) as conn:
        brief = conn.execute(
            "select b.generation_status, b.content_format, b.research_summary, p.status, "
            "p.quality_score, p.originality_score, i.provider, i.width, c.rank, v.hashtags "
            "from generated_posts p join daily_briefs b on b.id = p.brief_id "
            "join images i on i.id = p.image_id "
            "join image_candidates c on c.post_id = p.id and c.image_id = i.id "
            "join post_versions v on v.post_id = p.id and v.version = 1 where p.id = %s",
            (post_id,),
        ).fetchone()
        sources = conn.execute(
            "select research_source_id from brief_sources s join generated_posts p "
            "on p.brief_id = s.brief_id where p.id = %s",
            (post_id,),
        ).fetchall()
    assert brief is not None
    status, fmt, summary, post_status, quality, originality, provider, width, rank, tags = brief
    assert (status, post_status) == ("completed", "pending_review")
    assert fmt == "technical_explainer"
    assert summary["facts"][0]["statement"] == "PrismGuard emits risk signals."
    assert float(quality) >= 80
    assert float(originality) > 70
    assert (provider, width, rank) == ("generated", 1080, 1)
    assert tags == ["AIEngineering", "AgentSafety", "LLM"]
    assert [row[0] for row in sources] == [source_id]
