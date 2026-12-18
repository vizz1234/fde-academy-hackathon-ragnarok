"""Idempotently seed LaneSure's 9 read-only claims tables and app tables into PostgreSQL."""

import os
import re
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg

ROOT = Path(__file__).resolve().parents[1]
SQLITE_PATH = ROOT / "data" / "database" / "lanesure_claims.db"

PG_SCHEMAS = [
    """CREATE TABLE IF NOT EXISTS customers (
        customer_id TEXT PRIMARY KEY,
        full_name TEXT,
        phone TEXT,
        email TEXT,
        city TEXT,
        preferred_language TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS garages (
        garage_id TEXT PRIMARY KEY,
        name TEXT,
        city TEXT,
        city_tier INTEGER,
        rating DOUBLE PRECISION
    )""",
    """CREATE TABLE IF NOT EXISTS staff (
        staff_id TEXT PRIMARY KEY,
        full_name TEXT,
        role TEXT,
        city TEXT,
        email TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS policies (
        policy_no TEXT PRIMARY KEY,
        customer_id TEXT REFERENCES customers(customer_id),
        start_date TEXT,
        end_date TEXT,
        wording_version TEXT,
        make TEXT,
        model TEXT,
        engine_cc INTEGER,
        registration_no TEXT,
        registration_date TEXT,
        idv INTEGER,
        voluntary_deductible INTEGER,
        addons TEXT,
        ncb_pct INTEGER,
        premium INTEGER,
        channel TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS claims (
        claim_no TEXT PRIMARY KEY,
        policy_no TEXT REFERENCES policies(policy_no),
        loss_date TEXT,
        intimation_date TEXT,
        cause TEXT,
        loss_city TEXT,
        garage_id TEXT REFERENCES garages(garage_id),
        mode TEXT,
        status TEXT,
        estimate_amount INTEGER,
        payable_amount INTEGER,
        approver_id TEXT,
        rejection_reason TEXT,
        fraud_flag INTEGER,
        last_updated TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS claim_items (
        item_id INTEGER PRIMARY KEY,
        claim_no TEXT REFERENCES claims(claim_no),
        part_name TEXT,
        material TEXT,
        category TEXT,
        action TEXT,
        part_cost INTEGER,
        labour_cost INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS payments (
        payment_id TEXT PRIMARY KEY,
        claim_no TEXT REFERENCES claims(claim_no),
        paid_on TEXT,
        amount INTEGER,
        paid_to TEXT,
        reference TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS surveys (
        survey_id TEXT PRIMARY KEY,
        claim_no TEXT REFERENCES claims(claim_no),
        surveyor_id TEXT,
        survey_type TEXT,
        survey_date TEXT,
        remarks TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS grievances (
        grievance_id TEXT PRIMARY KEY,
        customer_id TEXT,
        claim_no TEXT,
        raised_on TEXT,
        channel TEXT,
        text TEXT,
        status TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        owner TEXT NOT NULL,
        name TEXT NOT NULL,
        size INTEGER NOT NULL,
        status TEXT NOT NULL,
        message TEXT NOT NULL,
        blocks TEXT NOT NULL,
        created TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::TEXT)
    )""",
    """CREATE TABLE IF NOT EXISTS turns (
        id SERIAL PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        claim_no TEXT,
        policy_no TEXT,
        created TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::TEXT)
    )""",
]

LOAD_ORDER = [
    ("customers", "customer_id"),
    ("garages", "garage_id"),
    ("staff", "staff_id"),
    ("policies", "policy_no"),
    ("claims", "claim_no"),
    ("claim_items", "item_id"),
    ("payments", "payment_id"),
    ("surveys", "survey_id"),
    ("grievances", "grievance_id"),
]


def _connect_pg(dsn: str):
    host = urlparse(dsn).hostname or ""
    try:
        socket.getaddrinfo(host, 5432)
        return psycopg.connect(dsn)
    except OSError:
        out = subprocess.check_output(
            ["nslookup", host, "8.8.8.8"], text=True, stderr=subprocess.STDOUT
        )
        ips = re.findall(r"Addresses?:\s*([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)", out)
        if not ips:
            ips = re.findall(r"\b((?:\d{1,3}\.){3}\d{1,3})\b", out)
            ips = [ip for ip in ips if ip != "8.8.8.8"]
        if not ips:
            raise
        return psycopg.connect(dsn, hostaddr=ips[0])


def main() -> int:
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        print("Set DATABASE_URL before running tools/seed_postgres.py", file=sys.stderr)
        return 1
    if not SQLITE_PATH.exists():
        print(f"Missing SQLite database at {SQLITE_PATH}", file=sys.stderr)
        return 1

    src = sqlite3.connect(SQLITE_PATH.as_uri() + "?mode=ro", uri=True)
    try:
        with _connect_pg(dsn) as dst:
            with dst.cursor() as cur:
                for ddl in PG_SCHEMAS:
                    cur.execute(ddl)
                for table, pk in LOAD_ORDER:
                    rows = src.execute(f'SELECT * FROM "{table}"').fetchall()
                    cols = [d[0] for d in src.execute(f'SELECT * FROM "{table}" LIMIT 1').description]
                    quoted_cols = ", ".join(f'"{c}"' for c in cols)
                    placeholders = ", ".join(["%s"] * len(cols))
                    sql = (
                        f'INSERT INTO "{table}" ({quoted_cols}) VALUES ({placeholders}) '
                        f'ON CONFLICT ("{pk}") DO NOTHING'
                    )
                    cur.executemany(sql, rows)
                    print(f"Seeded {table}: {len(rows)} rows")
            dst.commit()
    finally:
        src.close()
    print("PostgreSQL seed complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
