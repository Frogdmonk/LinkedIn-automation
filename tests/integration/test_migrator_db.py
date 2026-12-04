"""Migrator behaviour against a real Postgres, isolated in a rolled-back throwaway schema."""

import secrets
from collections.abc import Generator

import psycopg
import pytest

from app.core.config import Feature, load_settings
from app.core.exceptions import MigrationError
from app.database.client import connect_postgres
from app.database.migrator import (
    Migration,
    applied_migrations,
    apply_migrations,
    migration_lock,
    plan_migrations,
)

pytestmark = pytest.mark.integration

_settings = load_settings()
if not _settings.features[Feature.DATABASE] or _settings.supabase_db_url is None:
    pytest.skip("database not configured", allow_module_level=True)


@pytest.fixture
def conn() -> Generator[psycopg.Connection]:
    assert _settings.supabase_db_url is not None
    connection = connect_postgres(_settings.supabase_db_url.get_secret_value())
    schema = f"test_{secrets.token_hex(6)}"
    try:
        connection.execute(f"create schema {schema}".encode())
        connection.execute(f"set local search_path to {schema}".encode())
        yield connection
    finally:
        connection.rollback()
        connection.close()


def test_apply_records_ledger_and_is_idempotent(conn: psycopg.Connection) -> None:
    migrations = [
        Migration("0001", "0001_widgets", "create table widgets (id int primary key);"),
        Migration("0002", "0002_gadgets", "create table gadgets (id int primary key);"),
    ]
    assert applied_migrations(conn) == {}
    apply_migrations(conn, plan_migrations(migrations, {}))

    applied = applied_migrations(conn)
    assert applied == {m.version: m.checksum for m in migrations}
    assert plan_migrations(migrations, applied) == []
    conn.execute(b"insert into widgets values (1)")


def test_failed_migration_rolls_back_and_reports_reason(conn: psycopg.Connection) -> None:
    good = Migration("0001", "0001_ok", "create table ok_table (id int);")
    bad = Migration("0002", "0002_bad", "create table half (id int); select * from missing;")
    assert applied_migrations(conn) == {}  # creates the ledger, as the script does first
    with pytest.raises(MigrationError, match=r"0002_bad failed \(sqlstate=42P01\)"):
        apply_migrations(conn, [good, bad])

    assert applied_migrations(conn) == {"0001": good.checksum}
    row = conn.execute(b"select to_regclass('half')").fetchone()
    assert row is not None
    assert row[0] is None  # the failed migration left nothing behind


def test_migration_lock_is_held_and_released(conn: psycopg.Connection) -> None:
    lock_query = (
        b"select count(*) from pg_locks where locktype = 'advisory' and pid = pg_backend_pid()"
    )
    with migration_lock(conn):
        held = conn.execute(lock_query).fetchone()
        assert held is not None
        assert held[0] == 1
    released = conn.execute(lock_query).fetchone()
    assert released is not None
    assert released[0] == 0
