"""On-demand agent (D-023): research a topic the reviewer chose, then write a post on it,
reporting every step as it happens.

The steps:
1. Topic research: GitHub, Hugging Face and arXiv search the topic; RSS is filtered.
2. Creator research: Bluesky and dev.to, with the reviewer's creator and post counts.
3. Writing patterns of the posts just collected.
4. The generation workflow, one task-list step per graph node: evidence, angle, brief,
   patterns, draft, checks, image, save.

Research steps are best effort: a failure is a warning and generation continues with the
research already stored. A generation failure fails the run. The post is saved
`pending_review` in the approval queue like any scheduled post (on-demand slot,
migration 0009).

`run_agent` is pure orchestration over `AgentSteps`; `LiveAgentSteps` connects the real
services.
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
from supabase import Client

from app.agents.content_intelligence import ContentFeatureExtractor
from app.core.config import Settings
from app.core.exceptions import AppError, ConfigurationError, NotAuthorizedError
from app.core.http import create_http_client
from app.core.logging import execution_context
from app.database.client import create_supabase_client
from app.database.repositories.creators import CreatorRepository
from app.database.repositories.generation import GenerationRepository, WorkflowRunRepository
from app.database.repositories.patterns import PatternRepository
from app.database.repositories.research import ResearchRepository
from app.database.repositories.usage import UsageRepository
from app.graph.checkpoint import open_checkpointer
from app.graph.workflow import GenerationWorkflow, TaskEvent, TaskListener
from app.llm.gateway import LLMGateway, build_gateway
from app.research.creators.relevance import LLMRelevanceClassifier
from app.research.ingestion import FetchContext
from app.services.content_intelligence_service import run_content_intelligence
from app.services.content_service import build_generation_services, generation_date
from app.services.creator_research_service import creator_platforms, run_creator_research
from app.services.generation_runner import SlotRunResult, run_on_demand
from app.services.research_service import run_topic_discovery, topic_providers

MIN_TOPIC_CHARS, MAX_TOPIC_CHARS = 3, 200
MAX_CREATORS = MAX_POSTS = 50
HTTP_TIMEOUT_SECONDS = 30.0


class StepState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    WARNING = "warning"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Step:
    key: str
    label: str


STEPS: tuple[Step, ...] = (
    Step("sources", "Research the topic on GitHub, Hugging Face, arXiv and RSS"),
    Step("creators", "Find creators and their top posts on Bluesky and dev.to"),
    Step("patterns", "Analyse how the top posts are written"),
    Step("load_research_context", "Gather the evidence that matches the topic"),
    Step("discover_topics", "Choose the angle and supporting sources"),
    Step("prepare_research_brief", "Write the research brief"),
    Step("analyze_content_patterns", "Pick writing patterns"),
    Step("generate_linkedin_post", "Write the post"),
    Step("validate_post", "Check facts and quality"),
    Step("check_originality", "Check originality"),
    Step("discover_relevant_image", "Create the image"),
    Step("validate_image", "Check the image"),
    Step("save_draft", "Save it for your approval"),
)
_GRAPH_STEPS = frozenset(s.key for s in STEPS[3:])
SAVED = "awaiting_approval"  # the run outcome when the post is in the approval queue


class Progress(Protocol):
    def update(self, key: str, state: StepState, detail: str = "") -> None: ...


@dataclass(frozen=True, slots=True)
class OnDemandRequest:
    topic: str
    creators: int
    posts: int

    def __post_init__(self) -> None:
        if not MIN_TOPIC_CHARS <= len(self.topic.strip()) <= MAX_TOPIC_CHARS:
            raise ValueError(f"The topic must be {MIN_TOPIC_CHARS}-{MAX_TOPIC_CHARS} characters")
        if not 1 <= self.creators <= MAX_CREATORS or not 1 <= self.posts <= MAX_POSTS:
            raise ValueError(f"Creators and posts must each be between 1 and {MAX_CREATORS}")


@dataclass(frozen=True, slots=True)
class OnDemandResult:
    status: str  # a RunOutcome status, or "failed" when generation raised
    post_id: UUID | None
    detail: str | None


class AgentSteps(Protocol):
    def discover_sources(self, topic: str) -> int: ...

    def research_creators(self, topic: str, creators: int, posts: int) -> tuple[int, int]: ...

    def analyse_patterns(self) -> int: ...

    def generate(self, topic: str, on_task: TaskListener) -> SlotRunResult: ...


def _attempt(result: dict[str, Any], key: str) -> str:
    return f" (attempt {result[key]})" if result.get(key, 1) > 1 else ""


def _node_detail(event: TaskEvent) -> tuple[StepState, str]:
    """What a finished node did, in one line for the task list."""
    r: dict[str, Any] = event.result if isinstance(event.result, dict) else {}
    match event.node:
        case "load_research_context":
            return StepState.DONE, f"{len(r['research']['sources'])} matching sources"
        case "discover_topics":
            topic = r["topic"]
            note = " · opinion-based: no supporting evidence" if topic["opinion_only"] else ""
            return StepState.DONE, f"{topic['angle']}{note}"
        case "prepare_research_brief":
            brief = r["brief"]
            facts = f"{len(brief['facts'])} facts with sources"
            return StepState.DONE, f"{facts}{_attempt(r, 'brief_attempts')}"
        case "analyze_content_patterns":
            return StepState.DONE, f"{len(r['patterns'])} patterns"
        case "generate_linkedin_post":
            return StepState.DONE, f"{r['draft']['hook']}{_attempt(r, 'draft_attempts')}"
        case "validate_post":
            v = r["validation"]
            score = f"Score {v['quality_score']:.0f}/100"
            if v["passed"]:
                return StepState.DONE, score
            issues = v["factual_issues"] + v["quality_issues"]
            return StepState.WARNING, f"{score}: {issues[0] if issues else 'failed'}; rewriting"
        case "check_originality":
            o = r["originality"]
            state = StepState.DONE if o["passed"] else StepState.WARNING
            return state, f"{o['max_similarity']:.0%} overlap with sources and past posts"
        case "discover_relevant_image":
            planned = r.get("image") is not None
            return StepState.DONE, "Planned graphic" if planned else "Using the fallback graphic"
        case "validate_image":
            return StepState.DONE, "Image ready"
        case _:  # save_draft
            return StepState.DONE, "Saved to the Approval Studio"


def run_agent(request: OnDemandRequest, steps: AgentSteps, progress: Progress) -> OnDemandResult:
    for step in STEPS:
        progress.update(step.key, StepState.PENDING)
    _research(request, steps, progress)
    finished: set[str] = set()

    def on_task(event: TaskEvent) -> None:
        if event.node not in _GRAPH_STEPS:
            return  # the approval pause and terminal nodes are not tasks to tick
        if event.error:
            progress.update(event.node, StepState.FAILED, event.error)
        elif not event.finished:
            progress.update(event.node, StepState.RUNNING)
        else:
            state, detail = _node_detail(event)
            if state is StepState.DONE:
                finished.add(event.node)
            progress.update(event.node, state, detail)

    try:
        outcome = steps.generate(request.topic.strip(), on_task).outcome
    except AppError as exc:
        _fail_at_first_unfinished(finished, progress, exc.user_message)
        return OnDemandResult("failed", None, exc.user_message)
    if outcome is None:  # only scheduled slots are ever skipped
        return OnDemandResult("failed", None, "The run did not start")
    if outcome.status != SAVED:
        _fail_at_first_unfinished(finished, progress, outcome.detail or outcome.status)
    post_id = UUID(outcome.post_id) if outcome.post_id else None
    return OnDemandResult(outcome.status, post_id, outcome.detail)


def _fail_at_first_unfinished(finished: set[str], progress: Progress, reason: str) -> None:
    """Mark where the run stopped, so the task list never just goes quiet."""
    stopped = next((s.key for s in STEPS if s.key in _GRAPH_STEPS and s.key not in finished), None)
    if stopped is not None:
        progress.update(stopped, StepState.FAILED, reason)


def _research(request: OnDemandRequest, steps: AgentSteps, progress: Progress) -> None:
    topic = request.topic.strip()
    research: list[tuple[str, Callable[[], str]]] = [
        ("sources", lambda: f"{steps.discover_sources(topic)} new sources stored"),
        (
            "creators",
            lambda: "{} creators, {} top posts stored".format(
                *steps.research_creators(topic, request.creators, request.posts)
            ),
        ),
        ("patterns", lambda: f"{steps.analyse_patterns()} posts analysed"),
    ]
    for key, action in research:
        progress.update(key, StepState.RUNNING)
        try:
            progress.update(key, StepState.DONE, action())
        except AppError as exc:  # research is best effort: generation uses what is stored
            progress.update(key, StepState.WARNING, f"{exc.user_message} Continuing.")


class OnDemandAgent:
    """Authorises the reviewer, then runs the agent with live services."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def run(
        self, email: str | None, request: OnDemandRequest, progress: Progress
    ) -> OnDemandResult:
        if (email or "").strip().lower() not in self._settings.allowed_email_set:
            raise NotAuthorizedError(f"{email or 'anonymous'} may not run the agent")
        with live_agent_steps(self._settings) as steps:
            return run_agent(request, steps, progress)


