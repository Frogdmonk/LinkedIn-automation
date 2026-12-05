"""The dashboard shell's access gate (D-010), runtime wiring, review helpers and the
research import parser."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, FetchError, NotAuthorizedError
from app.dashboard import runtime
from app.database.repositories.research import InsertResult
from app.schemas.generation import ImageChoice, ScheduledSlot
from app.schemas.image import PhotoCandidate
from app.schemas.post import PostStatus
from app.schemas.research import PostAccessMethod
from app.services.approval_service import ApprovalService
from app.services.import_service import (
    MAX_IMPORT_ROWS,
    ImportService,
    parse_posts,
)
from app.services.review_support import PhotoFinder, review_checks
from tests.unit.test_dashboard import FakeReviews, post

pytestmark = pytest.mark.unit

ME = "reviewer@example.com"
# A test input, not a bind: the all-interfaces address must never enable the local identity.
ALL_INTERFACES = "0.0.0.0"  # noqa: S104
MAIN = str(Path(__file__).parents[2] / "app" / "dashboard" / "main.py")


# ---------------------------------------------------------------- shell
def shell(
    monkeypatch: pytest.MonkeyPatch,
    *,
    email: str | None,
    oidc: bool = False,
    dev: str | None = None,
    settings_error: bool = False,
    reviews: FakeReviews | None = None,
) -> AppTest:
    monkeypatch.setenv("ALLOWED_EMAILS", ME)
    settings = Settings(_env_file=None)

    def load() -> Settings:
        if settings_error:
            raise ConfigurationError("bad")
        return settings

    monkeypatch.setattr(runtime, "settings", load)
    monkeypatch.setattr(runtime, "signed_in_email", lambda: email)
    monkeypatch.setattr(runtime, "oidc_configured", lambda: oidc)
    monkeypatch.setattr(runtime, "local_development_identity", lambda: dev)
    monkeypatch.setattr(runtime, "reviews", lambda: reviews or FakeReviews([]))
    return AppTest.from_file(MAIN, default_timeout=30).run()


def labels(at: AppTest) -> list[str]:
    return [b.label for b in at.button]


def test_configuration_errors_are_shown_sanitised(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email=ME, settings_error=True)
    assert at.error[0].value == "The application is not configured correctly."


def test_signed_out_with_google_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email=None, oidc=True)
    assert "Sign in with Google" in labels(at)
    assert not at.title or at.title[0].value == "LinkedIn Content Studio"


def test_signed_out_without_sign_in_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email=None)
    assert "Sign-in is not configured" in at.error[0].value


def test_a_signed_in_stranger_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email="stranger@example.com", oidc=True)
    assert at.error[0].value == NotAuthorizedError.default_user_message
    assert labels(at) == ["Sign out"]


def test_allowed_reviewer_reaches_the_studio(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email=ME, oidc=True)
    assert at.title[0].value == "Content Approval Studio"
    assert "Sign out" in [b.label for b in at.sidebar.button]


def test_local_identity_is_labelled(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email=ME, dev=ME)
    assert any("Local development identity" in c.value for c in at.sidebar.caption)


def test_page_errors_are_caught_by_the_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken(FakeReviews):
        def posts_for_date(self, day: Any) -> Any:
            raise FetchError("boom")

    at = shell(monkeypatch, email=ME, dev=ME, reviews=Broken([]))
    assert at.error[0].value == FetchError.default_user_message


# ---------------------------------------------------------------- runtime
@pytest.fixture
def dev_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("ALLOWED_EMAILS", ME)
    monkeypatch.setenv("DASHBOARD_DEV_EMAIL", ME)
    settings = Settings(_env_file=None)
    monkeypatch.setattr(runtime, "settings", lambda: settings)
    return settings


@pytest.mark.parametrize(
    ("address", "expected"),
    [("127.0.0.1", ME), ("localhost", ME), (ALL_INTERFACES, None), (None, None)],
)
def test_local_identity_only_on_loopback(
    monkeypatch: pytest.MonkeyPatch,
    dev_settings: Settings,
    address: str | None,
    expected: str | None,
) -> None:
    monkeypatch.setattr(runtime.st, "get_option", lambda name: address)
    assert runtime.local_development_identity() == expected


class FakeUser:
    def __init__(self, logged_in: bool, email: str | None) -> None:
        self.is_logged_in = logged_in
        self._email = email

    def get(self, key: str) -> str | None:
        return self._email


@pytest.mark.parametrize(
    ("secrets", "user", "expected"),
    [
        ({"auth": {}}, FakeUser(True, ME), ME),
        ({"auth": {}}, FakeUser(True, None), None),
        ({"auth": {}}, FakeUser(False, ME), None),
        ({}, FakeUser(True, ME), None),
    ],
)
def test_signed_in_email_through_google(
    monkeypatch: pytest.MonkeyPatch,
    dev_settings: Settings,
    secrets: dict[str, Any],
    user: FakeUser,
    expected: str | None,
) -> None:
    monkeypatch.setattr(runtime.st, "get_option", lambda name: ALL_INTERFACES)
    monkeypatch.setattr(runtime.st, "secrets", secrets)
    monkeypatch.setattr(runtime.st, "user", user)
    assert runtime.signed_in_email() == expected


def test_local_identity_wins_on_loopback(
    monkeypatch: pytest.MonkeyPatch, dev_settings: Settings
) -> None:
    monkeypatch.setattr(runtime.st, "get_option", lambda name: "127.0.0.1")
    assert runtime.signed_in_email() == ME


def test_missing_secrets_file_means_no_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    class NoSecrets:
        def __contains__(self, key: str) -> bool:
            raise FileNotFoundError("no secrets.toml")

    monkeypatch.setattr(runtime.st, "secrets", NoSecrets())
    assert not runtime.oidc_configured()


def test_services_are_wired(monkeypatch: pytest.MonkeyPatch, dev_settings: Settings) -> None:
    monkeypatch.setattr(runtime, "create_supabase_client", lambda settings: object())
    monkeypatch.setattr(runtime, "load_settings", lambda: dev_settings)
    runtime._client.clear()
    runtime._http.clear()
    try:
        assert isinstance(runtime.approvals(), ApprovalService)
        for factory in (
            runtime.reviews,
            runtime.insights,
            runtime.usage,
            runtime.creators,
            runtime.research,
            runtime.importer,
            runtime.photo_finder,
            runtime.on_demand_agent,
        ):
            assert factory() is not None
    finally:
        runtime._client.clear()
        runtime._http.clear()


def test_settings_are_loaded_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def load() -> Settings:
        calls.append(1)
        return Settings(_env_file=None)

    monkeypatch.setattr(runtime, "load_settings", load)
    runtime.settings.clear()
    try:
        assert runtime.settings() is runtime.settings()
        assert calls == [1]
    finally:
        runtime.settings.clear()


# ---------------------------------------------------------------- review helpers
def test_review_checks_flag_problems_in_the_current_text() -> None:
    clean = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
    marked = clean.model_copy(
        update={"version": clean.version.model_copy(update={"body": "It ran (F0). We built it."})}
    )
    issues = review_checks(marked)
    assert any("citation markers" in i for i in issues)
    assert any("own experience" in i for i in issues)
    assert review_checks(clean.model_copy(update={"content_format": None})) == []


class FakeSearch:
    def __init__(self, result: list[PhotoCandidate] | Exception) -> None:
        self.result = result
        self.phrases: list[str] = []

    def search(self, phrases: Sequence[str]) -> list[PhotoCandidate]:
        self.phrases = list(phrases)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class OnlyValid:
    def problem(self, image: ImageChoice) -> str | None:
        return None if image.asset_id != "bad" else "broken"


def candidate(asset: str) -> PhotoCandidate:
    return PhotoCandidate(
        asset_id=asset,
        image_url=f"https://img.example/{asset}.jpg",
        landing_url="https://openverse.org/x",
        license_code="cc0",
        title=None,
        creator_name=None,
        attribution_text=None,
        width=1600,
        height=900,
        relevance_score=80,
    )


def test_photo_finder_offers_only_valid_photos() -> None:
    search = FakeSearch([candidate("bad"), *[candidate(f"a{i}") for i in range(8)]])
    found = PhotoFinder(search, OnlyValid()).find(" server room, rack ,, a, b ")
    assert search.phrases == ["server room", "rack", "a"]
    assert [p.asset_id for p in found] == [f"a{i}" for i in range(6)]
    assert PhotoFinder(search, OnlyValid()).find(" , ") == []
    assert PhotoFinder(FakeSearch(FetchError("down")), OnlyValid()).find("server") == []


# ---------------------------------------------------------------- import
def test_csv_rows_are_validated_one_by_one() -> None:
    data = (
        b"content,reactions,metrics_observed_at,source_url,platform\n"
        b"Good post,5,2026-12-01T10:00:00Z,https://example.com/p,bluesky\n"
        b"Metrics without time,5,,,\n"
        b",,,,\n"
    )
    preview = parse_posts(data, "csv")
    assert [p.content for p in preview.posts] == ["Good post"]
    assert preview.posts[0].access_method is PostAccessMethod.CSV_IMPORT
    assert preview.errors[0].startswith("Row 2: ")
    assert "content" in preview.errors[1]


def test_json_import_and_unknown_columns() -> None:
    rows = [{"content": "From JSON", "topic": "agentic_ai"}, {"content": "x", "password": "y"}]
    preview = parse_posts(json.dumps(rows).encode(), "json")
    assert preview.posts[0].access_method is PostAccessMethod.JSON_IMPORT
    assert preview.errors == ["Row 2: unknown columns ['password']"]


@pytest.mark.parametrize(
    ("data", "kind", "message"),
    [
        (b"x" * 2_000_001, "csv", "larger than"),
        (b'{"content": "x"}', "json", "list of objects"),
        (b"\xff\xfe", "csv", "could not be read"),
        (json.dumps([{"content": "x"}] * (MAX_IMPORT_ROWS + 1)).encode(), "json", "At most"),
    ],
)
def test_unusable_files(data: bytes, kind: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_posts(data, kind)


class FakeWriter:
    def __init__(self) -> None:
        self.saved: list[Any] = []

    def insert_new_posts(self, posts: list[Any]) -> InsertResult:
        self.saved.extend(posts)
        return InsertResult(submitted=len(posts), inserted=len(posts))


def test_import_requires_an_allowed_reviewer() -> None:
    writer = FakeWriter()
    preview = parse_posts(b"content\nA post\n", "csv")
    service = ImportService(writer, frozenset({ME}))
    with pytest.raises(NotAuthorizedError):
        service.import_posts("stranger@example.com", preview)
    assert service.import_posts(" Reviewer@Example.com", preview).inserted == 1
    assert writer.saved[0].content == "A post"


def test_stranger_without_google_has_no_sign_out(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email="stranger@example.com")
    assert labels(at) == []


def test_reviewer_without_session_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    at = shell(monkeypatch, email=ME)
    assert at.title[0].value == "Content Approval Studio"
    assert [b.label for b in at.sidebar.button] == []


def test_photo_finder_returns_fewer_than_the_maximum() -> None:
    found = PhotoFinder(FakeSearch([candidate("a1"), candidate("bad")]), OnlyValid()).find("x")
    assert [p.asset_id for p in found] == ["a1"]
