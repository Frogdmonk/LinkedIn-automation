"""Content Approval Studio (T8.4, plan.md §13 page 2): the primary page.

For each of the day's posts it answers plan.md §21's questions:
- what was generated, its topic, and why that topic was chosen;
- which sources support it;
- whether the checks pass;
- whether the image is relevant;
- whether the post is ready to publish.

Every action calls `ApprovalService`.
"""

from datetime import datetime, time
from functools import partial
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from app.dashboard import runtime
from app.dashboard.components import (
    SLOT_LABELS,
    image_preview,
    linkedin_preview,
    measured,
    png_from_svg,
    run_action,
    status_badge,
)
from app.images.render import EXPORT_SCALE
from app.schemas.generation import ImageChoice
from app.schemas.post import ALLOWED_TRANSITIONS, PostStatus
from app.schemas.review import PostReview
from app.services.approval_service import PostEdit
from app.services.content_service import generation_date
from app.services.review_support import review_checks

GRID_COLUMNS = 3


def _allows(post: PostReview, target: PostStatus) -> bool:
    """Whether the lifecycle allows the action: the transition table, never a UI copy."""
    return target in ALLOWED_TRANSITIONS[post.status]


def _editable(post: PostReview) -> bool:
    """Edits and image changes send a post (back) to review."""
    return post.status is PostStatus.PENDING_REVIEW or _allows(post, PostStatus.PENDING_REVIEW)


def render() -> None:
    settings = runtime.settings()
    st.title("Content Approval Studio")
    day = st.date_input("Generation date", value=generation_date(settings), format="YYYY-MM-DD")
    posts = runtime.reviews().posts_for_date(day)
    if not posts:
        st.info(
            f"No posts were generated for {day:%d %b %Y}. Scheduled runs create them at "
            "08:00 and 18:00 IST.",
            icon=":material/inbox:",
        )
        return
    for post in posts:
        with st.container(border=True):
            post_card(post)


def post_card(post: PostReview) -> None:
    """One post with everything a reviewer needs and every action (also used by the
    agent page for the post it just wrote)."""
    head, badge = st.columns([5, 1])
    head.subheader(f"{SLOT_LABELS[post.slot]} post: {post.topic}")
    with badge:
        status_badge(post.status)
    fmt = post.content_format.value.replace("_", " ") if post.content_format else "unknown format"
    st.caption(
        f"{fmt} · version {post.version.version} · quality "
        f"{measured(post.quality_score)}/100 · originality {measured(post.originality_score)}%"
    )
    rationale = post.research_summary.get("rationale")
    if rationale:
        st.markdown(f"**Why this topic:** {rationale}")

    text, visual = st.columns([3, 2], gap="large")
    with visual:
        image_preview(post.image)
    with text:
        linkedin_preview(post.version)
        _readiness(post)

    evidence, checks = st.columns(2, gap="large")
    with evidence:
        _sources(post)
    with checks:
        _checks(post)
    _actions(post)


def _readiness(post: PostReview) -> None:
    if post.status is PostStatus.PUBLISHED:
        st.success("Published.", icon=":material/public:")
    elif post.approval_matches:
        st.success(
            f"Approved by {post.approval.approved_by if post.approval else ''}: ready to "
            "publish. LinkedIn publishing is not connected yet, so copy the text and download "
            "the image below to post it manually.",
            icon=":material/task_alt:",
        )
    else:
        st.warning("Not approved: review and approve before publishing.", icon=":material/rule:")


def _sources(post: PostReview) -> None:
    st.markdown("**Research sources**")
    if not post.sources:
        st.caption("No sources: this is an explicitly opinion-based post.")
    for source in post.sources:
        published = f" · {source.publication_date:%d %b %Y}" if source.publication_date else ""
        st.markdown(f"- [{source.title}]({source.url}){published}")
    facts = post.research_summary.get("facts", [])
    if facts:
        with st.expander(f"Facts in the research brief ({len(facts)})"):
            for fact in facts:
                st.markdown(f"- {fact.get('statement', '')}")


def _checks(post: PostReview) -> None:
    st.markdown("**Quality and factuality**")
    if post.quality_breakdown:
        st.dataframe(
            [
                {"criterion": k.replace("_", " "), "score": v}
                for k, v in post.quality_breakdown.items()
            ],
            hide_index=True,
            width="stretch",
        )
    issues = review_checks(post)
    if issues:
        for issue in issues:
            st.warning(issue, icon=":material/warning:")
    else:
        st.caption("The current text passes the grounding and writing checks.")


