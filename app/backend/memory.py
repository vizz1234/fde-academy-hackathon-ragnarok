"""Per-conversation, user-scoped memory for follow-up questions."""

import sqlite3
from contextlib import contextmanager

from .config import STATE_DIR


@contextmanager
def connection():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(STATE_DIR / "conversations.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            claim_no TEXT,
            policy_no TEXT,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    try:
        yield db
        db.commit()
    finally:
        db.close()


def record_turn(
    conversation_id: str | None,
    user_id: str,
    question: str,
    answer: str,
    claim_no: str | None = None,
    policy_no: str | None = None,
):
    if not conversation_id:
        return
    with connection() as db:
        db.execute(
            """INSERT INTO turns
               (conversation_id, user_id, question, answer, claim_no, policy_no)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (conversation_id, user_id, question, answer, claim_no, policy_no),
        )


def last_context(conversation_id: str | None, user_id: str) -> dict | None:
    if not conversation_id:
        return None
    with connection() as db:
        rows = db.execute(
            """SELECT question, answer, claim_no, policy_no
               FROM turns
               WHERE conversation_id = ? AND user_id = ?
               ORDER BY id DESC
               LIMIT 5""",
            (conversation_id, user_id),
        ).fetchall()
    if not rows:
        return None
    claim_no = next((r["claim_no"] for r in rows if r["claim_no"]), None)
    policy_no = next((r["policy_no"] for r in rows if r["policy_no"]), None)
    return {
        "claim_no": claim_no,
        "policy_no": policy_no,
        "history": [dict(r) for r in reversed(rows)],
    }
