"""The Run agent page (D-023): request form, background job, live task list and output."""

import time
from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.core.config import Settings
from app.core.exceptions import FetchError
from app.dashboard import agent_page, runtime
from app.dashboard.agent_page import AgentJob, JobRegistry
from app.schemas.generation import ScheduledSlot
from app.schemas.post import PostStatus
from app.services.on_demand_service import OnDemandRequest, OnDemandResult, StepState
from tests.unit.test_dashboard import FakeReviews, post

pytestmark = pytest.mark.unit

ME = "reviewer@example.com"
SAVED = post(ScheduledSlot.ON_DEMAND, PostStatus.PENDING_REVIEW)
REQUEST = OnDemandRequest(topic="AI agent memory", creators=5, posts=5)


class FakeAgent:
    def __init__(self, result: OnDemandResult | None = None, error: Exception | None = None):
        self.result = result or OnDemandResult("awaiting_approval", SAVED.post_id, None)
        self.error = error
        self.calls: list[tuple[str | None, OnDemandRequest]] = []

    def run(self, email: str | None, request: OnDemandRequest, progress: Any) -> OnDemandResult:
        self.calls.append((email, request))
        progress.update("sources", StepState.DONE, "7 new sources [stored]")
        progress.update("validate_post", StepState.WARNING, "Score 79/100")
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> Any:
    st.cache_data.clear()
    agent_page.registry.clear()

    def install(fake: FakeAgent | None = None, reviews: FakeReviews | None = None) -> FakeAgent:
        fake = fake or FakeAgent()
        monkeypatch.setenv("ALLOWED_EMAILS", ME)
        settings = Settings(_env_file=None)
        monkeypatch.setattr(runtime, "settings", lambda: settings)
        monkeypatch.setattr(runtime, "on_demand_agent", lambda: fake)
        monkeypatch.setattr(runtime, "reviews", lambda: reviews or FakeReviews([SAVED]))
        monkeypatch.setattr(runtime, "signed_in_email", lambda: ME)
        monkeypatch.setattr(runtime, "approvals", lambda: None)
        return fake

    yield install
    agent_page.registry.clear()


def page() -> AppTest:
    def script() -> None:
        from app.dashboard import agent_page

        agent_page.render()

    return AppTest.from_function(script, default_timeout=30).run()


def wait_for_job() -> None:
    job = agent_page.registry().current
    assert job is not None
    deadline = time.monotonic() + 10
    while not job.done and time.monotonic() < deadline:
        time.sleep(0.05)
    assert job.done


def submit(at: AppTest, topic: str) -> AppTest:
    at.text_input[0].input(topic)
    return at.button[0].click().run()


def shown(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [s.value for s in at.subheader]
    parts += [e.value for e in (*at.info, *at.warning, *at.success, *at.error)]
    return "\n".join(str(p) for p in parts)


def test_empty_page_invites_a_run(agent: Any) -> None:
    agent()
    assert "Enter a topic" in shown(page())


def test_invalid_topic_is_explained(agent: Any) -> None:
    fake = agent()
    at = submit(page(), "ab")
    assert "3-200 characters" in shown(at)
    assert fake.calls == []


def test_a_run_ticks_steps_and_shows_the_post(agent: Any) -> None:
    fake = agent()
    submit(page(), "AI agent memory")
    wait_for_job()
    at = page()
    text = shown(at)
    assert fake.calls == [(ME, OnDemandRequest(topic="AI agent memory", creators=20, posts=10))]
    assert "finished in" in text
    assert ":green[:material/check_circle:] Research the topic" in text
    assert "7 new sources \\[stored\\]" in text  # model text is escaped, not rendered
    assert ":orange[:material/warning:] Check facts and quality" in text
    assert "Done: your post is ready for review." in text
    assert SAVED.topic in text  # the saved post's card


def test_a_running_job_shows_live_progress(agent: Any) -> None:
    agent()
    job = AgentJob(REQUEST)
    job.progress.update("sources", StepState.RUNNING)
    agent_page.registry().current = job
    at = page()
    assert "Working on “AI agent memory”" in shown(at)
    assert at.button[0].disabled  # no second run while one is working
    job.finished = time.monotonic()  # the next poll notices and shows the result
    assert "finished in" in shown(page())


@pytest.mark.parametrize(
    ("result", "reviews", "message"),
    [
        (OnDemandResult("failed", None, "Quality 79"), None, "No post was saved: Quality 79"),
        (None, FakeReviews([]), "could not be loaded"),
    ],
)
def test_runs_without_a_post(
    agent: Any, result: OnDemandResult | None, reviews: FakeReviews | None, message: str
) -> None:
    agent(FakeAgent(result=result), reviews=reviews)
    submit(page(), "AI agent memory")
    wait_for_job()
    assert message in shown(page())


def test_unfinished_job_without_result(agent: Any) -> None:
    agent()
    job = AgentJob(REQUEST)
    job.finished = time.monotonic()
    agent_page.registry().current = job
    assert "the run did not finish" in shown(page())


def test_agent_errors_are_shown(agent: Any) -> None:
    agent(FakeAgent(error=FetchError("down")))
    submit(page(), "AI agent memory")
    wait_for_job()
    assert FetchError.default_user_message in shown(page())


def test_unexpected_crash_is_logged_and_reported(caplog: pytest.LogCaptureFixture) -> None:
    job = AgentJob(REQUEST)
    job.run(FakeAgent(error=RuntimeError("bug")), ME)
    assert job.error is not None
    assert "server log" in job.error
    assert "On-demand run crashed" in caplog.text


def test_one_run_at_a_time(agent: Any) -> None:
    agent()
    registry = JobRegistry()
    busy = AgentJob(REQUEST)
    registry.current = busy
    assert not registry.start(AgentJob(REQUEST), FakeAgent(), ME)
    busy.finished = time.monotonic()
    assert registry.start(AgentJob(REQUEST), FakeAgent(), ME)
    assert registry.current is not busy


def test_refused_start_is_explained(agent: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    agent()
    monkeypatch.setattr(JobRegistry, "start", lambda self, job, a, e: False)
    assert "already in progress" in shown(submit(page(), "AI agent memory"))


def test_the_poll_leaves_the_fragment_when_the_run_finishes() -> None:
    def script() -> None:
        import time

        import streamlit as st

        from app.dashboard import agent_page
        from app.services.on_demand_service import OnDemandRequest

        if "polled" in st.session_state:
            st.markdown("reran after finishing")
            return
        st.session_state["polled"] = True
        job = agent_page.AgentJob(OnDemandRequest(topic="AI agent memory", creators=5, posts=5))
        job.finished = time.monotonic()
        agent_page._live(job)

    at = AppTest.from_function(script, default_timeout=30).run()
    assert [m.value for m in at.markdown] == ["reran after finishing"]
