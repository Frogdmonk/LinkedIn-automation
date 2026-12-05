"""Typed application errors.

Every error carries a `user_message` that is safe to show in the dashboard or logs. The
exception's own message may contain internal detail and must not be displayed
(plan.md §16, error sanitisation).

Add new subclasses only when code raises them (CLAUDE.md §3).
"""


class AppError(Exception):
    """Base class for all application errors."""

    default_user_message = "An internal error occurred."

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or self.default_user_message


class ConfigurationError(AppError):
    """Settings are missing or invalid. The message never contains secret values."""

    default_user_message = "The application is not configured correctly."


class DatabaseUnavailableError(AppError):
    """The database could not be reached. The message never contains driver error text."""

    default_user_message = "The database is currently unavailable."


class RepositoryError(AppError):
    """A database request was rejected (constraint, permission, malformed query).

    `code` is the PostgREST/SQLSTATE code, for callers that react to specific failures.
    """

    default_user_message = "The data could not be saved or loaded."

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class MigrationError(AppError):
    """A schema migration is invalid, was modified after being applied, or failed."""

    default_user_message = "The database schema could not be updated."


class ProviderError(AppError):
    """An LLM provider call failed. `retryable` says whether the same call may succeed later."""

    default_user_message = "The AI provider request failed."

    def __init__(self, message: str, *, retryable: bool, status_code: int | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


class RateLimitedError(ProviderError):
    """HTTP 429 from a provider. `retry_after` is the server-requested wait, if any."""

    def __init__(self, message: str, *, retry_after: float | None) -> None:
        super().__init__(message, retryable=True, status_code=429)
        self.retry_after = retry_after


class InvalidOutputError(AppError):
    """Model output failed structured-output validation."""

    default_user_message = "The AI response was not in the expected format."


class BudgetExhaustedError(AppError):
    """The daily LLM request budget is used up for every eligible provider."""

    default_user_message = "Today's AI usage budget is exhausted."


class RequestTooLargeError(AppError):
    """The prompt plus output allowance exceeds every provider's per-request ceiling."""

    default_user_message = "The request is too large for the AI provider."


class LLMUnavailableError(AppError):
    """Every provider failed for this request."""

    default_user_message = "The AI providers are currently unavailable."


class FetchError(AppError):
    """An outbound fetch of external content failed (network, status or size)."""

    default_user_message = "The external source could not be fetched."


class ResponseTooLargeError(FetchError):
    """The response exceeded the configured size limit and was not read further."""


class FetchRateLimitedError(FetchError):
    """HTTP 429 from an external source. `retry_after` is the server-requested wait."""

    def __init__(self, message: str, *, retry_after: float | None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ImageRenderError(AppError):
    """A generated diagram could not be rasterised."""

    default_user_message = "The image could not be rendered."


class UnsafeURLError(AppError):
    """An outbound URL failed SSRF / allowlist validation."""

    default_user_message = "The URL is not allowed."


class WorkflowStateError(AppError):
    """A workflow operation does not fit the thread's current state (e.g. resuming a
    thread that is not awaiting approval)."""

    default_user_message = "This post is not waiting for a decision."


class InvalidStatusTransitionError(AppError):
    """A post status change that the lifecycle rules forbid."""

    default_user_message = "This action is not allowed for the post's current status."


class TopicSelectionError(AppError):
    """No topic distinct from today's other post and recent posts could be chosen."""

    default_user_message = "No suitable new topic was found for this slot."


class ReviewConflictError(AppError):
    """A review action was based on a status or version that has since changed."""

    default_user_message = "This post changed since you opened it. Reload it and review again."


class NotAuthorizedError(AppError):
    """The signed-in user is not on the dashboard allowlist (D-010)."""

    default_user_message = "Your account is not allowed to review or publish posts."
