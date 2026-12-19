"""Read-only data explorer for LaneSure's Neon Postgres (online) or SQLite (fallback) DB."""

from . import config, db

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

_SCHEMA_CACHE: dict[tuple[str, str], dict[str, list[str]]] = {}


def _role(user_id):
    if user_id == "ST-031":
        return "claims_manager"
    if user_id.startswith("ST-"):
        return "claims_executive"
    return "customer"


def _cache_key(conn) -> tuple[str, str]:
    target = config.DATABASE_URL if conn.is_pg else str(config.DATA_DIR)
    return (conn.source, target)


def _all_columns(conn) -> dict[str, list[str]]:
    key = _cache_key(conn)
    cached = _SCHEMA_CACHE.get(key)
    if cached is not None:
        return cached

    schema: dict[str, list[str]] = {t: [] for t in TABLES}
    if conn.is_pg:
        placeholders = ", ".join("?" for _ in TABLES)
        rows = conn.execute(
            f"SELECT table_name, column_name FROM information_schema.columns "
            f"WHERE table_schema = 'public' AND table_name IN ({placeholders}) "
            f"ORDER BY table_name, ordinal_position",
            TABLES,
        ).fetchall()
        for row in rows:
            schema[row["table_name"]].append(row["column_name"])
    else:
        for table in TABLES:
            schema[table] = [
                row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')
            ]
    _SCHEMA_CACHE[key] = schema
    return schema


def tables_with_source(user_id) -> dict:
    if _role(user_id) == "customer":
        raise PermissionError(
            "The data explorer is available to staff identities only."
        )
    with db.claims_connection() as conn:
        schema = _all_columns(conn)
        return {
            "tables": [{"name": table, "columns": schema[table]} for table in TABLES],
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
        columns = _all_columns(conn)[table]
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
