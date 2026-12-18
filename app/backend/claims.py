import sqlite3

from .config import DATA_DIR


def status(claim_id, user):
    path = DATA_DIR / "database" / "lanesure_claims.db"
    if not path.exists():
        raise ValueError("Claims database is unavailable.")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        sql = "SELECT c.claim_no,c.status FROM claims c JOIN policies p ON p.policy_no=c.policy_no WHERE c.claim_no=?"
        args = [claim_id]
        if user.role == "customer":
            sql += " AND p.customer_id=?"
            args.append(user.id)
        return db.execute(sql, args).fetchone()
    finally:
        db.close()
