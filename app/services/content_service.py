"""Content service (T7.9): the composition root for a generation run, and the DraftStore.

`run_slot` runs one scheduled slot end to end:
1. It wires the real services into the workflow: the LLM agents, the deterministic
   validators, the image engine, and the repositories with their Postgres checkpoints.
2. It delegates to `run_generation_slot`, which claims `(date, slot)` atomically, resumes
   or skips duplicates, and never lets the evening run backfill a missed morning (plan.md
   §19).

The generation date is the date in `content_timezone` (IST by default): the 08:00 and
18:00 IST runs share one date.
"""

from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from supabase import Client

from app.agents.content_generation import BriefAgent, TopicAgent, WriterAgent
from app.agents.post_judge import PostJudge
from app.agents.visual_planner import VisualPlanner
from app.core.config import Settings
from app.core.exceptions import ConfigurationError
from app.core.hashing import content_hash
from app.core.http import create_http_client
from app.core.logging import execution_context
from app.database.client import create_supabase_client
from app.database.repositories.generation import GenerationRepository, WorkflowRunRepository
from app.database.repositories.patterns import PatternRepository
from app.database.repositories.research import ResearchRepository
from app.database.repositories.usage import UsageRepository
from app.graph.checkpoint import open_checkpointer
from app.graph.services import GenerationServices
from app.graph.workflow import GenerationWorkflow
from app.images.finder import DeterministicVisualFallback, VisualImageFinder
from app.images.image_validator import ImageValidator
from app.images.openverse import OpenverseClient
from app.llm.gateway import LLMGateway, build_gateway
from app.prompts.generation_prompts import GENERATION_PROMPT_VERSION
from app.schemas.generation import (
    ApprovalDecision,
    ImageChoice,
    OriginalityResult,
    PostDraft,
    PublishResult,
    ResearchBrief,
    RunInfo,
    ScheduledSlot,
    TopicChoice,
    ValidationResult,
)
from app.services.diversity import DiversityLedger
from app.services.generation_context import RepositoryContextLoader, RepositoryPatternSelector
from app.services.generation_runner import SlotRunResult, run_generation_slot
from app.services.originality import ShingleOriginalityChecker
from app.services.post_validation import PostValidationService

IMAGE_HTTP_TIMEOUT_SECONDS = 30.0


class DraftWriter(Protocol):
    def save_draft(self, draft: dict[str, Any]) -> UUID: ...


def draft_record(
    run: RunInfo,
    topic: TopicChoice,
    brief: ResearchBrief,
    draft: PostDraft,
    validation: ValidationResult,
    originality: OriginalityResult,
    image: ImageChoice,
) -> dict[str, Any]:
    """The `save_generated_draft` payload (migration 0007)."""
    summary = brief.model_dump(
        mode="json", include={"angle", "facts", "inferences", "opinions", "opinion_only"}
    )
    return {
        "brief_id": str(run.brief_id),
        "thread_id": run.thread_id,
        "topic": topic.topic,
        "content_format": brief.content_format.value,
        "research_summary": summary
        | {"rationale": topic.rationale, "prompt_version": GENERATION_PROMPT_VERSION},
        "source_ids": [str(i) for i in dict.fromkeys([*brief.source_ids, *draft.source_ids])],
        "image": image.model_dump(mode="json"),
        "hook": draft.hook,
        "body": draft.body,
        "takeaway": draft.takeaway,
        "cta": draft.cta,
        "hashtags": draft.hashtags,
        "content_hash": content_hash(draft.rendered_text()),
        "hook_type": draft.hook_type,
        "structure": draft.structure,
        "quality_score": validation.quality_score,
        "originality_score": round((1 - originality.max_similarity) * 100, 2),
        "quality_breakdown": validation.quality_breakdown,
    }


class RepositoryDraftStore:
    """Persists the draft in one transaction; a re-run returns the stored post (0007)."""

    def __init__(self, repository: DraftWriter) -> None:
        self._repository = repository

    def save(
        self,
        run: RunInfo,
        topic: TopicChoice,
        brief: ResearchBrief,
        draft: PostDraft,
        validation: ValidationResult,
        originality: OriginalityResult,
        image: ImageChoice,
    ) -> UUID:
        return self._repository.save_draft(
            draft_record(run, topic, brief, draft, validation, originality, image)
        )


class UnavailablePublisher:
    """LinkedIn publishing arrives in Phase 9 (T9.4). Until then, resuming an approved post
    records an explicit failure, never a simulated success (CLAUDE.md §4)."""

    def publish(self, post_id: UUID, decision: ApprovalDecision) -> PublishResult:
        del post_id, decision
        return PublishResult(status="failed", error="LinkedIn publishing is not available yet")


def build_generation_services(
    settings: Settings, client: Client, gateway: LLMGateway, http: httpx.Client
) -> GenerationServices:
    research = ResearchRepository(client)
    generation = GenerationRepository(client)
    ledger = DiversityLedger(generation, window_days=settings.content_diversity_days)
    image_validator = ImageValidator(http)
    return GenerationServices(
        context=RepositoryContextLoader(
            research, generation, avoid_days=settings.content_diversity_days
        ),
        topics=TopicAgent(gateway, ledger),
        briefs=BriefAgent(gateway),
        patterns=RepositoryPatternSelector(PatternRepository(client)),
        writer=WriterAgent(gateway, ledger),
        validator=PostValidationService(PostJudge(gateway), min_score=settings.quality_min_score),
        originality=ShingleOriginalityChecker(
            research,
            generation,
            max_similarity=settings.originality_max_similarity,
            recent_days=settings.originality_recent_days,
        ),
        images=VisualImageFinder(VisualPlanner(gateway), image_validator, OpenverseClient(http)),
        image_validator=image_validator,
        fallback_images=DeterministicVisualFallback(),
        drafts=RepositoryDraftStore(generation),
        publisher=UnavailablePublisher(),
    )


def generation_date(settings: Settings, now: datetime | None = None) -> date:
    zone = ZoneInfo(settings.content_timezone)
    return (now.astimezone(zone) if now else datetime.now(zone)).date()


def run_slot(slot: ScheduledSlot, settings: Settings) -> SlotRunResult:
    """Run one slot against the real database and LLM providers."""
    if settings.supabase_db_url is None or not all(
        (settings.supabase_url, settings.supabase_secret_key)
    ):
        raise ConfigurationError("The database is not configured; run scripts/check_config.py")
    client = create_supabase_client(settings)
    execution_id = uuid4()
    with (
        execution_context(f"{slot.value}_generation", str(execution_id)),
        create_http_client(settings.llm_timeout_seconds) as llm_http,
        create_http_client(IMAGE_HTTP_TIMEOUT_SECONDS) as http,
        open_checkpointer(settings.supabase_db_url.get_secret_value()) as checkpointer,
    ):
        gateway = build_gateway(
            settings, llm_http, UsageRepository(client), execution_id=execution_id
        )
        if gateway is None:
            raise ConfigurationError("No LLM provider is configured; run scripts/check_config.py")
        workflow = GenerationWorkflow(
            build_generation_services(settings, client, gateway, http), checkpointer
        )
        return run_generation_slot(
            slot,
            generation_date(settings),
            execution_id,
            slots=GenerationRepository(client),
            ledger=WorkflowRunRepository(client),
            workflow=workflow,
        )
