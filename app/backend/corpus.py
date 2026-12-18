"""Read-only indexing and role-scoped search over LaneSure's built-in data room."""

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import DATA_DIR, SIU_PDF_PASSWORD, STATE_DIR, TYPES
from .extraction import extract

STOP_WORDS = {
    "the",
    "what",
    "does",
    "have",
    "with",
    "this",
    "that",
    "how",
    "can",
    "for",
    "are",
    "and",
    "from",
    "under",
    "about",
    "when",
    "which",
    "who",
}

STAFF_PREFIXES = (
    "04_",
    "05_",
    "12_",
    "13_",
    "17_",
    "18_",
    "19_",
    "22_",
    "24_",
    "25_",
    "27_",
    "28_",
    "29_",
    "30_",
)


@contextmanager
def connection():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(STATE_DIR / "corpus.sqlite3", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS corpus_documents (
            path TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            size INTEGER NOT NULL,
            mtime REAL NOT NULL,
            access_level TEXT NOT NULL,
            status TEXT NOT NULL,
            message TEXT NOT NULL,
            blocks TEXT NOT NULL
        )"""
    )
    try:
        yield db
        db.commit()
    finally:
        db.close()


def access_level_for(rel_path: str) -> str:
    lower = rel_path.lower()
    if "siu" in lower:
        return "manager"
    top = rel_path.split("/")[0]
    if top.startswith(STAFF_PREFIXES):
        return "staff"
    return "public"


def allowed_levels(role: str) -> tuple[str, ...]:
    if role == "claims_manager":
        return ("public", "staff", "manager")
    if role == "claims_executive":
        return ("public", "staff")
    return ("public",)


def _corpus_files() -> list[Path]:
    docs_dir = DATA_DIR / "documents"
    if not docs_dir.exists():
        return []
    files = []
    for path in sorted(docs_dir.rglob("*")):
        if not path.is_file() or path.name == ".gitkeep" or "_archive" in path.parts:
            continue
        files.append(path)
    return files


def index_corpus(force: bool = False) -> dict:
    docs_dir = DATA_DIR / "documents"
    files = _corpus_files()
    indexed = 0
    failed = 0
    skipped = 0

    with connection() as db:
        existing = {
            row["path"]: (row["size"], row["mtime"], row["status"])
            for row in db.execute(
                "SELECT path, size, mtime, status FROM corpus_documents"
            )
        }
        seen = set()
        for path in files:
            rel = path.relative_to(docs_dir).as_posix()
            seen.add(rel)
            stat = path.stat()
            prev = existing.get(rel)
            if not force and prev and prev[0] == stat.st_size and prev[1] == stat.st_mtime:
                skipped += 1
                if prev[2] == "ready":
                    indexed += 1
                else:
                    failed += 1
                continue

            level = access_level_for(rel)
            ext = path.suffix.lower()
            if ext not in TYPES:
                status, message, blocks = (
                    "failed",
                    f"Unsupported built-in media type: {ext}",
                    [],
                )
                failed += 1
            else:
                try:
                    blocks = extract(
                        path,
                        allow_tracked_changes=True,
                        allow_formulas=True,
                        pdf_password=SIU_PDF_PASSWORD if level == "manager" else None,
                        transcribe_audio=os.environ.get("CORPUS_TRANSCRIBE_AUDIO") == "1",
                    )
                    status = "ready"
                    message = f"{len(blocks)} searchable passages"
                    indexed += 1
                except Exception as exc:  # noqa: BLE001
                    status = "failed"
                    message = str(exc) or "Could not extract text."
                    blocks = []
                    failed += 1

            db.execute(
                """INSERT INTO corpus_documents
                   (path, name, size, mtime, access_level, status, message, blocks)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(path) DO UPDATE SET
                     name=excluded.name,
                     size=excluded.size,
                     mtime=excluded.mtime,
                     access_level=excluded.access_level,
                     status=excluded.status,
                     message=excluded.message,
                     blocks=excluded.blocks""",
                (
                    rel,
                    path.name,
                    stat.st_size,
                    stat.st_mtime,
                    level,
                    status,
                    message,
                    json.dumps(blocks),
                ),
            )

        for stale in set(existing) - seen:
            db.execute("DELETE FROM corpus_documents WHERE path=?", (stale,))

    return {
        "total": len(files),
        "ready": indexed,
        "failed": failed,
        "cached": skipped,
    }


def ensure_indexed():
    with connection() as db:
        count = db.execute("SELECT COUNT(*) FROM corpus_documents").fetchone()[0]
    if count == 0 and _corpus_files():
        index_corpus()


def stats() -> dict:
    with connection() as db:
        rows = db.execute(
            "SELECT status, COUNT(*) AS cnt FROM corpus_documents GROUP BY status"
        ).fetchall()
    counts = {r["status"]: r["cnt"] for r in rows}
    return {
        "ready": counts.get("ready", 0),
        "failed": counts.get("failed", 0),
    }


def list_documents(role: str) -> list[dict]:
    ensure_indexed()
    levels = allowed_levels(role)
    placeholders = ",".join("?" for _ in levels)
    with connection() as db:
        rows = db.execute(
            f"""SELECT path, name, size, access_level, status, message
                FROM corpus_documents
                WHERE access_level IN ({placeholders})
                ORDER BY path ASC""",
            levels,
        ).fetchall()
    return [dict(r) for r in rows]


def search(question: str, role: str, limit: int = 5) -> list[dict]:
    ensure_indexed()
    terms = set(re.findall(r"\w{3,}", question.lower())) - STOP_WORDS
    if not terms:
        return []
    levels = allowed_levels(role)
    placeholders = ",".join("?" for _ in levels)
    with connection() as db:
        rows = db.execute(
            f"""SELECT path, name, access_level, blocks
                FROM corpus_documents
                WHERE status='ready' AND access_level IN ({placeholders})""",
            levels,
        ).fetchall()
    hits = []
    for row in rows:
        name_terms = set(re.findall(r"\w{3,}", row["path"].lower()))
        name_bonus = 1 if (terms & name_terms) else 0
        for block in json.loads(row["blocks"]):
            text_terms = set(re.findall(r"\w{3,}", block["text"].lower()))
            overlap = len(terms & text_terms)
            if overlap:
                hits.append(
                    {
                        "score": overlap + name_bonus,
                        "document_id": f"corpus:{row['path']}",
                        "source": row["name"],
                        **block,
                    }
                )
    return sorted(hits, key=lambda h: h["score"], reverse=True)[:limit]
