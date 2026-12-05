"""On-demand agent (D-023): request rules, live progress, research degradation, failure
marking, topic-aware providers and the on-demand pieces of the generation pipeline."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, FetchError, NotAuthorizedError
from app.graph.workflow import RunOutcome, TaskEvent, TaskListener
from app.research.ingestion import FetchContext
from app.research.providers.arxiv import ArxivProvider
from app.research.providers.github import GitHubProvider
from app.research.providers.huggingface import HuggingFaceProvider
from app.schemas.generation import ContextSource, RunInfo, ScheduledSlot
from app.services import on_demand_service
from app.services.creator_research_service import creator_platforms, topic_tags
from app.services.generation_context import RepositoryContextLoader
from app.services.generation_runner import SlotRunResult, run_on_demand
from app.services.on_demand_service import (
    STEPS,
    LiveAgentSteps,
    OnDemandAgent,
    OnDemandRequest,
    StepState,
    live_agent_steps,
    run_agent,
)
from app.services.research_service import topic_providers
from tests.support.graph_fakes import Fakes, workflow

pytestmark = pytest.mark.unit

ME = "reviewer@example.com"
DAY = date(2026, 12, 5)


class Recorder:
    def __init__(self) -> None:
        self.updates: list[tuple[str, StepState, str]] = []

    def update(self, key: str, state: StepState, detail: str = "") -> None:
        self.updates.append((key, state, detail))

    def final(self) -> dict[str, tuple[StepState, str]]:
        return {key: (state, detail) for key, state, detail in self.updates}


def graph_events(*, validation_passed: bool = True, opinion: bool = False) -> list[TaskEvent]:
    validation = {
        "passed": validation_passed,
        "quality_score": 84 if validation_passed else 70,
        "factual_issues": [] if validation_passed else ["Unsupported claim: x"],
        "quality_issues": [],
    }
    results: list[tuple[str, dict[str, Any] | None]] = [
        ("load_research_context", {"research": {"sources": [{}, {}]}}),
        ("discover_topics", {"topic": {"angle": "Signals beat verdicts", "opinion_only": opinion}}),
        ("prepare_research_brief", {"brief": {"facts": [{}]}, "brief_attempts": 2}),
        ("analyze_content_patterns", {"patterns": [{}, {}, {}]}),
        ("generate_linkedin_post", {"draft": {"hook": "Hook!"}, "draft_attempts": 1}),
        ("validate_post", {"validation": validation}),
        ("check_originality", {"originality": {"passed": True, "max_similarity": 0.04}}),
        ("discover_relevant_image", {"image": None}),
        ("validate_image", {"image": {}}),
        ("save_draft", {"post_id": "x"}),
        ("await_human_approval", None),  # not a task: ignored
    ]
    events = []
    for node, result in results:
        events.append(TaskEvent(node=node, finished=False))
        events.append(TaskEvent(node=node, finished=True, result=result))
    return events


class FakeSteps:
    def __init__(
        self,
        *,
        events: list[TaskEvent] | None = None,
        outcome: RunOutcome | None = None,
        generate_error: Exception | None = None,
        research_error: Exception | None = None,
    ) -> None:
        self.events = graph_events() if events is None else events
        self.outcome = outcome or RunOutcome("awaiting_approval", "t", str(uuid4()))
        self.generate_error = generate_error
        self.research_error = research_error
        self.calls: list[tuple[Any, ...]] = []

    def discover_sources(self, topic: str) -> int:
        self.calls.append(("sources", topic))
        if self.research_error:
            raise self.research_error
        return 7

    def research_creators(self, topic: str, creators: int, posts: int) -> tuple[int, int]:
        self.calls.append(("creators", topic, creators, posts))
        return creators, posts

    def analyse_patterns(self) -> int:
        return 3

    def generate(self, topic: str, on_task: TaskListener) -> SlotRunResult:
        self.calls.append(("generate", topic))
        for event in self.events:
            on_task(event)
        if self.generate_error:
            raise self.generate_error
        return SlotRunResult(uuid4(), self.outcome)


REQUEST = OnDemandRequest(topic="  AI agent memory  ", creators=10, posts=5)


class TestRunAgent:
    def test_every_step_is_ticked_with_its_result(self) -> None:
        progress, steps = Recorder(), FakeSteps()
        result = run_agent(REQUEST, steps, progress)
        final = progress.final()
        assert all(final[s.key][0] is StepState.DONE for s in STEPS)
        assert final["sources"][1] == "7 new sources stored"
        assert final["creators"][1] == "10 creators, 5 top posts stored"
        assert final["load_research_context"][1] == "2 matching sources"
        assert final["prepare_research_brief"][1] == "1 facts with sources (attempt 2)"
        assert final["generate_linkedin_post"][1] == "Hook!"
        assert final["validate_post"][1] == "Score 84/100"
        assert final["discover_relevant_image"][1] == "Using the fallback graphic"
        assert "await_human_approval" not in final
        assert result.status == "awaiting_approval"
        assert result.post_id == UUID(steps.outcome.post_id or "")
        assert ("generate", "AI agent memory") in steps.calls  # topic trimmed
        # every step starts pending, and graph steps show running before done
        assert progress.updates[0] == ("sources", StepState.PENDING, "")
        assert ("check_originality", StepState.RUNNING, "") in progress.updates

    def test_research_failures_warn_and_generation_continues(self) -> None:
        progress = Recorder()
        run_agent(REQUEST, FakeSteps(research_error=FetchError("down")), progress)
        state, detail = progress.final()["sources"]
        assert state is StepState.WARNING
        assert detail.endswith("Continuing.")
        assert progress.final()["save_draft"][0] is StepState.DONE

    def test_a_failed_check_warns_then_the_stop_is_marked(self) -> None:
        events = graph_events(validation_passed=False, opinion=True)[:12]
        outcome = RunOutcome("failed", "t", None, "Draft could not pass validation")
        progress = Recorder()
        result = run_agent(REQUEST, FakeSteps(events=events, outcome=outcome), progress)
        final = progress.final()
        assert "opinion-based" in final["discover_topics"][1]
        assert final["validate_post"] == (StepState.FAILED, "Draft could not pass validation")
        assert (result.status, result.post_id) == ("failed", None)

    def test_validation_warning_detail(self) -> None:
        progress = Recorder()
        events = graph_events(validation_passed=False)[:12]
        run_agent(
            REQUEST, FakeSteps(events=events, outcome=RunOutcome("incomplete", "t")), progress
        )
        assert (
            "validate_post",
            StepState.WARNING,
            "Score 70/100: Unsupported claim: x; rewriting",
        ) in (progress.updates)

    def test_generation_errors_mark_the_stopping_step(self) -> None:
        progress = Recorder()
        failing = FakeSteps(events=[], generate_error=ConfigurationError("bad"))
        result = run_agent(REQUEST, failing, progress)
        assert progress.final()["load_research_context"] == (
            StepState.FAILED,
            ConfigurationError.default_user_message,
        )
        assert result.status == "failed"

    def test_node_errors_and_unusual_endings(self) -> None:
        progress = Recorder()
        events = [TaskEvent(node="load_research_context", finished=True, error="boom")]
        run_agent(REQUEST, FakeSteps(events=events, outcome=RunOutcome("rejected", "t")), progress)
        assert progress.final()["load_research_context"][0] is StepState.FAILED

        skipped = FakeSteps()
        skipped.generate = lambda topic, on_task: SlotRunResult(uuid4(), None)
        assert run_agent(REQUEST, skipped, Recorder()).detail == "The run did not start"

    def test_a_finished_run_with_an_odd_outcome_marks_nothing_extra(self) -> None:
        progress = Recorder()
        run_agent(REQUEST, FakeSteps(outcome=RunOutcome("incomplete", "t")), progress)
        assert all(state is not StepState.FAILED for _, state, _ in progress.updates)

    def test_originality_warning(self) -> None:
        events = graph_events()
        events[13] = TaskEvent(
            node="check_originality",
            finished=True,
            result={"originality": {"passed": False, "max_similarity": 0.62}},
        )
        progress = Recorder()
        run_agent(REQUEST, FakeSteps(events=events), progress)
        assert (StepState.WARNING, "62% overlap with sources and past posts") in [
            (s, d) for k, s, d in progress.updates if k == "check_originality"
        ]


class TestRequest:
    @pytest.mark.parametrize(
        ("topic", "creators", "posts"),
        [("ab", 5, 5), ("x" * 201, 5, 5), ("topic", 0, 5), ("topic", 5, 51)],
    )
    def test_limits(self, topic: str, creators: int, posts: int) -> None:
        with pytest.raises(ValueError, match="must"):
            OnDemandRequest(topic=topic, creators=creators, posts=posts)

    def test_only_allowed_reviewers_can_run(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ALLOWED_EMAILS", ME)
        agent = OnDemandAgent(Settings(_env_file=None))
        with pytest.raises(NotAuthorizedError):
            agent.run("stranger@example.com", REQUEST, Recorder())

    def test_allowed_reviewer_runs_with_live_steps(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ALLOWED_EMAILS", ME)
        steps = FakeSteps()

        class Steps:
            def __enter__(self) -> FakeSteps:
                return steps

            def __exit__(self, *args: object) -> None:
                return None

        monkeypatch.setattr(on_demand_service, "live_agent_steps", lambda settings: Steps())
        result = OnDemandAgent(Settings(_env_file=None)).run(ME, REQUEST, Recorder())
        assert result.status == "awaiting_approval"


class TestLiveSteps:
    def test_requires_a_database(self) -> None:
        with (
            pytest.raises(ConfigurationError, match="database"),
            live_agent_steps(Settings(_env_file=None)),
        ):
            pass

    def test_requires_an_llm_provider(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
        monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_x")
        monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://postgres.abc:pw@host:5432/postgres")

        class NoCheckpointer:
            def __enter__(self) -> object:
                return object()

            def __exit__(self, *args: object) -> None:
                return None

        monkeypatch.setattr(on_demand_service, "create_supabase_client", lambda s: object())
        monkeypatch.setattr(on_demand_service, "open_checkpointer", lambda dsn: NoCheckpointer())
        with (
            pytest.raises(ConfigurationError, match="No LLM provider"),
            live_agent_steps(Settings(_env_file=None)),
        ):
            pass

    def test_wiring(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Each live step calls its research service with the reviewer's topic and counts."""
        seen: dict[str, Any] = {}

        class Report:
            stored = 4
            creators = 3
            stored_posts = 2
            newly_classified = 1

        def capture(name: str) -> Callable[..., Report]:
            def call(*args: Any, **kwargs: Any) -> Report:
                seen[name] = (args, kwargs)
                return Report()

            return call

        for name in ("run_topic_discovery", "run_creator_research", "run_content_intelligence"):
            monkeypatch.setattr(on_demand_service, name, capture(name))
        monkeypatch.setattr(on_demand_service, "run_on_demand", capture("run_on_demand"))
        settings = Settings(_env_file=None)
        execution_id = uuid4()
        steps = LiveAgentSteps(
            settings,
            object(),
            httpx.Client(),
            object(),
            lambda: (object(), execution_id),
        )
        assert steps.discover_sources("agent memory") == 4
        assert steps.research_creators("agent memory", 10, 5) == (3, 2)
        assert steps.analyse_patterns() == 1
        steps.generate("agent memory", lambda event: None)
        args, kwargs = seen["run_creator_research"]
        assert (kwargs["creator_limit"], kwargs["top_k"]) == (10, 5)
        context: FetchContext = args[3]
        assert context.now - context.since == timedelta(days=settings.research_topic_window_days)
        assert seen["run_on_demand"][0][0] == "agent memory"
        assert seen["run_on_demand"][0][2] == execution_id


