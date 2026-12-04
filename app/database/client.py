"""Database connections.

Direct Postgres access goes through the Supabase session pooler. Per D-006 it is used only
for migrations and the LangGraph checkpointer; application CRUD uses the Supabase SDK.

Security: psycopg connection errors can echo fragments of the connection string,
including the password (incident 2026-12-04). Connection failures are therefore re-raised
with only the error class and SQLSTATE, never the driver's message.
"""

import psycopg

from app.core.exceptions import DatabaseUnavailableError

CONNECT_TIMEOUT_SECONDS = 15


def connect_postgres(dsn: str, *, autocommit: bool = False) -> psycopg.Connection:
    """Open a pooler-safe psycopg connection.

    Prepared statements are disabled (`prepare_threshold=None`) because the Supabase shared
    pooler does not support them (D-006).

    Raises:
        DatabaseUnavailableError: on any connection failure, with a secret-free message.
    """
    try:
        return psycopg.connect(
            dsn,
            autocommit=autocommit,
            prepare_threshold=None,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
        )
    except psycopg.Error as exc:
        detail = f"{type(exc).__name__} (sqlstate={exc.sqlstate})"
        raise DatabaseUnavailableError(f"Could not connect to Postgres: {detail}") from None
