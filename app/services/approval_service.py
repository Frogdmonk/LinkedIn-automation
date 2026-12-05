"""Approval service (T8.10, plan.md §11): every review action the dashboard can take.

Each action:
1. checks the actor against the allowlist again, so the page check is never the only
   gate (D-010);
2. checks the status transition against `app/schemas/post.py`;
3. calls one atomic database function (migration 0008), passing the status and version
   the reviewer saw. A database conflict (SQLSTATE PT409) becomes `ReviewConflictError`:
   the reviewer reloads instead of overwriting newer content.

An approval covers one version's exact text hash and one image. Editing the text or
changing the image revokes it, so the post must be approved again before publishing.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar
from uuid import UUID

from app.agents.content_generation import normalise_hashtags
from app.core.exceptions import NotAuthorizedError, RepositoryError, ReviewConflictError
from app.core.hashing import content_hash
from app.schemas.generation import ImageChoice, render_post_text
from app.schemas.post import PostStatus, ensure_transition
from app.schemas.review import PostReview

CONFLICT_CODES = frozenset({"PT409", "PT404"})
MAX_POST_CHARS = 3_000  # LinkedIn's limit for a post's text
MAX_REASON_CHARS = 500
T = TypeVar("T")


class ReviewStore(Protocol):
    def approve(self, post: PostReview, actor: str) -> UUID: ...

    def reject(self, post: PostReview, actor: str, reason: str) -> None: ...

    def edit(self, post: PostReview, version: dict[str, Any], actor: str) -> int: ...

    def change_image(self, post: PostReview, image: dict[str, Any], actor: str) -> UUID: ...

    def schedule(self, post: PostReview, when: datetime, actor: str) -> None: ...


@dataclass(frozen=True, slots=True)
class PostEdit:
    hook: str
    body: str
    takeaway: str
    cta: str
    hashtags: list[str]

    def normalised(self) -> "PostEdit":
        return PostEdit(
            hook=self.hook.strip(),
            body=self.body.strip(),
            takeaway=self.takeaway.strip(),
            cta=self.cta.strip(),
            hashtags=normalise_hashtags(self.hashtags),
        )

    def rendered_text(self) -> str:
        return render_post_text(self.hook, self.body, self.takeaway, self.cta, self.hashtags)


class ApprovalService:
    def __init__(
        self,
        store: ReviewStore,
        allowed_emails: frozenset[str],
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._allowed = allowed_emails
        self._now = now

    def _actor(self, email: str | None) -> str:
        actor = (email or "").strip().lower()
        if not actor or actor not in self._allowed:
            raise NotAuthorizedError(f"{actor or 'anonymous'} is not on the allowlist")
        return actor

    @staticmethod
    def _atomic(action: Callable[[], T]) -> T:
        try:
            return action()
        except RepositoryError as exc:
            if exc.code in CONFLICT_CODES:
                raise ReviewConflictError(str(exc)) from None
            raise

    @staticmethod
    def _to_review(post: PostReview) -> None:
        """Edits and image changes send the post back to review."""
        if post.status is not PostStatus.PENDING_REVIEW:
            ensure_transition(post.status, PostStatus.PENDING_REVIEW)

    def approve(self, email: str | None, post: PostReview) -> UUID:
        actor = self._actor(email)
        ensure_transition(post.status, PostStatus.APPROVED)
        return self._atomic(lambda: self._store.approve(post, actor))

    def reject(self, email: str | None, post: PostReview, reason: str) -> None:
        actor = self._actor(email)
        ensure_transition(post.status, PostStatus.REJECTED)
        self._atomic(lambda: self._store.reject(post, actor, reason.strip()[:MAX_REASON_CHARS]))

    def edit(self, email: str | None, post: PostReview, edit: PostEdit) -> int:
        """Save the edit as the next version. Returns the version now current; an edit
        that changes nothing creates no version and keeps any approval."""
        actor = self._actor(email)
        clean = edit.normalised()
        if not clean.hook or not clean.body:
            raise ValueError("The hook and the body cannot be empty")
        text = clean.rendered_text()
        if len(text) > MAX_POST_CHARS:
            raise ValueError(
                f"The post is {len(text)} characters; LinkedIn allows {MAX_POST_CHARS}"
            )
        digest = content_hash(text)
        if digest == post.version.content_hash:
            return post.version.version
        self._to_review(post)
        version = {
            "hook": clean.hook,
            "body": clean.body,
            "takeaway": clean.takeaway,
            "cta": clean.cta,
            "hashtags": clean.hashtags,
            "content_hash": digest,
        }
        return self._atomic(lambda: self._store.edit(post, version, actor))

    def change_image(self, email: str | None, post: PostReview, image: ImageChoice) -> UUID:
        """`image` is already validated: `ImageChoice` enforces each provider's licence and
        URL rules, and new photos pass the image validator before reaching here."""
        actor = self._actor(email)
        self._to_review(post)
        return self._atomic(
            lambda: self._store.change_image(post, image.model_dump(mode="json"), actor)
        )

    def schedule(self, email: str | None, post: PostReview, when: datetime) -> None:
        """Record a reminder time for an approved post; publishing stays a click (D-004)."""
        actor = self._actor(email)
        ensure_transition(post.status, PostStatus.SCHEDULED)
        if not post.approval_matches:
            raise ReviewConflictError("The approval does not cover this text and image")
        if when.tzinfo is None or when <= self._now():
            raise ValueError("Choose a time in the future")
        self._atomic(lambda: self._store.schedule(post, when, actor))
