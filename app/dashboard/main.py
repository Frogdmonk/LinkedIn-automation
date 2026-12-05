"""Dashboard entry point (T8.1): `uv run streamlit run app/dashboard/main.py`.

Access (D-010):
- Google sign-in (`st.login`, configured in Streamlit secrets [auth]).
- An `ALLOWED_EMAILS` allowlist, checked here on every run and again inside every
  mutating service call.

For local work without the OIDC client, `DASHBOARD_DEV_EMAIL` is accepted only when the
server is bound to loopback (`--server.address 127.0.0.1`).
"""

import streamlit as st

from app.core.exceptions import AppError, NotAuthorizedError
from app.dashboard import (
    agent_page,
    history,
    overview,
    research_pages,
    runtime,
    settings_page,
    studio,
)
from app.dashboard.components import show_error

st.set_page_config(
    page_title="LinkedIn Content Studio", page_icon=":material/edit_note:", layout="wide"
)


def _sign_in_page() -> None:
    st.title("LinkedIn Content Studio")
    if runtime.oidc_configured():
        st.write("Sign in with an allowed Google account to review posts.")
        st.button("Sign in with Google", on_click=st.login, type="primary")
    else:
        st.error(
            "Sign-in is not configured. Add an [auth] section (Google OIDC client) to the "
            "Streamlit secrets; see docs/DEPLOYMENT.md.",
            icon=":material/lock:",
        )


def main() -> None:
    try:
        settings = runtime.settings()
    except AppError as exc:
        show_error(exc)
        st.stop()
    email = runtime.signed_in_email()
    if email is None:
        _sign_in_page()
        st.stop()
    if email.lower() not in settings.allowed_email_set:
        show_error(NotAuthorizedError(f"{email} is not allowed"))
        if runtime.oidc_configured():
            st.button("Sign out", on_click=st.logout)
        st.stop()

    with st.sidebar:
        st.caption(f"Signed in as {email}")
        if runtime.local_development_identity():
            st.caption("Local development identity (loopback only)")
        elif runtime.oidc_configured():
            st.button("Sign out", on_click=st.logout)

    pages = st.navigation(
        [
            st.Page(studio.render, title="Approval Studio", icon=":material/edit_note:",
                    url_path="studio", default=True),
            st.Page(agent_page.render, title="Run agent", icon=":material/smart_toy:",
                    url_path="agent"),
            st.Page(overview.render, title="Overview", icon=":material/dashboard:",
                    url_path="overview"),
            st.Page(history.render, title="Content History", icon=":material/history:",
                    url_path="history"),
            st.Page(research_pages.top_research, title="Top Research",
                    icon=":material/science:", url_path="research"),
            st.Page(research_pages.trends, title="Trend Intelligence",
                    icon=":material/trending_up:", url_path="trends"),
            st.Page(research_pages.creators, title="Creator Intelligence",
                    icon=":material/groups:", url_path="creators"),
            st.Page(settings_page.render, title="Settings", icon=":material/settings:",
                    url_path="settings"),
        ]
    )  # fmt: skip
    try:
        pages.run()
    except AppError as exc:
        show_error(exc)


main()
