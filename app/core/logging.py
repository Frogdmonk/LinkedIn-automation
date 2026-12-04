"""Structured JSON logging with execution context and secret redaction.

plan.md §19 and CLAUDE.md §18: every line carries the execution ID and workflow so a run
can be traced end to end, and no credential may ever reach a log.

Redaction happens on the fully rendered line, in two layers:
1. exact values of the configured secrets, registered by `configure_logging`;
2. regex patterns for known credential formats, as a safety net for values that were
   never registered (for example a token returned by an API).
"""

import json
import logging
import re
import sys
import uuid
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TextIO

REDACTED = "[REDACTED]"
_QUIET_LIBRARIES = ("httpx", "httpcore", "hpack")
_MIN_SECRET_LENGTH = 8  # shorter values would cause false-positive redactions

_execution_id: ContextVar[str | None] = ContextVar("execution_id", default=None)
_workflow: ContextVar[str | None] = ContextVar("workflow", default=None)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"gsk_[A-Za-z0-9]{16,}"),  # Groq
    re.compile(r"sk-or-[A-Za-z0-9-]{16,}"),  # OpenRouter
    re.compile(r"sb_secret_[A-Za-z0-9_-]{8,}"),  # Supabase secret key
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)(postgres(?:ql)?://[^:/@\s]+:)[^@\s]+(?=@)"),  # password in DSN
)

# Attributes every LogRecord has; anything else was passed via `extra=` and is emitted.
_STANDARD_RECORD_ATTRS = frozenset(
    set(vars(logging.LogRecord("", logging.INFO, "", 0, "", None, None))) | {"message", "asctime"}
)


class _Redactor:
    def __init__(self, secrets: Iterable[str]) -> None:
        values = {s for s in secrets if len(s) >= _MIN_SECRET_LENGTH}
        # Longest first so a secret that contains another is replaced whole.
        self._exact = sorted(values, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for value in self._exact:
            text = text.replace(value, REDACTED)
        for pattern in _SECRET_PATTERNS:
            text = pattern.sub(lambda m: (m.group(1) if m.groups() else "") + REDACTED, text)
        return text


class JsonFormatter(logging.Formatter):
    """Render a record as one JSON object per line, then redact secrets."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._redact = _Redactor(secrets)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "execution_id": _execution_id.get(),
            "workflow": _workflow.get(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_RECORD_ATTRS and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return self._redact(json.dumps(payload, default=str, ensure_ascii=False))


def configure_logging(
    *, level: int | str = logging.INFO, secrets: Iterable[str] = (), stream: TextIO | None = None
) -> None:
    """Install the JSON formatter on the root logger, replacing existing handlers.

    Call this once at process start (scripts, dashboard) with the secret values from
    `Settings`, so they are redacted exactly.
    """
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter(secrets))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # HTTP libraries log every request URL at INFO; URLs can carry tokens in query strings.
    for noisy in _QUIET_LIBRARIES:
        logging.getLogger(noisy).setLevel(logging.WARNING)


@contextmanager
def execution_context(workflow: str, execution_id: str | None = None) -> Generator[str]:
    """Bind a workflow name and execution ID to every log line in this context.

    Yields the execution ID: either the one supplied, for resuming a run, or a new UUID.
    """
    run_id = execution_id or uuid.uuid4().hex
    id_token = _execution_id.set(run_id)
    workflow_token = _workflow.set(workflow)
    try:
        yield run_id
    finally:
        _workflow.reset(workflow_token)
        _execution_id.reset(id_token)
