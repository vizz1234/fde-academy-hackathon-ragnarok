"""Dual-mode SQL adapter: Neon PostgreSQL online with automatic local SQLite fallback."""

import re
import socket
import sqlite3
import subprocess
from contextlib import contextmanager
from urllib.parse import urlparse

from . import config

_INITIALIZED_PG_GROUPS: set[str] = set()
_LAST_CLAIMS_SOURCE: str = "sqlite"


def is_postgres() -> bool:
    return bool(config.DATABASE_URL)


def last_claims_source() -> str:
    return _LAST_CLAIMS_SOURCE


def _adapt_sql(sql: str, is_pg: bool) -> str:
    return sql.replace("?", "%s") if is_pg else sql


def _pg_connect(dsn: str, **kwargs):
    import psycopg

    host = urlparse(dsn).hostname or ""
    kwargs.setdefault("connect_timeout", 5)
    try:
        socket.getaddrinfo(host, 5432)
        return psycopg.connect(dsn, **kwargs)
    except OSError:
        out = subprocess.check_output(
            ["nslookup", host, "8.8.8.8"],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=5,
        )
        ips = re.findall(r"Addresses?:\s*([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)", out)
        if not ips:
            ips = [
                ip
                for ip in re.findall(r"\b((?:\d{1,3}\.){3}\d{1,3})\b", out)
                if ip != "8.8.8.8"
            ]
        if not ips:
            raise
        return psycopg.connect(dsn, hostaddr=ips[0], **kwargs)


class DualConnection:
    def __init__(self, conn, is_pg: bool, source: str):
        self._conn = conn
        self.is_pg = is_pg
        self.source = source

    def execute(self, sql: str, params=()):
        return self._conn.execute(_adapt_sql(sql, self.is_pg), params)


class DatabaseError(OSError):
    """Raised when both online and offline databases are unavailable."""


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

        pg_conn = None
        try:
            pg_conn = _pg_connect(config.DATABASE_URL, row_factory=dict_row)
            if group_key not in _INITIALIZED_PG_GROUPS:
                for stmt in pg_ddl:
                    pg_conn.execute(stmt)
                pg_conn.commit()
                _INITIALIZED_PG_GROUPS.add(group_key)
        except (psycopg.Error, OSError, subprocess.SubprocessError):
            if pg_conn is not None:
                pg_conn.close()
                pg_conn = None
        if pg_conn is not None:
            try:
                yield DualConnection(pg_conn, True, "neon")
                pg_conn.commit()
            finally:
                pg_conn.close()
            return

    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.STATE_DIR / sqlite_filename, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        for stmt in sqlite_ddl:
            conn.execute(stmt)
        yield DualConnection(conn, False, "sqlite")
        conn.commit()
    finally:
        conn.close()


@contextmanager
def claims_connection():
    global _LAST_CLAIMS_SOURCE
    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        pg_conn = None
        try:
            pg_conn = _pg_connect(
                config.DATABASE_URL,
                row_factory=dict_row,
                options="-c default_transaction_read_only=on",
            )
            pg_conn.execute("SELECT 1 FROM claims LIMIT 1").fetchone()
        except (psycopg.Error, OSError, subprocess.SubprocessError):
            if pg_conn is not None:
                pg_conn.close()
                pg_conn = None

        if pg_conn is not None:
            _LAST_CLAIMS_SOURCE = "neon"
            try:
                yield DualConnection(pg_conn, True, "neon")
            finally:
                pg_conn.close()
            return

    path = config.DATA_DIR / "database" / "lanesure_claims.db"
    if not path.exists():
        raise FileNotFoundError("Claims database is unavailable.")
    _LAST_CLAIMS_SOURCE = "sqlite"
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield DualConnection(conn, False, "sqlite")
    finally:
        conn.close()
