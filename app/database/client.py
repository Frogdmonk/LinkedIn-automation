"""Database connections.

- `create_supabase_client`: the Supabase SDK (REST + RPC) client for application reads and
  writes. Create one per process and inject it into repositories (CLAUDE.md §6).
- `connect_postgres`: direct Postgres through the session pooler, only for migrations and
  the LangGraph checkpointer (D-006).

Security: psycopg connection errors can echo fragments of the connection string,
including the password (incident 2026-12-04). Connection failures are therefore re-raised
with only the error class and SQLSTATE, never the driver's message.
"""

from typing import Any

import psycopg
from psycopg.rows import dict_row
from supabase import Client, create_client

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, DatabaseUnavailableError

CONNECT_TIMEOUT_SECONDS = 15


def create_supabase_client(settings: Settings) -> Client:
    """Create the server-side Supabase client with the secret key (bypasses RLS)."""
    if settings.supabase_url is None or settings.supabase_secret_key is None:
        raise ConfigurationError("SUPABASE_URL and SUPABASE_SECRET_KEY are required")
    return create_client(
        str(settings.supabase_url).rstrip("/"), settings.supabase_secret_key.get_secret_value()
    )


def connect_postgres(
    dsn: str, *, autocommit: bool = False, dict_rows: bool = False
) -> psycopg.Connection[Any]:
    """Open a pooler-safe psycopg connection.

    Prepared statements are disabled (`prepare_threshold=None`) because the Supabase shared
    pooler does not support them (D-006).

    Raises:
        DatabaseUnavailableError: on any connection failure, with a secret-free message.
    """
    try:
        if dict_rows:  # required by the LangGraph PostgresSaver
            return psycopg.connect(
                dsn,
                autocommit=autocommit,
                prepare_threshold=None,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                row_factory=dict_row,
            )
        return psycopg.connect(
            dsn,
            autocommit=autocommit,
            prepare_threshold=None,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
        )
    except psycopg.Error as exc:
        detail = f"{type(exc).__name__} (sqlstate={exc.sqlstate})"
        raise DatabaseUnavailableError(f"Could not connect to Postgres: {detail}") from None