class LiveAgentSteps:
    def __init__(
        self,
        settings: Settings,
        client: Client,
        http: httpx.Client,
        research_gateway: LLMGateway,
        generation: Callable[[], tuple[GenerationWorkflow, UUID]],
    ) -> None:
        self._settings = settings
        self._client = client
        self._http = http
        self._gateway = research_gateway
        self._generation = generation

    def _context(self, since: timedelta, limit: int) -> FetchContext:
        now = datetime.now(UTC)
        return FetchContext(http=self._http, now=now, since=now - since, limit=limit)

    def discover_sources(self, topic: str) -> int:
        s = self._settings
        context = self._context(
            timedelta(days=s.research_topic_window_days), s.research_items_per_source
        )
        providers = topic_providers(s.github_token, search=topic)
        research = ResearchRepository(self._client)
        report = run_topic_discovery(
            providers, research, context, max_sources=s.research_max_sources_per_run
        )
        return report.stored

    def research_creators(self, topic: str, creators: int, posts: int) -> tuple[int, int]:
        # A chosen topic is often niche: the daily 48-hour window rarely holds strong posts
        # on it, so on-demand runs look back as far as topic research does (D-023).
        window = timedelta(days=self._settings.research_topic_window_days)
        context = self._context(window, creators)
        report = run_creator_research(
            creator_platforms(topic),
            CreatorRepository(self._client),
            ResearchRepository(self._client),
            context,
            creator_limit=creators,
            top_k=posts,
            classifier=LLMRelevanceClassifier(self._gateway),
        )
        return report.creators, report.stored_posts

    def analyse_patterns(self) -> int:
        since = datetime.now(UTC) - timedelta(days=self._settings.research_retention_days)
        report = run_content_intelligence(
            ResearchRepository(self._client),
            PatternRepository(self._client),
            ContentFeatureExtractor(self._gateway),
            since=since,
        )
        return report.newly_classified

    def generate(self, topic: str, on_task: TaskListener) -> SlotRunResult:
        workflow, execution_id = self._generation()
        return run_on_demand(
            topic,
            generation_date(self._settings),
            execution_id,
            briefs=GenerationRepository(self._client),
            ledger=WorkflowRunRepository(self._client),
            workflow=workflow,
            on_task=on_task,
        )


