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
    """A database request was rejected (constraint, permission, malformed query)."""

    default_user_message = "The data could not be saved or loaded."


class MigrationError(AppError):
    """A schema migration is invalid, was modified after being applied, or failed."""

    default_user_message = "The database schema could not be updated."


class UnsafeURLError(AppError):
    """An outbound URL failed SSRF / allowlist validation."""

    default_user_message = "The URL is not allowed."


class InvalidStatusTransitionError(AppError):
    """A post status change that the lifecycle rules forbid."""

    default_user_message = "This action is not allowed for the post's current status."
