"""Dual-mode SQL adapter: pooled Neon PostgreSQL online with automatic SQLite fallback."""

import queue
import re
import socket
import sqlite3
import subprocess
import threading
from contextlib import contextmanager, suppress
from urllib.parse import urlparse

from . import config

_INITIALIZED_PG_GROUPS: set[tuple[str, str]] = set()
_VERIFIED_PG_CLAIMS: set[str] = set()
_LAST_CLAIMS_SOURCE: str = "sqlite"
_POOL_LOCK = threading.Lock()
_POOLS: dict[tuple[str, bool], queue.LifoQueue] = {}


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


def _get_pool(dsn: str, read_only: bool) -> queue.LifoQueue:
    key = (dsn, read_only)
    with _POOL_LOCK:
        pool = _POOLS.get(key)
        if pool is None:
            pool = queue.LifoQueue(maxsize=6)
            _POOLS[key] = pool
        return pool


def _acquire_pg(dsn: str, *, read_only: bool):
    from psycopg.rows import dict_row

    pool = _get_pool(dsn, read_only)
    while True:
        try:
            conn = pool.get_nowait()
        except queue.Empty:
            break
        if getattr(conn, "closed", True) or getattr(conn, "broken", False):
            continue
        return conn

    kwargs = {"row_factory": dict_row}
    if read_only:
        kwargs["options"] = "-c default_transaction_read_only=on"
    return _pg_connect(dsn, **kwargs)


def _release_pg(dsn: str, *, read_only: bool, conn, broken: bool = False):
    if broken or getattr(conn, "closed", True) or getattr(conn, "broken", False):
        with suppress(Exception):
            conn.close()
        return
    try:
        conn.rollback() if read_only else conn.commit()
    except Exception:  # noqa: BLE001
        with suppress(Exception):
            conn.close()
        return
    pool = _get_pool(dsn, read_only)
    try:
        pool.put_nowait(conn)
    except queue.Full:
        conn.close()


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

        dsn = config.DATABASE_URL
        pg_conn = None
        try:
            pg_conn = _acquire_pg(dsn, read_only=False)
            if (dsn, group_key) not in _INITIALIZED_PG_GROUPS:
                for stmt in pg_ddl:
                    pg_conn.execute(stmt)
                pg_conn.commit()
                _INITIALIZED_PG_GROUPS.add((dsn, group_key))
        except (psycopg.Error, OSError, subprocess.SubprocessError):
            if pg_conn is not None:
                _release_pg(dsn, read_only=False, conn=pg_conn, broken=True)
                pg_conn = None

        if pg_conn is not None:
            broken = False
            try:
                yield DualConnection(pg_conn, True, "neon")
            except psycopg.Error:
                broken = True
                raise
            finally:
                _release_pg(dsn, read_only=False, conn=pg_conn, broken=broken)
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

        dsn = config.DATABASE_URL
        pg_conn = None
        try:
            pg_conn = _acquire_pg(dsn, read_only=True)
            if dsn not in _VERIFIED_PG_CLAIMS:
                pg_conn.execute("SELECT 1 FROM claims LIMIT 1").fetchone()
                pg_conn.rollback()
                _VERIFIED_PG_CLAIMS.add(dsn)
        except (psycopg.Error, OSError, subprocess.SubprocessError):
            if pg_conn is not None:
                _release_pg(dsn, read_only=True, conn=pg_conn, broken=True)
                pg_conn = None

        if pg_conn is not None:
            _LAST_CLAIMS_SOURCE = "neon"
            broken = False
            try:
                yield DualConnection(pg_conn, True, "neon")
            except psycopg.Error:
                broken = True
                raise
            finally:
                _release_pg(dsn, read_only=True, conn=pg_conn, broken=broken)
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
