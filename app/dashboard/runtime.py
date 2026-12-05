"""Dashboard runtime: shared services (created once per server process) and the signed-in
reviewer (D-010).

Only connections and services are cached here (`st.cache_resource`). Secrets stay inside
`Settings`, and approval mutations are never cached.
"""

import httpx
import streamlit as st
from supabase import Client

from app.core.config import Settings, load_settings
from app.core.http import create_http_client
from app.database.client import create_supabase_client
from app.database.repositories.creators import CreatorRepository
from app.database.repositories.insights import InsightsRepository
from app.database.repositories.research import ResearchRepository
from app.database.repositories.review import ReviewRepository
from app.database.repositories.usage import UsageRepository
from app.images.image_validator import ImageValidator
from app.images.openverse import OpenverseClient
from app.services.approval_service import ApprovalService
from app.services.import_service import ImportService
from app.services.on_demand_service import OnDemandAgent
from app.services.review_support import PhotoFinder

HTTP_TIMEOUT_SECONDS = 30.0
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


@st.cache_resource
def settings() -> Settings:
    return load_settings()


@st.cache_resource
def _client() -> Client:
    return create_supabase_client(settings())


@st.cache_resource
def _http() -> httpx.Client:
    return create_http_client(HTTP_TIMEOUT_SECONDS)


def reviews() -> ReviewRepository:
    return ReviewRepository(_client())


def insights() -> InsightsRepository:
    return InsightsRepository(_client())


def usage() -> UsageRepository:
    return UsageRepository(_client())


def creators() -> CreatorRepository:
    return CreatorRepository(_client())


def research() -> ResearchRepository:
    return ResearchRepository(_client())


def approvals() -> ApprovalService:
    return ApprovalService(reviews(), settings().allowed_email_set)


def importer() -> ImportService:
    return ImportService(research(), settings().allowed_email_set)


def on_demand_agent() -> OnDemandAgent:
    return OnDemandAgent(settings())


def photo_finder() -> PhotoFinder:
    return PhotoFinder(OpenverseClient(_http()), ImageValidator(_http()))


def local_development_identity() -> str | None:
    """`DASHBOARD_DEV_EMAIL`, honoured only when the server listens on loopback. That is
    server configuration, not request data, and a loopback server is unreachable from other
    machines, so no request can claim this identity remotely."""
    address = st.get_option("server.address")
    email = settings().dashboard_dev_email
    return email if email and address in LOOPBACK else None


def oidc_configured() -> bool:
    """`st.login` needs an [auth] section in Streamlit secrets."""
    try:
        return "auth" in st.secrets
    except FileNotFoundError:
        return False


def signed_in_email() -> str | None:
    identity = local_development_identity()
    if identity:
        return identity
    if oidc_configured() and st.user.is_logged_in:
        email = st.user.get("email")
        return str(email) if email else None
    return None