@contextmanager
def live_agent_steps(settings: Settings) -> Generator[LiveAgentSteps]:
    """Connections for one run: database, checkpoints, HTTP and two LLM gateways. Research
    calls are recorded without an execution ID, because the run's ledger row is created
    when generation starts."""
    if settings.supabase_db_url is None or not all(
        (settings.supabase_url, settings.supabase_secret_key)
    ):
        raise ConfigurationError("The database is not configured; run scripts/check_config.py")
    client = create_supabase_client(settings)
    usage = UsageRepository(client)
    execution_id = uuid4()
    with (
        execution_context("on_demand_generation", str(execution_id)),
        create_http_client(settings.llm_timeout_seconds) as llm_http,
        create_http_client(HTTP_TIMEOUT_SECONDS) as http,
        open_checkpointer(settings.supabase_db_url.get_secret_value()) as checkpointer,
    ):
        research_gateway = build_gateway(settings, llm_http, usage)
        generation_gateway = build_gateway(settings, llm_http, usage, execution_id=execution_id)
        if research_gateway is None or generation_gateway is None:
            raise ConfigurationError("No LLM provider is configured; run scripts/check_config.py")

        def generation() -> tuple[GenerationWorkflow, UUID]:
            services = build_generation_services(settings, client, generation_gateway, http)
            return GenerationWorkflow(services, checkpointer), execution_id

        yield LiveAgentSteps(settings, client, http, research_gateway, generation)
