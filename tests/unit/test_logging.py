import io
import json
import logging
from collections.abc import Iterator
from datetime import datetime

import pytest

from app.core.logging import REDACTED, configure_logging, execution_context

pytestmark = pytest.mark.unit

REGISTERED_SECRET = "registered-secret-value-1234"  # noqa: S105 - fake value for redaction tests


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    buffer = io.StringIO()
    configure_logging(level=logging.DEBUG, secrets=[REGISTERED_SECRET, "short"], stream=buffer)
    yield buffer
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)


def lines(buffer: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in buffer.getvalue().splitlines()]


def test_emits_one_json_object_per_line(stream: io.StringIO) -> None:
    log = logging.getLogger("app.test")
    log.info("first")
    log.warning("second %s", "arg")
    first, second = lines(stream)
    assert first["message"] == "first"
    assert first["level"] == "INFO"
    assert first["logger"] == "app.test"
    assert second["message"] == "second arg"
    timestamp = datetime.fromisoformat(str(first["ts"]))
    assert timestamp.utcoffset() is not None  # timezone-aware UTC


def test_extra_fields_are_included(stream: io.StringIO) -> None:
    logging.getLogger("app").info("stage done", extra={"stage": "save_draft", "tokens": 42})
    (record,) = lines(stream)
    assert record["stage"] == "save_draft"
    assert record["tokens"] == 42


def test_execution_context_is_attached_and_reset(stream: io.StringIO) -> None:
    log = logging.getLogger("app")
    with execution_context("morning_generation") as run_id:
        log.info("inside")
        with execution_context("nested", execution_id="resumed-run") as inner_id:
            log.info("nested")
        log.info("back")
    log.info("outside")
    inside, nested, back, outside = lines(stream)
    assert len(run_id) == 32
    assert inside["execution_id"] == run_id
    assert inside["workflow"] == "morning_generation"
    assert inner_id == "resumed-run"
    assert nested["execution_id"] == "resumed-run"
    assert back["execution_id"] == run_id
    assert outside["execution_id"] is None
    assert outside["workflow"] is None


def test_registered_secret_is_redacted_everywhere(stream: io.StringIO) -> None:
    log = logging.getLogger("app")
    log.info("key=%s", REGISTERED_SECRET, extra={"header": f"X {REGISTERED_SECRET}"})
    output = stream.getvalue()
    assert REGISTERED_SECRET not in output
    assert output.count(REDACTED) == 2


def test_short_registered_values_are_not_redacted(stream: io.StringIO) -> None:
    logging.getLogger("app").info("a short message")
    assert "short" in str(lines(stream)[0]["message"])


@pytest.mark.parametrize(
    ("leak", "kept"),
    [
        ("gsk_" + "A" * 40, ""),
        ("sk-or-v1-" + "b" * 40, ""),
        ("sb_secret_" + "c" * 30, ""),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw.SflKxwRJSMeKKF2QT4fwpM", ""),
        ("Authorization: Bearer abc.def-ghi_jkl", "Bearer "),
        ("postgresql://postgres.ref:hunter2-pass@pooler:5432/db", "postgresql://postgres.ref:"),
    ],
)
def test_unregistered_credential_patterns_are_redacted(
    stream: io.StringIO, leak: str, kept: str
) -> None:
    logging.getLogger("app").error("upstream said: %s", leak)
    message = str(lines(stream)[0]["message"])
    assert REDACTED in message
    assert kept in message
    for secret_part in ("A" * 40, "b" * 40, "c" * 30, "SflKxw", "abc.def", "hunter2"):
        assert secret_part not in message


def test_exception_traceback_is_included_and_redacted(stream: io.StringIO) -> None:
    log = logging.getLogger("app")
    try:
        raise RuntimeError(f"provider rejected {REGISTERED_SECRET}")
    except RuntimeError:
        log.exception("call failed")
    (record,) = lines(stream)
    assert "RuntimeError" in str(record["exception"])
    assert REGISTERED_SECRET not in stream.getvalue()


def test_non_serialisable_extra_is_stringified(stream: io.StringIO) -> None:
    logging.getLogger("app").info("obj", extra={"obj": object()})
    assert str(lines(stream)[0]["obj"]).startswith("<object object")
