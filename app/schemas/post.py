"""Generated-post lifecycle (plan.md §11).

The transition table is the single source of truth for which status changes are legal.
Whether an approval is still *valid* (its hash matches the current text and image) is
checked by the approval service. This module only governs the status graph.
"""

from enum import StrEnum
from types import MappingProxyType

from app.core.exceptions import InvalidStatusTransitionError


class PostStatus(StrEnum):
    GENERATING = "generating"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SCHEDULED = "scheduled"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"
    ARCHIVED = "archived"


_S = PostStatus

ALLOWED_TRANSITIONS: MappingProxyType[PostStatus, frozenset[PostStatus]] = MappingProxyType(
    {
        # Generation either produces a reviewable draft or fails.
        _S.GENERATING: frozenset({_S.PENDING_REVIEW, _S.FAILED}),
        # A reviewer approves, rejects, regenerates or archives.
        _S.PENDING_REVIEW: frozenset({_S.APPROVED, _S.REJECTED, _S.GENERATING, _S.ARCHIVED}),
        # An edit after approval sends the post back to review (approval invalidated).
        _S.APPROVED: frozenset(
            {_S.PENDING_REVIEW, _S.SCHEDULED, _S.PUBLISHING, _S.REJECTED, _S.ARCHIVED}
        ),
        _S.REJECTED: frozenset({_S.PENDING_REVIEW, _S.GENERATING, _S.ARCHIVED}),
        _S.SCHEDULED: frozenset({_S.PUBLISHING, _S.APPROVED, _S.PENDING_REVIEW, _S.ARCHIVED}),
        # A post leaves `publishing` only once the outcome is confirmed. An uncertain outcome
        # stays in `publishing` until reconciled with LinkedIn (CLAUDE.md §23).
        _S.PUBLISHING: frozenset({_S.PUBLISHED, _S.FAILED}),
        _S.PUBLISHED: frozenset({_S.ARCHIVED}),
        # A failed publish can return to `approved` for a retry. The approval service must
        # still confirm the approval hash before publishing again.
        _S.FAILED: frozenset({_S.APPROVED, _S.PENDING_REVIEW, _S.GENERATING, _S.ARCHIVED}),
        _S.ARCHIVED: frozenset(),
    }
)


def ensure_transition(current: PostStatus, target: PostStatus) -> None:
    """Raise if moving a post from `current` to `target` is not allowed."""
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStatusTransitionError(
            f"Illegal post status transition {current.value} -> {target.value}"
        )
