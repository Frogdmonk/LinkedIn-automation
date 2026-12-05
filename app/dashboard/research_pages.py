"""Research pages (T8.5-T8.7, plan.md §13 pages 3-5): top research, trends and creators.

Measured values are shown as numbers; missing ones as "Unavailable", never as zero.
Reads are cached for five minutes, because research changes once or twice a day.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal

import streamlit as st

from app.dashboard import runtime
from app.dashboard.components import empty_state, measured, run_action
from app.schemas.creator import CreatorSummary
from app.schemas.generation import ContextSource
from app.schemas.research import CollectionMethod, ResearchTopic, TopResearchPost
from app.services.import_service import FIELDS, ImportPreview, parse_posts

CACHE_SECONDS = 300
PAGE_SIZE = 20
TREND_DAYS = 7
SAMPLE_LABEL = "Sample data"


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _top_posts(page: int) -> tuple[list[TopResearchPost], int]:
    return runtime.research().top_posts(offset=(page - 1) * PAGE_SIZE, limit=PAGE_SIZE)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _topic_counts(since: datetime, until: datetime) -> dict[ResearchTopic, int]:
    return runtime.research().topic_counts(since, until)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _sources(since: datetime, method: CollectionMethod | None) -> list[ContextSource]:
    methods = [method] if method else []
    return runtime.research().top_sources(since, limit=10, methods=methods)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _creators(page: int) -> list[CreatorSummary]:
    return runtime.creators().list_creators(offset=(page - 1) * PAGE_SIZE, limit=PAGE_SIZE)


def _pages(total: int) -> int:
    return max(1, -(-total // PAGE_SIZE))


def top_research() -> None:
    st.title("Top Research")
    st.caption(
        "Creator posts ranked by engagement relative to each creator's own baseline "
        "(engagement-v1). Metrics a platform does not expose are marked Unavailable."
    )
    page = st.number_input("Page", min_value=1, value=1, step=1)
    posts, total = _top_posts(page)
    if not posts:
        empty_state("No research posts yet. Run scripts/run_research.py.")
        return
    st.caption(f"{total} posts · page {page} of {_pages(total)}")
    st.dataframe(
        [
            {
                "post": p.content[:140],
                "creator": p.creator_name or "Unavailable",
                "platform": p.platform.value if p.platform else "Unavailable",
                "topic": p.topic or "Unavailable",
                "reactions": measured(p.reactions),
                "comments": measured(p.comments),
                "reposts": measured(p.reposts),
                "engagement score": measured(p.engagement_score, digits=3),
                "quality": measured(p.quality_score),
                "observed": f"{p.metrics_observed_at:%d %b %H:%M}"
                if p.metrics_observed_at
                else "Unavailable",
                "data": SAMPLE_LABEL if p.is_sample else "Measured",
                "link": p.source_url,
            }
            for p in posts
        ],
        hide_index=True,
        width="stretch",
        column_config={"link": st.column_config.LinkColumn("link", display_text="open")},
    )


def trends() -> None:
    st.title("Trend Intelligence")
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)  # stable cache key
    week = timedelta(days=TREND_DAYS)
    current = _topic_counts(now - week, now)
    previous = _topic_counts(now - 2 * week, now - week)
    st.subheader(f"Topics in research sources (last {TREND_DAYS} days vs the {TREND_DAYS} before)")
    st.dataframe(
        [
            {
                "topic": topic.value.replace("_", " "),
                "sources": current[topic],
                "previous period": previous[topic],
                "change": current[topic] - previous[topic],
            }
            # emerging first: the largest increase over the previous period
            for topic in sorted(ResearchTopic, key=lambda t: previous[t] - current[t])
        ],
        hide_index=True,
        width="stretch",
    )
    sections: list[tuple[str, CollectionMethod | None]] = [
        ("Trending repositories", CollectionMethod.GITHUB_API),
        ("New models and datasets", CollectionMethod.HUGGINGFACE_API),
        ("Papers", CollectionMethod.ARXIV_API),
        ("Releases and articles", CollectionMethod.RSS),
    ]
    for title, method in sections:
        st.subheader(title)
        _source_table(_sources(now - week, method))


def _source_table(sources: list[ContextSource]) -> None:
    if not sources:
        st.caption("Nothing collected in this period.")
        return
    st.dataframe(
        [
            {
                "title": s.title,
                "topic": (s.topic or "Unavailable").replace("_", " "),
                "research score": measured(s.research_score),
                "published": f"{s.publication_date:%d %b %Y}" if s.publication_date else "",
                "link": s.url,
            }
            for s in sources
        ],
        hide_index=True,
        width="stretch",
        column_config={"link": st.column_config.LinkColumn("link", display_text="open")},
    )


def creators() -> None:
    st.title("Creator Intelligence")
    st.caption("Creators found by the research engine on Bluesky and dev.to (D-017), by relevance.")
    page = st.number_input("Page", min_value=1, value=1, step=1)
    rows = _creators(page)
    if not rows:
        empty_state("No creators yet. Run scripts/run_research.py --part creators.")
    else:
        st.dataframe(
            [
                {
                    "creator": c.display_name,
                    "categories": ", ".join(sorted(c.categories)) or "Unavailable",
                    "relevance": measured(c.relevance_score),
                    "posts collected": c.post_count,
                    "access": c.access_status.value.replace("_", " "),
                    "last researched": f"{c.last_verified_at:%d %b %Y %H:%M}"
                    if c.last_verified_at
                    else "Unavailable",
                    "profile": c.profile_url,
                }
                for c in rows
            ],
            hide_index=True,
            width="stretch",
            column_config={"profile": st.column_config.LinkColumn("profile", display_text="open")},
        )
    _import()


def _import() -> None:
    st.subheader("Import research posts")
    st.caption(
        "Upload posts you are permitted to use, such as your own exports, as CSV or JSON. "
        f"Columns: {', '.join(sorted(FIELDS))}. Only `content` is required; metrics need "
        "`metrics_observed_at`."
    )
    upload = st.file_uploader("CSV or JSON file", type=["csv", "json"])
    if upload is None:
        return
    kind: Literal["csv", "json"] = "json" if upload.name.lower().endswith(".json") else "csv"
    try:
        preview: ImportPreview = parse_posts(upload.getvalue(), kind)
    except ValueError as exc:
        st.warning(str(exc), icon=":material/warning:")
        return
    st.write(f"{len(preview.posts)} valid rows, {len(preview.errors)} rejected.")
    for error in preview.errors:
        st.caption(error)
    if preview.posts and st.button("Import valid rows", type="primary"):
        email = runtime.signed_in_email()
        run_action(lambda: runtime.importer().import_posts(email, preview), "Imported")
