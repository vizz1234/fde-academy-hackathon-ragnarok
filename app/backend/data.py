"""Read-only data explorer for LaneSure's Neon Postgres (online) or SQLite (fallback) DB."""

from . import db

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


def _role(user_id):
    if user_id == "ST-031":
        return "claims_manager"
    if user_id.startswith("ST-"):
        return "claims_executive"
    return "customer"


def _columns(conn, table):
    if conn.is_pg:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = ? "
            "ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        return [row["column_name"] for row in rows]
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def tables_with_source(user_id) -> dict:
    if _role(user_id) == "customer":
        raise PermissionError(
            "The data explorer is available to staff identities only."
        )
    with db.claims_connection() as conn:
        return {
            "tables": [{"name": table, "columns": _columns(conn, table)} for table in TABLES],
            "source": conn.source,
        }


def tables(user_id):
    return tables_with_source(user_id)["tables"]


def page(table, offset, limit, user_id):
    if table not in TABLES:
        raise ValueError("Unknown database table.")
    if _role(user_id) == "customer":
        raise PermissionError(
            "The data explorer is available to staff identities only."
        )
    with db.claims_connection() as conn:
        columns = _columns(conn, table)
        quoted = ", ".join(f'"{column}"' for column in columns)
        count_row = conn.execute(f'SELECT COUNT(*) AS cnt FROM "{table}"').fetchone()
        total = int(count_row["cnt"])
        order_col = f'"{columns[0]}"' if conn.is_pg else "rowid"
        rows = conn.execute(
            f'SELECT {quoted} FROM "{table}" ORDER BY {order_col} LIMIT ? OFFSET ?',
            (limit, offset),
        ).fetchall()
        return {
            "table": table,
            "columns": columns,
            "rows": [dict(row) for row in rows],
            "offset": offset,
            "limit": limit,
            "total": total,
            "has_more": offset + len(rows) < total,
            "source": conn.source,
        }
