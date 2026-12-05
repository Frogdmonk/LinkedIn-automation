from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import (
    InvalidStatusTransitionError,
    NotAuthorizedError,
    RepositoryError,
    ReviewConflictError,
)
from app.core.hashing import content_hash
from app.schemas.generation import ContentFormat, ImageChoice, ScheduledSlot, render_post_text
from app.schemas.post import PostStatus
from app.schemas.review import ApprovalView, ImageView, PostReview, PostVersionView
from app.services.approval_service import ApprovalService, PostEdit

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
ME = "Reviewer@Example.com "
TAGS = ["AIEngineering", "LLM", "AgenticAI"]
IMAGE = ImageView(
    id=uuid4(),
    provider="generated",
    license_code="original",
    image_url=None,
    landing_url=None,
    creator_name=None,
    attribution_text=None,
    svg_markup="<svg/>",
    width=1080,
    height=1350,
)


def post(status: PostStatus = PostStatus.PENDING_REVIEW, approved: bool = False) -> PostReview:
    text = render_post_text("Hook", "Body", "Takeaway", "Why?", TAGS)
    version = PostVersionView(
        version=1,
        hook="Hook",
        body="Body",
        takeaway="Takeaway",
        cta="Why?",
        hashtags=TAGS,
        content_hash=content_hash(text),
        edited_by=None,
        created_at=NOW,
    )
    approval = ApprovalView(
        id=uuid4(),
        approved_version=1,
        content_hash=version.content_hash,
        image_id=IMAGE.id,
        approved_by="reviewer@example.com",
        approved_at=NOW,
    )
    return PostReview(
        post_id=uuid4(),
        generation_date=date(2026, 12, 5),
        slot=ScheduledSlot.MORNING,
        topic="t",
        content_format=ContentFormat.TECHNICAL_EXPLAINER,
        research_summary={},
        status=status,
        quality_score=84,
        originality_score=99,
        quality_breakdown={},
        hook_type=None,
        structure=None,
        scheduled_for=None,
        version=version,
        image=IMAGE,
        sources=[],
        approval=approval if approved else None,
    )


class FakeStore:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.error = error

    def _call(self, name: str, actor: str, payload: Any = None) -> None:
        if self.error:
            raise self.error
        self.calls.append((name, actor, payload))

    def approve(self, post: PostReview, actor: str) -> UUID:
        self._call("approve", actor)
        return uuid4()

    def reject(self, post: PostReview, actor: str, reason: str) -> None:
        self._call("reject", actor, reason)

    def edit(self, post: PostReview, version: dict[str, Any], actor: str) -> int:
        self._call("edit", actor, version)
        return 2

    def change_image(self, post: PostReview, image: dict[str, Any], actor: str) -> UUID:
        self._call("change_image", actor, image)
        return uuid4()

    def schedule(self, post: PostReview, when: datetime, actor: str) -> None:
        self._call("schedule", actor, when)


def service(store: FakeStore) -> ApprovalService:
    return ApprovalService(store, frozenset({"reviewer@example.com"}), now=lambda: NOW)


def edit(**overrides: Any) -> PostEdit:
    fields: dict[str, Any] = {
        "hook": "Hook",
        "body": "Body",
        "takeaway": "Takeaway",
        "cta": "Why?",
        "hashtags": TAGS,
    }
    return PostEdit(**(fields | overrides))


class TestAuthorisation:
    @pytest.mark.parametrize("email", [None, "", "stranger@example.com"])
    def test_every_action_rechecks_the_allowlist(self, email: str | None) -> None:
        store = FakeStore()
        actions = [
            lambda: service(store).approve(email, post()),
            lambda: service(store).reject(email, post(), "no"),
            lambda: service(store).edit(email, post(), edit(hook="x")),
            lambda: service(store).schedule(email, post(PostStatus.APPROVED, True), NOW),
        ]
        for action in actions:
            with pytest.raises(NotAuthorizedError):
                action()
        assert store.calls == []

    def test_actor_is_normalised(self) -> None:
        store = FakeStore()
        service(store).approve(ME, post())
        assert store.calls == [("approve", "reviewer@example.com", None)]


