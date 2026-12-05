"""Graph assembly and the start/resume API (plan.md §7, D-004, D-007).

Lifecycle of one thread (`post-<date>-<slot>`):
- `start()` on a new thread runs until the approval interrupt or a terminal node.
- `start()` on an existing thread that stopped mid-run (crash or timeout) continues from
  the last checkpoint instead of starting over. A thread already paused for approval or
  finished is left untouched, so a duplicate scheduled run is a no-op.
- `resume()` delivers the dashboard's ApprovalDecision to a paused thread. This may come
  from a different process: the checkpoint lives in Postgres (verified by integration test).
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, StateSnapshot

from app.core.exceptions import WorkflowStateError
from app.graph.nodes import GenerationNodes
from app.graph.routing import (
    GraphLimits,
    route_after_approval,
    route_after_originality,
    route_after_validation,
)
from app.graph.services import GenerationServices
from app.graph.state import GenerationState, dump
from app.schemas.generation import ApprovalDecision, RunInfo

type OutcomeStatus = Literal[
    "awaiting_approval", "failed", "rejected", "published", "publish_failed", "incomplete"
]

_LINEAR_EDGES = (
    (START, "load_research_context"),
    ("load_research_context", "discover_topics"),
    ("discover_topics", "prepare_research_brief"),
    ("prepare_research_brief", "analyze_content_patterns"),
    ("analyze_content_patterns", "generate_linkedin_post"),
    ("generate_linkedin_post", "validate_post"),
    ("discover_relevant_image", "validate_image"),
    ("validate_image", "save_draft"),
    ("save_draft", "await_human_approval"),
    ("publish_approved_post", END),
    ("mark_failed", END),
)
NODE_NAMES = (
    "load_research_context",
    "discover_topics",
    "prepare_research_brief",
    "analyze_content_patterns",
    "generate_linkedin_post",
    "validate_post",
    "check_originality",
    "discover_relevant_image",
    "validate_image",
    "save_draft",
    "await_human_approval",
    "publish_approved_post",
    "mark_failed",
)


@dataclass(frozen=True, slots=True)
class TaskEvent:
    """A node starting (`finished` False) or finishing, from LangGraph's task stream: how
    the dashboard shows the agent's real progress (D-023)."""

    node: str
    finished: bool
    result: Any = None
    error: str | None = None


type TaskListener = Callable[[TaskEvent], None]


@dataclass(frozen=True, slots=True)
class RunOutcome:
    status: OutcomeStatus
    thread_id: str
    post_id: str | None = None
    detail: str | None = None


def build_graph(services: GenerationServices, limits: GraphLimits) -> StateGraph[GenerationState]:
    nodes = GenerationNodes(services)
    graph = StateGraph(GenerationState)
    for name in NODE_NAMES:
        graph.add_node(name, getattr(nodes, name))
    for source, target in _LINEAR_EDGES:
        graph.add_edge(source, target)
    graph.add_conditional_edges(
        "validate_post",
        partial(route_after_validation, limits=limits),
        ["check_originality", "prepare_research_brief", "generate_linkedin_post", "mark_failed"],
    )
    graph.add_conditional_edges(
        "check_originality",
        partial(route_after_originality, limits=limits),
        ["discover_relevant_image", "generate_linkedin_post", "mark_failed"],
    )
    graph.add_conditional_edges(
        "await_human_approval", route_after_approval, ["publish_approved_post", END]
    )
    return graph


class GenerationWorkflow:
    def __init__(
        self,
        services: GenerationServices,
        checkpointer: BaseCheckpointSaver[Any],
        limits: GraphLimits | None = None,
    ) -> None:
        self._limits = limits or GraphLimits()
        self._checkpointer = checkpointer
        self._graph: CompiledStateGraph[Any, Any, Any, Any] = build_graph(
            services, self._limits
        ).compile(checkpointer=checkpointer)

    def _config(self, thread_id: str) -> Any:
        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self._limits.recursion_limit,
        }

    def _snapshot(self, thread_id: str) -> StateSnapshot:
        return self._graph.get_state(self._config(thread_id))

    def start(self, run: RunInfo, on_task: TaskListener | None = None) -> RunOutcome:
        """Run a slot's thread to its next stopping point (see module docstring).
        `on_task` receives every node start and finish as it happens."""
        config = self._config(run.thread_id)
        snapshot = self._snapshot(run.thread_id)
        try:
            if not snapshot.values:
                self._execute({"run": dump(run)}, config, on_task)
            elif snapshot.next and not snapshot.interrupts:
                self._execute(None, config, on_task)  # continue an interrupted run
        except GraphRecursionError:
            return RunOutcome("failed", run.thread_id, detail="graph step limit reached")
        return self.outcome(run.thread_id)

    def _execute(self, payload: Any, config: Any, on_task: TaskListener | None) -> None:
        if on_task is None:
            self._graph.invoke(payload, config)
            return
        for event in self._graph.stream(payload, config, stream_mode="tasks"):
            finished = "result" in event
            error = event.get("error")
            on_task(
                TaskEvent(
                    node=str(event["name"]),
                    finished=finished,
                    result=event.get("result") if finished else None,
                    error=str(error) if error else None,
                )
            )

    def resume(self, thread_id: str, decision: ApprovalDecision) -> RunOutcome:
        """Deliver an approval decision to a thread paused at `await_human_approval`."""
        if not self._snapshot(thread_id).interrupts:
            raise WorkflowStateError(f"Thread {thread_id} is not awaiting approval")
        self._graph.invoke(Command(resume=dump(decision)), self._config(thread_id))
        return self.outcome(thread_id)

    def reset(self, thread_id: str) -> None:
        """Discard a thread's checkpoints so a failed slot can be retried from scratch."""
        self._checkpointer.delete_thread(thread_id)

    def outcome(self, thread_id: str) -> RunOutcome:
        snapshot = self._snapshot(thread_id)
        values: dict[str, Any] = snapshot.values
        post_id = values.get("post_id")
        if snapshot.interrupts:
            return RunOutcome("awaiting_approval", thread_id, post_id)
        if "failure" in values:
            return RunOutcome("failed", thread_id, post_id, values["failure"])
        if "publish" in values:
            published = values["publish"].get("status") == "published"
            detail = values["publish"].get("error")
            return RunOutcome(
                "published" if published else "publish_failed", thread_id, post_id, detail
            )
        if "approval" in values and not values["approval"].get("approved"):
            return RunOutcome("rejected", thread_id, post_id, values["approval"].get("reason"))
        return RunOutcome("incomplete", thread_id, post_id, f"stopped before {snapshot.next}")
