"""Run the agent (D-023): research a topic of the reviewer's choice, then write a post on
it, with a live task list that ticks each step as it finishes.

The run happens in a background thread, so navigating or clicking elsewhere never cuts it
short. One run at a time per server, because each uses a share of the daily LLM budget.
The page polls the run's progress every second while it works.
"""

import logging
import threading
import time
from dataclasses import dataclass, field

import streamlit as st

from app.core.exceptions import AppError
from app.dashboard import runtime
from app.dashboard.studio import post_card
from app.services.on_demand_service import (
    MAX_CREATORS,
    MAX_POSTS,
    STEPS,
    OnDemandAgent,
    OnDemandRequest,
    OnDemandResult,
    StepState,
)

log = logging.getLogger(__name__)

POLL_SECONDS = 1.0
STATE_ICONS = {
    StepState.PENDING: ":gray[:material/radio_button_unchecked:]",
    StepState.RUNNING: ":blue[:material/progress_activity:]",
    StepState.DONE: ":green[:material/check_circle:]",
    StepState.WARNING: ":orange[:material/warning:]",
    StepState.FAILED: ":red[:material/cancel:]",
}
_MARKDOWN = str.maketrans({c: f"\\{c}" for c in "\\`*_{}[]()#+-.!|~<>:$"})


class JobProgress:
    """Thread-safe step states written by the run and read by the page."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._steps: dict[str, tuple[StepState, str]] = {}

    def update(self, key: str, state: StepState, detail: str = "") -> None:
        with self._lock:
            self._steps[key] = (state, detail)

    def snapshot(self) -> dict[str, tuple[StepState, str]]:
        with self._lock:
            return dict(self._steps)


@dataclass
class AgentJob:
    request: OnDemandRequest
    progress: JobProgress = field(default_factory=JobProgress)
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None
    result: OnDemandResult | None = None
    error: str | None = None

    @property
    def done(self) -> bool:
        return self.finished is not None

    def run(self, agent: OnDemandAgent, email: str | None) -> None:
        try:
            self.result = agent.run(email, self.request, self.progress)
        except AppError as exc:
            self.error = exc.user_message
        # A thread boundary: without this, an unexpected error would end the thread
        # silently and leave the page polling forever. It is logged in full.
        except Exception:
            log.exception("On-demand run crashed")
            self.error = "The agent stopped unexpectedly. Details are in the server log."
        finally:
            self.finished = time.monotonic()

    def elapsed(self) -> str:
        seconds = int((self.finished or time.monotonic()) - self.started)
        return f"{seconds // 60}m {seconds % 60:02d}s"


class JobRegistry:
    """The server's current run: a new one starts only when none is running."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.current: AgentJob | None = None

    def start(self, job: AgentJob, agent: OnDemandAgent, email: str | None) -> bool:
        with self._lock:
            if self.current is not None and not self.current.done:
                return False
            self.current = job
        threading.Thread(target=job.run, args=(agent, email), daemon=True).start()
        return True


@st.cache_resource
def registry() -> JobRegistry:
    return JobRegistry()


def render() -> None:
    settings = runtime.settings()
    st.title("Run the agent")
    st.caption(
        "Research a topic you choose, then write a post on it. The post is saved to the "
        "Approval Studio for review. A run takes a few minutes and uses roughly 25-40K of "
        "Groq's 200K daily tokens."
    )
    job = registry().current
    running = job is not None and not job.done
    with st.form("agent-request"):
        topic = st.text_input("Topic", placeholder="e.g. evaluating RAG pipelines")
        left, right = st.columns(2)
        creators = left.slider(
            "Creators to research", 1, MAX_CREATORS, settings.research_creator_limit
        )
        posts = right.slider("Top posts to keep", 1, MAX_POSTS, settings.research_top_posts)
        submitted = st.form_submit_button("Run agent", type="primary", disabled=running)
    if submitted:
        _start(topic, creators, posts)
        return
    if job is None:
        st.info("Enter a topic and run the agent to watch it work.", icon=":material/smart_toy:")
    elif running:
        _live(job)
    else:
        _finished(job)


def _start(topic: str, creators: int, posts: int) -> None:
    try:
        request = OnDemandRequest(topic=topic, creators=creators, posts=posts)
    except ValueError as exc:
        st.warning(str(exc), icon=":material/warning:")
        return
    started = registry().start(
        AgentJob(request), runtime.on_demand_agent(), runtime.signed_in_email()
    )
    if not started:
        st.warning("A run is already in progress.", icon=":material/hourglass_top:")
        return
    st.rerun()


@st.fragment(run_every=POLL_SECONDS)
def _live(job: AgentJob) -> None:
    if job.done:
        st.rerun()  # show the finished run and its post outside the polling fragment
    _task_list(job, title=f"Working on “{job.request.topic}” · {job.elapsed()}")


def _finished(job: AgentJob) -> None:
    _task_list(job, title=f"“{job.request.topic}” · finished in {job.elapsed()}")
    if job.error:
        st.error(job.error, icon=":material/error:")
        return
    result = job.result
    if result is None or result.post_id is None:
        st.error(
            f"No post was saved: {result.detail if result else 'the run did not finish'}",
            icon=":material/error:",
        )
        return
    post = runtime.reviews().post(result.post_id)
    if post is None:
        st.error("The saved post could not be loaded.", icon=":material/error:")
        return
    st.success("Done: your post is ready for review.", icon=":material/task_alt:")
    with st.container(border=True):
        post_card(post)


def _task_list(job: AgentJob, *, title: str) -> None:
    states = job.progress.snapshot()
    st.subheader(title)
    lines = []
    for step in STEPS:
        state, detail = states.get(step.key, (StepState.PENDING, ""))
        note = f" · :gray[{detail.translate(_MARKDOWN)}]" if detail else ""
        lines.append(f"{STATE_ICONS[state]} {step.label}{note}")
    st.markdown("  \n".join(lines))
