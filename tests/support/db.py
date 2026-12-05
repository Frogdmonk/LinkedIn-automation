"""A throwaway schema holding every migration, inside one transaction that is rolled back.

Postgres DDL is transactional, so nothing persists: not even append-only audit rows that
the application itself can never delete.
"""

import secrets
from collections.abc import Generator
from contextlib import contextmanager

import psycopg

from app.database.client import connect_postgres
from app.database.migrator import discover_migrations


@contextmanager
def throwaway_schema(dsn: str) -> Generator[psycopg.Connection]:
    connection = connect_postgres(dsn)
    schema = f"test_{secrets.token_hex(6)}"
    try:
        connection.execute(f"create schema {schema}")
        connection.execute(f"set local search_path to {schema}, public, extensions")
        for migration in discover_migrations():
            connection.execute(migration.sql.encode("utf-8"))
        yield connection
    finally:
        connection.rollback()  # drops the schema and everything in it
        connection.close()
