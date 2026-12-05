"""Content history (T8.8, plan.md §13 page 6): filtered in the database and paginated."""

from datetime import timedelta

import streamlit as st

from app.dashboard import runtime
from app.dashboard.components import SLOT_LABELS, STATUS_STYLE, empty_state, measured
from app.schemas.generation import ContentFormat
from app.schemas.post import PostStatus
from app.services.content_service import generation_date

PAGE_SIZE = 20
DEFAULT_DAYS = 30


def render() -> None:
    st.title("Content History")
    today = generation_date(runtime.settings())
    left, middle, right = st.columns(3)
    dates = left.date_input(
        "Generation dates", value=(today - timedelta(days=DEFAULT_DAYS), today), format="YYYY-MM-DD"
    )
    formats = middle.multiselect(
        "Category", list(ContentFormat), format_func=lambda f: f.value.replace("_", " ")
    )
    statuses = right.multiselect(
        "Status", list(PostStatus), format_func=lambda s: STATUS_STYLE[s][0]
    )
    bounds = list(dates) if isinstance(dates, tuple) else [dates]
    since, until = (bounds[0], bounds[-1]) if bounds else (today, today)
    page = st.number_input("Page", min_value=1, value=1, step=1)
    rows, total = runtime.reviews().history(
        statuses=statuses,
        formats=formats,
        since=since,
        until=until,
        offset=(page - 1) * PAGE_SIZE,
        limit=PAGE_SIZE,
    )
    if not rows:
        empty_state("No posts match these filters.")
        return
    st.caption(f"{total} posts · page {page} of {max(1, -(-total // PAGE_SIZE))}")
    st.dataframe(
        [
            {
                "date": r.generation_date,
                "slot": SLOT_LABELS[r.slot],
                "topic": r.topic,
                "format": r.content_format.value.replace("_", " ") if r.content_format else "",
                "status": STATUS_STYLE[r.status][0],
                "quality": measured(r.quality_score),
                "version": r.current_version,
            }
            for r in rows
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption("Open a post in the Approval Studio by choosing its generation date there.")