class TestTransitions:
    def test_only_pending_posts_can_be_approved(self) -> None:
        with pytest.raises(InvalidStatusTransitionError):
            service(FakeStore()).approve(ME, post(PostStatus.PUBLISHED))

    def test_published_posts_cannot_be_edited_or_rejected(self) -> None:
        published = post(PostStatus.PUBLISHED)
        with pytest.raises(InvalidStatusTransitionError):
            service(FakeStore()).edit(ME, published, edit(hook="New"))
        with pytest.raises(InvalidStatusTransitionError):
            service(FakeStore()).reject(ME, published, "no")

    def test_reject_trims_the_reason(self) -> None:
        store = FakeStore()
        service(store).reject(ME, post(PostStatus.APPROVED, True), "  " + "x" * 600)
        assert len(store.calls[0][2]) == 500


class TestEdits:
    def test_edit_hashes_the_normalised_text(self) -> None:
        store = FakeStore()
        new = edit(hook=" New hook ", hashtags=["#AI", "ai", "LLM", "Agents"])
        assert service(store).edit(ME, post(PostStatus.APPROVED, True), new) == 2
        version = store.calls[0][2]
        assert version["hook"] == "New hook"
        assert version["hashtags"] == ["AI", "LLM", "Agents"]
        expected = render_post_text("New hook", "Body", "Takeaway", "Why?", ["AI", "LLM", "Agents"])
        assert version["content_hash"] == content_hash(expected)

    def test_unchanged_text_creates_no_version(self) -> None:
        store = FakeStore()
        assert service(store).edit(ME, post(), edit(hook=" Hook ")) == 1
        assert store.calls == []

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [({"hook": " "}, "cannot be empty"), ({"body": "x" * 3_100}, "LinkedIn allows")],
    )
    def test_invalid_edits(self, overrides: dict[str, str], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            service(FakeStore()).edit(ME, post(), edit(**overrides))


class TestImageAndSchedule:
    def test_change_image_sends_the_choice(self) -> None:
        store = FakeStore()
        photo = ImageChoice(
            provider="openverse",
            license_code="cc0",
            asset_id="a1",
            image_url="https://img.example/a.jpg",
            landing_url="https://openverse.org/a",
        )
        service(store).change_image(ME, post(PostStatus.SCHEDULED), photo)
        assert store.calls[0][2]["asset_id"] == "a1"

    def test_candidate_view_round_trips_to_a_choice(self) -> None:
        assert IMAGE.to_choice().svg_markup == "<svg/>"

    def test_schedule_requires_a_matching_approval_and_a_future_time(self) -> None:
        store = FakeStore()
        later = NOW + timedelta(hours=3)
        service(store).schedule(ME, post(PostStatus.APPROVED, True), later)
        assert store.calls == [("schedule", "reviewer@example.com", later)]
        with pytest.raises(ReviewConflictError, match="does not cover"):
            service(store).schedule(ME, post(PostStatus.APPROVED, False), later)
        naive = (NOW + timedelta(days=30)).replace(tzinfo=None)
        for bad in (NOW, naive):  # not in the future; no timezone
            with pytest.raises(ValueError, match="future"):
                service(store).schedule(ME, post(PostStatus.APPROVED, True), bad)

    def test_stale_approval_does_not_match(self) -> None:
        approved = post(PostStatus.APPROVED, True)
        other_image = approved.model_copy(
            update={"image": IMAGE.model_copy(update={"id": uuid4()})}
        )
        assert approved.approval_matches
        assert not other_image.approval_matches
        assert not post().approval_matches


@pytest.mark.parametrize(
    ("code", "expected"), [("PT409", ReviewConflictError), ("23505", RepositoryError)]
)
def test_database_conflicts_become_review_conflicts(code: str, expected: type[Exception]) -> None:
    store = FakeStore(RepositoryError("rejected", code=code))
    with pytest.raises(expected):
        service(store).approve(ME, post())
