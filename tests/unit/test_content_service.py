from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import ConfigurationError
from app.core.hashing import content_hash
from app.graph.services import GenerationServices
from app.schemas.generation import (
    ApprovalDecision,
    BriefFact,
    ContentFormat,
    ImageChoice,
    OriginalityResult,
    PostDraft,
    ResearchBrief,
    RunInfo,
    ScheduledSlot,
    TopicChoice,
    ValidationResult,
)
from app.services import content_service
from app.services.content_service import (
    RepositoryDraftStore,
    UnavailablePublisher,
    build_generation_services,
    draft_record,
    generation_date,
    run_slot,
)

pytestmark = pytest.mark.unit

SOURCE, EXTRA = uuid4(), uuid4()
RUN = RunInfo(
    execution_id=uuid4(),
    generation_date=date(2026, 12, 5),
    slot=ScheduledSlot.EVENING,
    brief_id=uuid4(),
)
TOPIC = TopicChoice(
    topic="Runtime guards",
    angle="Signals beat verdicts",
    content_format=ContentFormat.ENGINEERING_OPINION,
    rationale="Fewer false alarms",
    source_ids=[SOURCE],
)
BRIEF = ResearchBrief(
    topic="Runtime guards",
    angle="Signals beat verdicts",
    content_format=ContentFormat.ENGINEERING_OPINION,
    facts=[BriefFact(statement="PrismGuard emits signals.", source_ids=[SOURCE])],
    inferences=["i"],
    opinions=["o"],
    source_ids=[SOURCE],
)
DRAFT = PostDraft(
    hook="Hook",
    body="Body",
    takeaway="Takeaway",
    cta="Question?",
    hashtags=["A", "B", "C"],
    source_ids=[SOURCE, EXTRA],
    content_format=ContentFormat.ENGINEERING_OPINION,
    hook_type="contrarian",
    structure="problem_solution",
)
VALIDATION = ValidationResult(
    passed=True,
    quality_score=84.5,
    quality_breakdown={"originality": 15.0},
    factual_issues=[],
    quality_issues=[],
)
ORIGINALITY = OriginalityResult(passed=True, max_similarity=0.125)
IMAGE = ImageChoice(
    provider="generated", license_code="original", svg_markup="<svg/>", width=1080, height=1350
)


def test_draft_record_is_the_migration_payload() -> None:
    record = draft_record(RUN, TOPIC, BRIEF, DRAFT, VALIDATION, ORIGINALITY, IMAGE)
    assert record["brief_id"] == str(RUN.brief_id)
    assert record["thread_id"] == "post-2026-12-05-evening"
    assert record["source_ids"] == [str(SOURCE), str(EXTRA)]  # brief and draft, de-duplicated
    assert record["content_hash"] == content_hash(DRAFT.rendered_text())
    assert record["originality_score"] == 87.5
    assert record["quality_score"] == 84.5
    assert record["image"]["svg_markup"] == "<svg/>"
    summary = record["research_summary"]
    assert summary["facts"][0]["source_ids"] == [str(SOURCE)]
    assert summary["rationale"] == "Fewer false alarms"
    assert summary["prompt_version"].startswith("generation-")
    assert "topic" not in summary  # stored in its own column


def test_rendered_text_is_what_gets_hashed() -> None:
    assert DRAFT.rendered_text() == "Hook\n\nBody\n\nTakeaway\n\nQuestion?\n\n#A #B #C"


class FakeDraftWriter:
    def __init__(self) -> None:
        self.saved: list[dict[str, Any]] = []
        self.post_id = uuid4()

    def save_draft(self, draft: dict[str, Any]) -> UUID:
        self.saved.append(draft)
        return self.post_id


def test_draft_store_saves_one_record() -> None:
    writer = FakeDraftWriter()
    post_id = RepositoryDraftStore(writer).save(
        RUN, TOPIC, BRIEF, DRAFT, VALIDATION, ORIGINALITY, IMAGE
    )
    assert post_id == writer.post_id
    assert len(writer.saved) == 1


def test_publishing_is_unavailable_and_never_simulated() -> None:
    decision = ApprovalDecision(approved=True, decided_by="me", approval_id=uuid4())
    result = UnavailablePublisher().publish(uuid4(), decision)
    assert (result.status, result.external_post_id) == ("failed", None)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 12, 4, 2, 30, tzinfo=UTC), date(2026, 12, 4)),  # 08:00 IST
        (datetime(2026, 12, 4, 19, 0, tzinfo=UTC), date(2026, 12, 5)),  # 00:30 IST next day
    ],
)
def test_generation_date_is_the_ist_date(now: datetime, expected: date) -> None:
    assert generation_date(Settings(_env_file=None), now) == expected


def test_generation_date_defaults_to_now() -> None:
    assert isinstance(generation_date(Settings(_env_file=None)), date)


def test_services_are_wired_to_their_implementations() -> None:
    settings = Settings(_env_file=None)
    with httpx.Client() as http:
        services = build_generation_services(settings, object(), object(), http)
    assert isinstance(services, GenerationServices)
    assert type(services.publisher) is UnavailablePublisher
    assert services.images is not None


def test_run_slot_requires_a_database() -> None:
    with pytest.raises(ConfigurationError, match="database"):
        run_slot(ScheduledSlot.MORNING, Settings(_env_file=None))


def test_run_slot_requires_an_llm_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_x")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://postgres.abc:pw@host:5432/postgres")
    settings = Settings(_env_file=None)

    class NoCheckpointer:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(content_service, "create_supabase_client", lambda s: object())
    monkeypatch.setattr(content_service, "open_checkpointer", lambda dsn: NoCheckpointer())
    with pytest.raises(ConfigurationError, match="No LLM provider"):
        run_slot(ScheduledSlot.MORNING, settings)
