"""Shared dashboard components (T8.2): status badges, measured-or-unavailable values,
sanitised errors, the LinkedIn-style preview and image rendering."""

import html
from collections.abc import Callable
from typing import Literal

import streamlit as st

from app.core.exceptions import AppError
from app.images.render import render_png
from app.schemas.generation import ScheduledSlot
from app.schemas.post import PostStatus
from app.schemas.review import ImageView, PostVersionView

type BadgeColor = Literal["red", "orange", "yellow", "blue", "green", "violet", "gray", "primary"]

# Every status has its own colour and icon pair (plan.md §13: clearly distinguishable).
STATUS_STYLE: dict[PostStatus, tuple[str, BadgeColor, str]] = {
    PostStatus.GENERATING: ("Generating", "gray", ":material/hourglass_top:"),
    PostStatus.PENDING_REVIEW: ("Pending review", "orange", ":material/rate_review:"),
    PostStatus.APPROVED: ("Approved", "blue", ":material/check_circle:"),
    PostStatus.REJECTED: ("Rejected", "red", ":material/block:"),
    PostStatus.SCHEDULED: ("Scheduled", "violet", ":material/event:"),
    PostStatus.PUBLISHING: ("Publishing", "yellow", ":material/sync:"),
    PostStatus.PUBLISHED: ("Published", "green", ":material/public:"),
    PostStatus.FAILED: ("Failed", "red", ":material/error:"),
    PostStatus.ARCHIVED: ("Archived", "gray", ":material/inventory_2:"),
}
UNAVAILABLE = "Unavailable"
SLOT_LABELS = {
    ScheduledSlot.MORNING: "Morning",
    ScheduledSlot.EVENING: "Evening",
    ScheduledSlot.ON_DEMAND: "On-demand",
}
PREVIEW_STYLE = (
    "background:#fff;color:#191919;border:1px solid #e0dfdc;border-radius:8px;"
    "padding:16px;font:14px/1.45 -apple-system,'Segoe UI',Roboto,sans-serif;"
    "white-space:pre-wrap;word-wrap:break-word"
)


def status_badge(status: PostStatus) -> None:
    label, color, icon = STATUS_STYLE[status]
    st.badge(label, color=color, icon=icon)


def measured(value: float | None, *, suffix: str = "", digits: int = 0) -> str:
    """A measured value, or an explicit "Unavailable": never a zero standing in for
    missing data (CLAUDE.md §4)."""
    return UNAVAILABLE if value is None else f"{value:,.{digits}f}{suffix}"


def show_error(exc: AppError) -> None:
    """Only the sanitised user message is shown; details stay in the logs."""
    st.error(exc.user_message, icon=":material/error:")


def run_action(action: Callable[[], object], success: str) -> None:
    """Run a service action; on success refresh cached reads and rerun the page."""
    try:
        action()
    except AppError as exc:
        show_error(exc)
        return
    except ValueError as exc:  # input validation from the service, written for users
        st.warning(str(exc), icon=":material/warning:")
        return
    st.cache_data.clear()
    st.toast(success, icon=":material/check:")
    st.rerun()


def empty_state(message: str) -> None:
    st.info(message, icon=":material/inbox:")


def linkedin_preview(version: PostVersionView) -> None:
    """The post as LinkedIn lays it out: plain text, line breaks kept. Escaped, because
    the text came from a model or an editor."""
    st.html(f'<div style="{PREVIEW_STYLE}">{html.escape(version.rendered_text())}</div>')


@st.cache_data(max_entries=32, show_spinner=False)
def png_from_svg(svg_markup: str, scale: float = 1.0) -> bytes:
    return render_png(svg_markup, scale=scale)


def image_preview(image: ImageView | None) -> None:
    if image is None:
        st.warning("This post has no image.", icon=":material/hide_image:")
        return
    if image.svg_markup:
        st.image(png_from_svg(image.svg_markup), width="stretch")
        st.caption("Original graphic generated from the post (licence: original)")
        return
    if image.image_url:
        st.image(image.image_url, width="stretch")
    credit = image.attribution_text or f"Photo by {image.creator_name or 'unknown'}"
    licence = (image.license_code or "").upper()
    st.caption(f"{credit} · {licence} · [source]({image.landing_url})")