def _actions(post: PostReview) -> None:
    service = runtime.approvals()
    email = runtime.signed_in_email()
    approve, reject, schedule = st.columns(3)
    if approve.button(
        "Approve",
        key=f"approve-{post.post_id}",
        type="primary",
        disabled=not _allows(post, PostStatus.APPROVED),
        help="Approves this exact text and image. Any later edit needs a new approval.",
    ):
        run_action(lambda: service.approve(email, post), "Approved")

    with reject.popover("Reject", disabled=not _allows(post, PostStatus.REJECTED)):
        reason = st.text_input("Reason", key=f"reason-{post.post_id}")
        if st.button("Confirm rejection", key=f"reject-{post.post_id}"):
            run_action(lambda: service.reject(email, post, reason), "Rejected")

    with schedule.popover("Schedule reminder", disabled=not post.approval_matches):
        zone = ZoneInfo(runtime.settings().content_timezone)
        today = generation_date(runtime.settings())
        day = st.date_input("Day", value=today, min_value=today, key=f"sday-{post.post_id}")
        at = st.time_input("Time", value=time(9, 0), key=f"stime-{post.post_id}")
        st.caption("A reminder only: publishing still needs your click (D-004).")
        if st.button("Save reminder", key=f"schedule-{post.post_id}"):
            when = datetime.combine(day, at, tzinfo=zone)
            run_action(lambda: service.schedule(email, post, when), "Reminder saved")

    if _editable(post):
        _edit(post, email)
        _change_image(post, email)
    _manual_publish(post)


def _edit(post: PostReview, email: str | None) -> None:
    v = post.version
    with st.expander("Edit text"), st.form(f"edit-{post.post_id}-{v.version}"):
        hook = st.text_area("Hook", v.hook, height=68)
        body = st.text_area("Body", v.body, height=280)
        takeaway = st.text_input("Takeaway", v.takeaway or "")
        cta = st.text_input("Closing question", v.cta or "")
        tags = st.text_input("Hashtags (comma-separated)", ", ".join(v.hashtags))
        st.caption("Saving creates a new version. An existing approval is revoked.")
        if st.form_submit_button("Save new version"):
            edit = PostEdit(hook, body, takeaway, cta, [t for t in tags.split(",") if t.strip()])
            run_action(lambda: runtime.approvals().edit(email, post, edit), "Saved")


def _change_image(post: PostReview, email: str | None) -> None:
    service = runtime.approvals()
    with st.expander("Change image"):
        st.markdown("**Earlier images for this post**")
        candidates = runtime.reviews().candidates(post.post_id)
        for column, candidate in zip(_grid(len(candidates)), candidates, strict=True):
            with column:
                image_preview(candidate.image)
                current = post.image is not None and candidate.image.id == post.image.id
                if st.button(
                    "In use" if current else "Use this",
                    key=f"cand-{post.post_id}-{candidate.image.id}",
                    disabled=current,
                ):
                    choice = candidate.image.to_choice()
                    run_action(partial(service.change_image, email, post, choice), "Image changed")

        st.markdown("**Search CC0 / public-domain photos (Openverse)**")
        query = st.text_input(
            "Short phrases, comma-separated", key=f"q-{post.post_id}", placeholder="server room"
        )
        found_key = f"photos-{post.post_id}"
        if st.button("Search", key=f"search-{post.post_id}") and query:
            with st.spinner("Searching and checking photos..."):
                st.session_state[found_key] = runtime.photo_finder().find(query)
        found: list[ImageChoice] = st.session_state.get(found_key, [])
        if found_key in st.session_state and not found:
            st.caption("No valid photo matched. Try shorter, concrete nouns.")
        if found:
            st.caption(
                "Photos showing people or brands are filtered by their titles and tags, which "
                "is not exhaustive: use a photo only if it shows no identifiable person or logo."
            )
        for i, (column, photo) in enumerate(zip(_grid(len(found)), found, strict=True)):
            with column:
                st.image(photo.image_url or "", width="stretch")
                st.caption(f"{photo.attribution_text or ''} · {photo.license_code.upper()}")
                if st.button("Use this photo", key=f"photo-{post.post_id}-{i}"):
                    run_action(partial(service.change_image, email, post, photo), "Image changed")


def _grid(count: int, per_row: int = GRID_COLUMNS) -> list[DeltaGenerator]:
    """Columns for `count` items, `per_row` to a row."""
    cells: list[DeltaGenerator] = []
    for start in range(0, count, per_row):
        cells.extend(st.columns(per_row)[: min(per_row, count - start)])
    return cells


def _manual_publish(post: PostReview) -> None:
    with st.expander("Copy text and image"):
        st.code(post.version.rendered_text(), language=None, wrap_lines=True)
        if post.image and post.image.svg_markup:
            st.download_button(
                "Download image (PNG)",
                data=png_from_svg(post.image.svg_markup, EXPORT_SCALE),
                file_name=f"post-{post.generation_date}-{post.slot.value}.png",
                mime="image/png",
                key=f"png-{post.post_id}",
            )
        elif post.image and post.image.landing_url:
            st.link_button("Open the photo's source page", post.image.landing_url)
