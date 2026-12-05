"""Overview (T8.3, plan.md §13 page 1): live counts only, never hardcoded statistics.

Reads are cached for a minute (read-only queries, CLAUDE.md §17); any review action
clears the cache.
"""

from datetime import UTC, datetime, time, timedelta

import streamlit as st

from app.dashboard import runtime
from app.dashboard.components import SLOT_LABELS, empty_state, status_badge
from app.database.repositories.insights import CorpusSize, RunRecord
from app.schemas.llm import LLMProvider, UsageTotals
from app.schemas.post import PostStatus
from app.services.content_service import generation_date

CACHE_SECONDS = 60
FAILED_RUN_DAYS = 7
REASON_CHARS = 160  # full reasons stay in workflow_runs and the logs


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _status_counts() -> dict[PostStatus, int]:
    return runtime.reviews().status_counts()


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _corpus() -> CorpusSize:
    return runtime.insights().corpus_size()


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _runs(since: datetime) -> list[RunRecord]:
    return runtime.insights().recent_runs(since)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _usage(since: datetime) -> list[UsageTotals]:
    return runtime.usage().totals_since(since)


def render() -> None:
    settings = runtime.settings()
    st.title("Overview")
    today = generation_date(settings)

    st.subheader(f"Today ({today:%d %b %Y})")
    posts = runtime.reviews().posts_for_date(today)
    if not posts:
        empty_state("No posts yet today. Generation runs at 08:00 and 18:00 IST.")
    for post in posts:
        left, right = st.columns([5, 1])
        left.markdown(f"**{SLOT_LABELS[post.slot]}:** {post.topic}")
        with right:
            status_badge(post.status)

    counts = _status_counts()
    corpus = _corpus()
    a, b, c, d = st.columns(4)
    a.metric("Pending approval", counts[PostStatus.PENDING_REVIEW])
    b.metric("Published", counts[PostStatus.PUBLISHED])
    c.metric("Research sources", f"{corpus.research_sources:,}")
    d.metric("Creator posts / creators", f"{corpus.research_posts:,} / {corpus.creators:,}")

    st.subheader("LLM usage today (UTC)")
    day_start = datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)
    limits = {
        LLMProvider.GROQ: settings.groq_daily_request_limit,
        LLMProvider.OPENROUTER: settings.openrouter_daily_request_limit,
    }
    totals = {t.provider: t for t in _usage(day_start)}
    st.dataframe(
        [
            {
                "provider": provider.value,
                "requests": totals[provider].requests if provider in totals else 0,
                "daily request budget": limit,
                "input tokens": totals[provider].input_tokens if provider in totals else 0,
                "output tokens": totals[provider].output_tokens if provider in totals else 0,
            }
            for provider, limit in limits.items()
        ],
        hide_index=True,
        width="stretch",
    )

    st.subheader(f"Failed runs (last {FAILED_RUN_DAYS} days)")
    failed = [r for r in _runs(day_start - timedelta(days=FAILED_RUN_DAYS)) if r.status == "failed"]
    if not failed:
        st.caption("No failed runs.")
        return
    st.dataframe(
        [
            {
                "run": r.workflow.replace("_", " "),
                "started (UTC)": f"{r.started_at:%d %b %H:%M}",
                "stage": (r.stage or "").replace("_", " "),
                "reason": _shorten(r.failure_reason or "no reason recorded"),
            }
            for r in failed
        ],
        hide_index=True,
        width="stretch",
    )


def _shorten(text: str, limit: int = REASON_CHARS) -> str:
    return text if len(text) <= limit else f"{text[: limit - 1]}…"