def fetch_context(handler: Callable[[httpx.Request], httpx.Response]) -> FetchContext:
    now = datetime(2026, 12, 5, tzinfo=UTC)
    return FetchContext(
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        now=now,
        since=now - timedelta(days=7),
        limit=5,
        resolver=lambda host, port: ["93.184.215.14"],
    )


class TestTopicAwareResearch:
    def test_github_searches_the_topic_text(self) -> None:
        queries: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            queries.append(request.url.params["q"])
            return httpx.Response(200, json={"items": []})

        GitHubProvider(search='agent "memory"').fetch(fetch_context(handler))
        assert queries == [
            "agent  memory  in:name,description,readme created:>2026-11-28 stars:>=3"
        ]

    def test_arxiv_keeps_ai_categories(self) -> None:
        queries: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            queries.append(request.url.params["search_query"])
            return httpx.Response(200, content=b'<feed xmlns="http://www.w3.org/2005/Atom"/>')

        ArxivProvider(search='agent "memory"').fetch(fetch_context(handler))
        assert queries[0].startswith("(cat:cs.AI")
        assert queries[0].endswith('all:"agent  memory"')

    def test_huggingface_passes_the_search(self) -> None:
        params: list[dict[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            params.append(dict(request.url.params))
            return httpx.Response(200, json=[])

        HuggingFaceProvider(search="memory").fetch(fetch_context(handler))
        assert params[0]["search"] == "memory"

    def test_provider_and_platform_builders(self) -> None:
        assert [p.name for p in topic_providers(None)] == ["github", "huggingface", "arxiv", "rss"]
        assert len(topic_providers(None, search="x")) == 4
        assert len(creator_platforms()) == 2
        assert len(creator_platforms("AI agent memory for RAG")) == 2
        assert len(creator_platforms("AI")) == 1  # no usable dev.to tag

    def test_topic_tags(self) -> None:
        assert topic_tags("How AI agents use memory, and RAG") == ("agents", "use", "memory")
        assert topic_tags("AI") == ()


class FakeSources:
    def __init__(self, strict: int, loose: int) -> None:
        self.calls: list[bool] = []
        self.strict, self.loose = strict, loose

    def top_sources(self, since: datetime, *, limit: int = 12) -> list[ContextSource]:
        raise AssertionError("on-demand runs search by topic")

    def search_sources(
        self, query: str, since: datetime, *, limit: int = 12, any_word: bool = False
    ) -> list[ContextSource]:
        self.calls.append(any_word)
        count = self.loose if any_word else self.strict
        return [
            ContextSource(
                id=uuid4(),
                title=query,
                url="https://example.com",
                summary=None,
                topic=None,
                research_score=50,
                publication_date=None,
            )
        ] * count


class FakeHistory:
    def recent_topics(self, since: date) -> list[str]:
        return ["Older topic"]

    def slot_topic(self, generation_date: date, slot: ScheduledSlot) -> str | None:
        raise AssertionError("on-demand runs have no other slot")


ON_DEMAND = RunInfo(
    execution_id=uuid4(),
    generation_date=DAY,
    slot=ScheduledSlot.ON_DEMAND,
    brief_id=uuid4(),
    requested_topic="agent memory",
)


class TestOnDemandPipeline:
    @pytest.mark.parametrize(
        ("strict", "loose", "calls", "found"), [(5, 9, [False], 5), (1, 9, [False, True], 9)]
    )
    def test_evidence_matches_the_topic(
        self, strict: int, loose: int, calls: list[bool], found: int
    ) -> None:
        sources = FakeSources(strict, loose)
        context = RepositoryContextLoader(sources, FakeHistory()).load(ON_DEMAND)
        assert (sources.calls, len(context.sources)) == (calls, found)
        assert (context.recent_topics, context.other_slot_topic) == (["Older topic"], None)

    def test_run_info_rules(self) -> None:
        assert ON_DEMAND.thread_id == f"post-2026-12-05-on_demand-{ON_DEMAND.brief_id}"
        with pytest.raises(ValidationError):
            RunInfo(
                execution_id=uuid4(),
                generation_date=DAY,
                slot=ScheduledSlot.ON_DEMAND,
                brief_id=uuid4(),
            )
        with pytest.raises(ValidationError):  # a scheduled slot never carries a topic
            RunInfo.model_validate(ON_DEMAND.model_dump() | {"slot": "morning"})

    def test_runner_creates_a_brief_and_streams_tasks(self) -> None:
        class Briefs:
            def __init__(self) -> None:
                self.created: list[tuple[date, str]] = []
                self.statuses: list[str] = []

            def create_on_demand_brief(self, d: date, topic: str, execution_id: UUID) -> UUID:
                self.created.append((d, topic))
                return uuid4()

            def set_brief_status(self, brief_id: UUID, status: Any) -> None:
                self.statuses.append(status.value)

        class Ledger:
            def __init__(self) -> None:
                self.started: list[tuple[Any, ...]] = []

            def start(self, *args: Any) -> None:
                self.started.append(args)

            def finish(self, *args: Any, **kwargs: Any) -> None:
                return None

            def dead_letter(self, *args: Any) -> None:
                return None

        briefs, ledger, events = Briefs(), Ledger(), []
        result = run_on_demand(
            "agent memory",
            DAY,
            uuid4(),
            briefs=briefs,
            ledger=ledger,
            workflow=workflow(Fakes()),
            on_task=events.append,
        )
        assert result.outcome is not None
        assert result.outcome.status == "awaiting_approval"
        assert briefs.created == [(DAY, "agent memory")]
        assert briefs.statuses == ["researching", "completed"]
        assert ledger.started[0][1] == "on_demand_generation"
        assert {e.node for e in events if e.finished} >= {"load_research_context", "save_draft"}


def test_live_steps_connect_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_x")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://postgres.abc:pw@host:5432/postgres")

    class Checkpointer:
        def __enter__(self) -> str:
            return "checkpointer"

        def __exit__(self, *args: object) -> None:
            return None

    built: list[Any] = []
    monkeypatch.setattr(on_demand_service, "create_supabase_client", lambda s: object())
    monkeypatch.setattr(on_demand_service, "open_checkpointer", lambda dsn: Checkpointer())
    monkeypatch.setattr(on_demand_service, "build_gateway", lambda *a, **k: object())
    monkeypatch.setattr(on_demand_service, "build_generation_services", lambda *a: "services")
    monkeypatch.setattr(
        on_demand_service,
        "GenerationWorkflow",
        lambda services, saver: built.append((services, saver)),
    )
    with live_agent_steps(Settings(_env_file=None)) as steps:
        _, execution_id = steps._generation()
    assert built == [("services", "checkpointer")]
    assert isinstance(execution_id, UUID)
