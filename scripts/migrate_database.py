"""Apply pending database migrations (TASKS T2.9).

Usage:
    uv run python scripts/migrate_database.py            # apply pending migrations
    uv run python scripts/migrate_database.py --dry-run  # list them without applying
"""

import argparse
import logging
import sys

from app.core.config import Feature, load_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging, execution_context
from app.database.client import connect_postgres
from app.database.migrator import (
    applied_migrations,
    apply_migrations,
    discover_migrations,
    migration_lock,
    plan_migrations,
)
from app.graph.checkpoint import setup_checkpointer

log = logging.getLogger("scripts.migrate_database")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="list pending migrations only")
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
    except AppError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    secrets = [s.get_secret_value() for s in (settings.supabase_db_url,) if s is not None]
    configure_logging(secrets=secrets)
    if not settings.features[Feature.DATABASE] or settings.supabase_db_url is None:
        log.error("Database is not configured; run scripts/check_config.py")
        return 1

    with execution_context("migrate_database"):
        try:
            available = discover_migrations()
            with (
                connect_postgres(
                    settings.supabase_db_url.get_secret_value(), autocommit=True
                ) as conn,
                migration_lock(conn),
            ):
                pending = plan_migrations(available, applied_migrations(conn))
                log.info(
                    "Migration plan",
                    extra={"pending": [m.name for m in pending], "dry_run": args.dry_run},
                )
                if not args.dry_run:
                    apply_migrations(conn, pending)
                    log.info("Migrations applied", extra={"count": len(pending)})
                    # Under the same advisory lock: LangGraph setup() must never run
                    # concurrently (langgraph#9941).
                    setup_checkpointer(settings.supabase_db_url.get_secret_value())
                    log.info("Checkpointer schema ready")
        except AppError as exc:
            log.error("Migration run failed: %s", exc)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
