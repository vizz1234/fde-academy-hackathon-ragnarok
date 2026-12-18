"""Upload metadata is separate from the immutable claims database."""

import json
import re

from . import db

SQLITE_DDL = [
    """CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
        size INTEGER NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL,
        blocks TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"""
]

PG_DDL = [
    """CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
        size INTEGER NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL,
        blocks TEXT NOT NULL, created TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::TEXT))"""
]


def connection():
    return db.state_connection("uploads.sqlite3", "uploads", SQLITE_DDL, PG_DDL)


def put(doc_id, owner, name, size):
    with connection() as conn:
        conn.execute(
            "INSERT INTO documents(id,owner,name,size,status,message,blocks) VALUES(?,?,?,?,?,?,?)",
            (doc_id, owner, name, size, "processing", "Extracting document", "[]"),
        )


def finish(doc_id, status, message, blocks):
    with connection() as conn:
        conn.execute(
            "UPDATE documents SET status=?,message=?,blocks=? WHERE id=?",
            (status, message, json.dumps(blocks), doc_id),
        )


def documents(owner):
    with connection() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT id,name,size,status,message,created FROM documents WHERE owner=? ORDER BY created DESC",
                (owner,),
            ).fetchall()
        ]


def get(doc_id, owner):
    with connection() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id=? AND owner=?", (doc_id, owner)
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["blocks"] = json.loads(item["blocks"])
    return item


def remove(doc_id, owner):
    with connection() as conn:
        conn.execute("DELETE FROM documents WHERE id=? AND owner=?", (doc_id, owner))


def search(question, owner, document_ids: list[str] | None = None):
    terms = set(re.findall(r"\w{3,}", question.lower())) - {
        "the",
        "what",
        "does",
        "have",
        "with",
        "this",
        "that",
        "how",
        "can",
    }
    attached = set(document_ids or [])
    with connection() as conn:
        rows = conn.execute(
            "SELECT id,name,blocks FROM documents WHERE owner=? AND status='ready'",
            (owner,),
        ).fetchall()
    hits = []
    for row in rows:
        is_attached = row["id"] in attached
        for idx, block in enumerate(json.loads(row["blocks"])):
            overlap = len(terms & set(re.findall(r"\w{3,}", block["text"].lower())))
            score = overlap + (5 if is_attached and (overlap or idx < 3) else 0)
            if score:
                hits.append(
                    {
                        "score": score,
                        "document_id": row["id"],
                        "source": row["name"],
                        **block,
                    }
                )
    return sorted(hits, key=lambda h: h["score"], reverse=True)[:5]
