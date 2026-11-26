"""PostgreSQL connection pool and transaction/audit-context helpers using psycopg 3."""

from contextlib import contextmanager
from typing import Iterator, Optional
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: Optional[ConnectionPool] = None


def init_pool(dsn: Optional[str] = None, min_size: int = 2, max_size: int = 12) -> ConnectionPool:
    """Initialize the shared PostgreSQL connection pool."""
    global _pool
    if _pool is None:
        settings = get_settings()
        conninfo = dsn or settings.database_url
        _pool = ConnectionPool(
            conninfo=conninfo,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row, "autocommit": False, "prepare_threshold": None},
            open=True,
        )
    return _pool


def close_pool() -> None:
    """Close the shared PostgreSQL connection pool."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool:
    if _pool is None:
        return init_pool()
    return _pool


@contextmanager
def get_db_conn() -> Iterator[psycopg.Connection]:
    """Yield a pooled connection wrapped in a transaction (commit on exit, rollback on error)."""
    pool = get_pool()
    with pool.connection() as conn:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def set_audit_guc(
    conn: psycopg.Connection,
    actor_user_id: Optional[UUID],
    actor_email: str,
    reason: str = "",
    note: str = "",
) -> None:
    """Set transaction-local PostgreSQL GUC variables read by exception audit trigger."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                set_config('app.actor_user_id', %s, true),
                set_config('app.actor_email', %s, true),
                set_config('app.audit_reason', %s, true),
                set_config('app.audit_note', %s, true)
            """,
            (
                str(actor_user_id) if actor_user_id else "",
                actor_email or "system@ledgerline.local",
                reason or "",
                note or "",
            ),
        )
