"""Per-conversation, user-scoped memory for follow-up questions."""

from . import db

SQLITE_DDL = [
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
]

PG_DDL = [
    """CREATE TABLE IF NOT EXISTS turns (
        id SERIAL PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        claim_no TEXT,
        policy_no TEXT,
        created TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::TEXT)
    )"""
]


def connection():
    return db.state_connection("conversations.sqlite3", "memory", SQLITE_DDL, PG_DDL)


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
    with connection() as conn:
        conn.execute(
            """INSERT INTO turns
               (conversation_id, user_id, question, answer, claim_no, policy_no)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (conversation_id, user_id, question, answer, claim_no, policy_no),
        )


def history(conversation_id: str | None, user_id: str, limit: int = 40) -> list[dict]:
    """Saved question/answer pairs of one conversation, oldest first, only for that user."""
    if not conversation_id:
        return []
    with connection() as conn:
        rows = conn.execute(
            """SELECT question, answer FROM turns
               WHERE conversation_id = ? AND user_id = ?
               ORDER BY id DESC LIMIT ?""",
            (conversation_id, user_id, int(limit)),
        ).fetchall()
    return [{"question": r["question"], "answer": r["answer"]} for r in reversed(rows)]


def latest_conversation(user_id: str) -> str | None:
    """The user's most recent conversation id, so a returning user can pick up where they stopped."""
    with connection() as conn:
        row = conn.execute(
            "SELECT conversation_id FROM turns WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    return row["conversation_id"] if row else None


def last_context(conversation_id: str | None, user_id: str) -> dict | None:
    if not conversation_id:
        return None
    with connection() as conn:
        rows = conn.execute(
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
