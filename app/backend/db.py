"""Dual-mode SQL adapter: PostgreSQL (DATABASE_URL) online, local SQLite offline."""

import sqlite3
from contextlib import contextmanager

from . import config

_INITIALIZED_PG_GROUPS: set[str] = set()


def is_postgres() -> bool:
    return bool(config.DATABASE_URL)


def _adapt_sql(sql: str, is_pg: bool) -> str:
    return sql.replace("?", "%s") if is_pg else sql


class DualConnection:
    def __init__(self, conn, is_pg: bool):
        self._conn = conn
        self.is_pg = is_pg

    def execute(self, sql: str, params=()):
        return self._conn.execute(_adapt_sql(sql, self.is_pg), params)


@contextmanager
def state_connection(
    sqlite_filename: str,
    group_key: str,
    sqlite_ddl: list[str],
    pg_ddl: list[str],
):
    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(config.DATABASE_URL, row_factory=dict_row)
        try:
            if group_key not in _INITIALIZED_PG_GROUPS:
                for stmt in pg_ddl:
                    conn.execute(stmt)
                conn.commit()
                _INITIALIZED_PG_GROUPS.add(group_key)
            yield DualConnection(conn, True)
            conn.commit()
        finally:
            conn.close()
    else:
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(config.STATE_DIR / sqlite_filename, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            for stmt in sqlite_ddl:
                conn.execute(stmt)
            yield DualConnection(conn, False)
            conn.commit()
        finally:
            conn.close()


class DatabaseError(OSError):
    """Raised when the configured online or offline database is unavailable."""


@contextmanager
def claims_connection():
    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        try:
            conn = psycopg.connect(
                config.DATABASE_URL,
                row_factory=dict_row,
                options="-c default_transaction_read_only=on",
            )
        except psycopg.Error as exc:
            raise DatabaseError("Online claims database is unavailable.") from exc
        try:
            yield DualConnection(conn, True)
        except psycopg.Error as exc:
            raise DatabaseError("Online claims database query failed.") from exc
        finally:
            conn.close()
    else:
        path = config.DATA_DIR / "database" / "lanesure_claims.db"
        if not path.exists():
            raise FileNotFoundError("Claims database is unavailable.")
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            yield DualConnection(conn, False)
        finally:
            conn.close()
