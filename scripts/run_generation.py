"""Generate today's post for one slot and stop at human approval (T7.11, plan.md §19).

Usage:
    uv run python scripts/run_generation.py --slot morning    # 08:00 IST
    uv run python scripts/run_generation.py --slot evening    # 18:00 IST

Exit codes: 0 when the draft awaits approval or the slot was already done; 1 on failure
or an interrupted run (its checkpoint is kept, so the next run resumes it). The execution
ID is on every log line and in `workflow_runs`.
"""

import argparse
import logging
import sys

from app.core.config import load_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.schemas.generation import ScheduledSlot
from app.services.content_service import run_slot

log = logging.getLogger("scripts.run_generation")
_SUCCESS = frozenset({"awaiting_approval", "published", "rejected"})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slot", choices=[s.value for s in ScheduledSlot], required=True)
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except AppError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    secrets = [
        s.get_secret_value()
        for s in (
            settings.supabase_secret_key,
            settings.supabase_db_url,
            settings.groq_api_key,
            settings.openrouter_api_key,
        )
        if s is not None
    ]
    configure_logging(secrets=secrets)
    try:
        result = run_slot(ScheduledSlot(args.slot), settings)
    except AppError as exc:
        log.error("Generation failed: %s", exc)
        return 1
    if result.outcome is None:
        log.info("Slot skipped", extra={"reason": result.skipped_reason})
        return 0
    outcome = result.outcome
    log.info(
        "Generation finished",
        extra={
            "run_id": str(result.execution_id),
            "status": outcome.status,
            "post_id": outcome.post_id,
            "detail": outcome.detail,
        },
    )
    return 0 if outcome.status in _SUCCESS else 1


if __name__ == "__main__":
    sys.exit(main())
