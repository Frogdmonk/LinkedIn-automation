import itertools

import pytest

from app.core.exceptions import InvalidStatusTransitionError
from app.schemas.post import ALLOWED_TRANSITIONS, PostStatus, ensure_transition

pytestmark = pytest.mark.unit

S = PostStatus


def test_every_status_has_a_transition_entry() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(PostStatus)


def test_status_values_match_plan() -> None:
    assert {s.value for s in PostStatus} == {
        "generating",
        "pending_review",
        "approved",
        "rejected",
        "scheduled",
        "publishing",
        "published",
        "failed",
        "archived",
    }


@pytest.mark.parametrize(
    ("current", "target"),
    [(c, t) for c, targets in ALLOWED_TRANSITIONS.items() for t in targets],
)
def test_allowed_transitions_pass(current: PostStatus, target: PostStatus) -> None:
    ensure_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [(c, t) for c, t in itertools.product(PostStatus, repeat=2) if t not in ALLOWED_TRANSITIONS[c]],
)
def test_forbidden_transitions_raise(current: PostStatus, target: PostStatus) -> None:
    with pytest.raises(InvalidStatusTransitionError):
        ensure_transition(current, target)


@pytest.mark.parametrize("status", [S.GENERATING, S.PENDING_REVIEW, S.REJECTED, S.FAILED])
def test_publishing_requires_approval_first(status: PostStatus) -> None:
    """plan.md §11: never publish while pending review (or from any unapproved state)."""
    with pytest.raises(InvalidStatusTransitionError):
        ensure_transition(status, S.PUBLISHING)


def test_published_requires_publishing_step() -> None:
    """A post is never marked published merely because a request was sent."""
    sources = {c for c, targets in ALLOWED_TRANSITIONS.items() if S.PUBLISHED in targets}
    assert sources == {S.PUBLISHING}


def test_edit_after_approval_returns_to_review() -> None:
    ensure_transition(S.APPROVED, S.PENDING_REVIEW)
    ensure_transition(S.SCHEDULED, S.PENDING_REVIEW)


def test_archived_is_terminal() -> None:
    assert ALLOWED_TRANSITIONS[S.ARCHIVED] == frozenset()


def test_no_self_transitions() -> None:
    for status, targets in ALLOWED_TRANSITIONS.items():
        assert status not in targets
