"""Read-only data explorer for the supplied LaneSure SQLite database."""

import sqlite3

from .config import DATA_DIR

TABLES = (
    "claim_items",
    "claims",
    "customers",
    "garages",
    "grievances",
    "payments",
    "policies",
    "staff",
    "surveys",
)


def _connect():
    path = DATA_DIR / "database" / "lanesure_claims.db"
    if not path.exists():
        raise FileNotFoundError("Claims database is unavailable.")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def _role(user_id):
    if user_id == "ST-031":
        return "claims_manager"
    if user_id.startswith("ST-"):
        return "claims_executive"
    return "customer"


def _columns(db, table):
    return [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]


def tables(user_id):
    if _role(user_id) == "customer":
        raise PermissionError(
            "The data explorer is available to staff identities only."
        )
    db = _connect()
    try:
        return [{"name": table, "columns": _columns(db, table)} for table in TABLES]
    finally:
        db.close()


def page(table, offset, limit, user_id):
    if table not in TABLES:
        raise ValueError("Unknown database table.")
    if _role(user_id) == "customer":
        raise PermissionError(
            "The data explorer is available to staff identities only."
        )
    db = _connect()
    try:
        columns = _columns(db, table)
        quoted = ", ".join(f'"{column}"' for column in columns)
        total = db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        rows = db.execute(
            f'SELECT {quoted} FROM "{table}" ORDER BY rowid LIMIT ? OFFSET ?',
            (limit, offset),
        ).fetchall()
        return {
            "table": table,
            "columns": columns,
            "rows": [dict(zip(columns, row)) for row in rows],
            "offset": offset,
            "limit": limit,
            "total": total,
            "has_more": offset + len(rows) < total,
        }
    finally:
        db.close()
