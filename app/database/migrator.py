"""Ordered, checksummed SQL migrations (CLAUDE.md §12, plan.md §12).

Migrations live in `app/database/migrations/NNNN_description.sql`. Each one runs in its own
transaction, and Postgres DDL is transactional, so a failed migration leaves no partial
schema. Applied migrations are immutable: changing a file after it has been applied is an
error, and schema changes always go in a new file. Migrations never run at application
startup, only through `scripts/migrate_database.py`.
"""

import hashlib
import re
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg

from app.core.exceptions import MigrationError

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_FILENAME = re.compile(r"^(?P<version>\d{4})_[a-z0-9_]+\.sql$")
# Arbitrary constant key so concurrent migration runs serialise instead of colliding.
_ADVISORY_LOCK_KEY = 7_340_112_001

_LEDGER_DDL = """
create table if not exists schema_migrations (
    version     text primary key,
    name        text not null,
    checksum    text not null,
    applied_at  timestamptz not null default now()
);
alter table schema_migrations enable row level security;
"""


@dataclass(frozen=True, slots=True)
class Migration:
    version: str
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Load migration files in version order, validating their names."""
    migrations: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        match = _FILENAME.match(path.name)
        if match is None:
            raise MigrationError(f"Invalid migration filename {path.name!r}")
        migrations.append(
            Migration(
                version=match["version"], name=path.stem, sql=path.read_text(encoding="utf-8")
            )
        )
    versions = [m.version for m in migrations]
    if len(set(versions)) != len(versions):
        raise MigrationError("Two migration files share a version number")
    return migrations


def plan_migrations(available: Sequence[Migration], applied: dict[str, str]) -> list[Migration]:
    """Return the migrations still to apply.

    Args:
        available: Migrations found in the repository, in version order.
        applied: Version → checksum recorded in the database.

    Raises:
        MigrationError: if an applied migration is missing or was modified, or if a new
            migration is numbered below one that is already applied.
    """
    by_version = {m.version: m for m in available}
    for version, checksum in applied.items():
        migration = by_version.get(version)
        if migration is None:
            raise MigrationError(f"Applied migration {version} is missing from the repository")
        if migration.checksum != checksum:
            raise MigrationError(
                f"Migration {migration.name} was modified after being applied; "
                "add a new migration instead"
            )
    pending = [m for m in available if m.version not in applied]
    if applied and pending and pending[0].version < max(applied):
        raise MigrationError(
            f"Migration {pending[0].name} is numbered below an already-applied migration"
        )
    return pending


@contextmanager
def migration_lock(conn: psycopg.Connection) -> Generator[None]:
    """Hold a session-level advisory lock for the duration of a migration run."""
    conn.execute("select pg_advisory_lock(%s)", (_ADVISORY_LOCK_KEY,))
    try:
        yield
    finally:
        conn.execute("select pg_advisory_unlock(%s)", (_ADVISORY_LOCK_KEY,))


def applied_migrations(conn: psycopg.Connection) -> dict[str, str]:
    """Ensure the ledger table exists and return version → checksum."""
    with conn.transaction():
        conn.execute(_LEDGER_DDL)
    rows = conn.execute("select version, checksum from schema_migrations").fetchall()
    return {str(version): str(checksum) for version, checksum in rows}


def apply_migrations(conn: psycopg.Connection, migrations: Sequence[Migration]) -> None:
    """Apply each migration in its own transaction and record it in the ledger.

    Expects an autocommit connection, so each `conn.transaction()` is a real transaction.
    """
    for migration in migrations:
        try:
            with conn.transaction():
                conn.execute(migration.sql.encode("utf-8"))
                conn.execute(
                    "insert into schema_migrations (version, name, checksum) values (%s, %s, %s)",
                    (migration.version, migration.name, migration.checksum),
                )
        except psycopg.Error as exc:
            # Server-side SQL errors describe the statement, not the connection, so the
            # primary message is safe and needed to fix the migration.
            reason = exc.diag.message_primary or type(exc).__name__
            raise MigrationError(
                f"Migration {migration.name} failed (sqlstate={exc.sqlstate}): {reason}"
            ) from None
