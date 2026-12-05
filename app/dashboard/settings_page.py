"""Settings (T8.9, plan.md §13 page 7): configuration and connection status.

Credentials are reported only as configured or missing; no part of a secret is ever
rendered.
"""

import streamlit as st

from app.core.config import Feature
from app.core.exceptions import AppError
from app.dashboard import runtime

# plan.md §14: GitHub Actions cron runs in UTC.
SCHEDULE = [
    ("Morning generation", "08:00 IST", "30 2 * * *"),
    ("Evening generation", "18:00 IST", "30 12 * * *"),
]


def _state(ok: bool) -> str:
    return "Configured" if ok else "Missing"


def render() -> None:
    settings = runtime.settings()
    features = settings.features
    st.title("Settings")

    st.subheader("Providers")
    st.dataframe(
        [
            {
                "service": "Groq (primary LLM)",
                "status": _state(features[Feature.LLM_PRIMARY]),
                "detail": settings.groq_model,
            },
            {
                "service": "OpenRouter (fallback LLM)",
                "status": _state(features[Feature.LLM_FALLBACK]),
                "detail": settings.openrouter_model or "no model set",
            },
            {
                "service": "Openverse (photos)",
                "status": "No key required",
                "detail": "CC0 and public-domain photos only (D-015)",
            },
            {
                "service": "LinkedIn",
                "status": "Not connected",
                "detail": "Publishing is set up in Phase 9; post manually meanwhile",
            },
            {
                "service": "Supabase",
                "status": _state(features[Feature.DATABASE]),
                "detail": _database_status(),
            },
        ],
        hide_index=True,
        width="stretch",
    )

    st.subheader("Generation")
    st.dataframe(
        [{"run": run, "local time": local, "cron (UTC)": cron} for run, local, cron in SCHEDULE],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        f"Generation date timezone: {settings.content_timezone} · minimum quality score "
        f"{settings.quality_min_score:.0f} · originality limit "
        f"{settings.originality_max_similarity:.2f} · diversity window "
        f"{settings.content_diversity_days} days"
    )

    st.subheader("Daily LLM budgets")
    st.caption(
        f"Groq: {settings.groq_daily_request_limit} requests/day (provider limits: 1,000 "
        f"requests and 200,000 tokens per day, D-021) · OpenRouter: "
        f"{settings.openrouter_daily_request_limit} requests/day. Today's usage is on the "
        "Overview page."
    )


def _database_status() -> str:
    try:
        runtime.insights().corpus_size()
    except AppError as exc:
        return exc.user_message
    return "Connected"
