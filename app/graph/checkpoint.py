"""Postgres-backed LangGraph checkpoints (D-006, D-007, D-018).

- Connection: our own psycopg connection through the session pooler with
  `autocommit=True`, `row_factory=dict_row` (both required by PostgresSaver) and
  `prepare_threshold=None` (no prepared statements behind the shared pooler).
- Schema: tables live in the private `langgraph` schema (migration 0006), selected with
  `SET search_path`, so Supabase's REST API never exposes workflow state. RLS is enabled
  on them as well, for defence in depth.
- Setup: `setup_checkpointer()` runs only from `scripts/migrate_database.py`, never
  concurrently from jobs, because concurrent `setup()` fails (langgraph#9941).
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql

from app.database.client import connect_postgres

CHECKPOINT_SCHEMA = "langgraph"
CHECKPOINT_TABLES = (
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
)


def _use_schema(conn: psycopg.Connection[Any], schema: str) -> None:
    conn.execute(sql.SQL("set search_path to {}").format(sql.Identifier(schema)))


@contextmanager
def open_checkpointer(dsn: str, *, schema: str = CHECKPOINT_SCHEMA) -> Generator[PostgresSaver]:
    conn = connect_postgres(dsn, autocommit=True, dict_rows=True)
    try:
        _use_schema(conn, schema)
        yield PostgresSaver(conn)
    finally:
        conn.close()


def setup_checkpointer(dsn: str, *, schema: str = CHECKPOINT_SCHEMA) -> None:
    """Create or upgrade the checkpoint tables (idempotent), then enable RLS on them."""
    conn = connect_postgres(dsn, autocommit=True, dict_rows=True)
    try:
        _use_schema(conn, schema)
        PostgresSaver(conn).setup()
        for table in CHECKPOINT_TABLES:
            conn.execute(
                sql.SQL("alter table if exists {}.{} enable row level security").format(
                    sql.Identifier(schema), sql.Identifier(table)
                )
            )
    finally:
        conn.close()
