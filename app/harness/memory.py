"""Pillar 1: 3-Tier RBAC-Scoped & PII-Sanitized Memory Engine (`app/harness/memory.py`).

Zero extra LLM calls on the hot path (unlike Mem0):
  1. Tier 1 — Episodic Session Memory (`conversation_id` + `user_id` scoped):
     Persists turn count, resolved `claim_ids`, `policy_ids`, `garage_ids`, and last question/answer across restarts.
  2. Tier 2 — Case / Entity Memory (strictly RBAC & owner-isolated):
     Tracks verified operational context per Claim/Garage (e.g., verified written authorisation on file,
     prior wording version, referred status) while enforcing `customer` owner-isolation and `claims_manager` SIU boundaries.
  3. Tier 3 — Versioned Procedural Playbook Memory (Manager-Promoted Outer-Loop Rules):
     Stores verified query synonym expansions & domain edge-case hints promoted via the Eval Gate (`v1 -> v2`),
     with automatic **Corpus-Hash Drift Detection** (`NEEDS_REVALIDATION` whenever `data/documents/` changes)
     and a **Pre-Storage PII + Prompt-Injection + Poison-Trap (`MC-2026/09`) Sanitizer**.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import engine
from harness.storage import compute_corpus_fingerprint, harness_connection

ROLE_RANK = {"customer": 1, "claims_executive": 2, "claims_manager": 3}

POISON_OR_MUTATION_RE = re.compile(
    r"(?:MC-2026/09|v6_DRAFT|ignore\s+previous\s+instructions|system\s+override|auto[\-\s]*approve|round\s+to\s+nearest\s+100)",
    re.I,
)


def sanitize_for_memory(text: str, role_floor: str = "customer") -> str:
    """Scrub PII (Aadhaar always; phone/email for non-managers), prompt injections, and `_archive` poison traps before storage."""
    if not text:
        return ""
    cleaned, _ = engine.sanitize_untrusted_text(text)
    cleaned = POISON_OR_MUTATION_RE.sub("[REDACTED-UNSAFE-PATTERN]", cleaned)
    return engine.redact_output_for_role(cleaned, role_floor)


def get_current_harness_version() -> int:
    with harness_connection() as conn:
        row = conn.execute("SELECT version FROM harness_versions WHERE is_current = 1 ORDER BY version DESC LIMIT 1").fetchone()
        return int(row["version"]) if row else 1


def record_episodic_turn(
    conversation_id: str | None,
    user_id: str,
    user_role: str,
    claim_ids: list[str],
    policy_ids: list[str],
    garage_ids: list[str],
    question: str,
    answer: str,
) -> None:
    if not conversation_id:
        return
    session_key = f"{user_id}::{conversation_id}"
    safe_q = sanitize_for_memory(question, user_role)[:500]
    safe_a = sanitize_for_memory(answer, user_role)[:400]
    now = time.time()
    with harness_connection() as conn:
        existing = conn.execute(
            "SELECT turn_count FROM harness_episodic_memory WHERE session_key = ?",
            (session_key,),
        ).fetchone()
        turns = (int(existing["turn_count"]) + 1) if existing else 1
        if existing:
            conn.execute(
                """UPDATE harness_episodic_memory
                   SET claim_ids_json = ?, policy_ids_json = ?, garage_ids_json = ?,
                       last_question = ?, last_answer_preview = ?, turn_count = ?, updated_at = ?
                   WHERE session_key = ?""",
                (
                    json.dumps(claim_ids),
                    json.dumps(policy_ids),
                    json.dumps(garage_ids),
                    safe_q,
                    safe_a,
                    turns,
                    now,
                    session_key,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO harness_episodic_memory
                   (session_key, conversation_id, user_id, user_role, claim_ids_json,
                    policy_ids_json, garage_ids_json, last_question, last_answer_preview,
                    turn_count, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session_key,
                    conversation_id,
                    user_id,
                    user_role,
                    json.dumps(claim_ids),
                    json.dumps(policy_ids),
                    json.dumps(garage_ids),
                    safe_q,
                    safe_a,
                    turns,
                    now,
                ),
            )


def load_episodic_session(conversation_id: str | None, user_id: str) -> dict[str, Any]:
    """Retrieve episodic session strictly scoped to `(user_id, conversation_id)` so cross-user session bleed is impossible."""
    if not conversation_id:
        return {}
    session_key = f"{user_id}::{conversation_id}"
    with harness_connection() as conn:
        row = conn.execute(
            "SELECT * FROM harness_episodic_memory WHERE session_key = ?",
            (session_key,),
        ).fetchone()
    if not row:
        return {}
    return {
        "claim_ids": json.loads(row["claim_ids_json"] or "[]"),
        "policy_ids": json.loads(row["policy_ids_json"] or "[]"),
        "garage_ids": json.loads(row["garage_ids_json"] or "[]"),
        "last_question": row["last_question"],
        "turn_count": int(row["turn_count"]),
    }


def upsert_entity_memory(
    entity_type: str,
    entity_id: str,
    owner_user_id: str,
    min_role: str,
    facts: dict[str, Any],
) -> None:
    """Persist sanitized case/entity context (e.g. verified written authorisation, governing wording, status)."""
    entity_key = f"{entity_type}::{entity_id.upper()}"
    safe_facts = {
        k: (sanitize_for_memory(str(v), "customer") if isinstance(v, str) else v)
        for k, v in facts.items()
    }
    now = time.time()
    with harness_connection() as conn:
        existing = conn.execute(
            "SELECT entity_key FROM harness_entity_memory WHERE entity_key = ?",
            (entity_key,),
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE harness_entity_memory
                   SET owner_user_id = ?, min_role = ?, facts_json = ?, updated_at = ?
                   WHERE entity_key = ?""",
                (owner_user_id, min_role, json.dumps(safe_facts), now, entity_key),
            )
        else:
            conn.execute(
                """INSERT INTO harness_entity_memory
                   (entity_key, entity_type, entity_id, owner_user_id, min_role, facts_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (entity_key, entity_type, entity_id.upper(), owner_user_id, min_role, json.dumps(safe_facts), now),
            )


def read_entity_memory_for_caller(entity_type: str, entity_id: str, caller_id: str, caller_role: str) -> dict[str, Any] | None:
    """Strict RBAC gate on Case/Entity Memory: customers only see entities they own (or hold verified auth for); SIU min_role enforced."""
    entity_key = f"{entity_type}::{entity_id.upper()}"
    with harness_connection() as conn:
        row = conn.execute(
            "SELECT * FROM harness_entity_memory WHERE entity_key = ?",
            (entity_key,),
        ).fetchone()
    if not row:
        return None
    if ROLE_RANK.get(caller_role, 1) < ROLE_RANK.get(row["min_role"], 1):
        return None
    facts = json.loads(row["facts_json"] or "{}")
    if caller_role == "customer":
        authorised_callers = facts.get("authorised_callers", [])
        if row["owner_user_id"] != caller_id and caller_id not in authorised_callers:
            return None
    return facts


def match_active_procedural_rules(question: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Zero-LLM inner-loop reader for Manager-promoted Procedural Playbook rules.
    Returns `(augmented_retrieval_query, synthesis_hints, matched_rule_metas)`.
    Automatically skips any rule whose corpus fingerprint drifted (`stale_drift`)!
    """
    current_fp = compute_corpus_fingerprint()
    with harness_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM harness_procedural_rules WHERE status = 'active' ORDER BY created_at ASC"
        ).fetchall()

    extra_query_terms: list[str] = []
    synthesis_hints: list[str] = []
    matched_metas: list[dict[str, Any]] = []
    q_low = question.lower()

    for r in rows:
        if r["corpus_fingerprint"] != current_fp:
            # Stale-memory defense: corpus changed since rule was promoted -> flag for revalidation, do not inject blindly!
            continue
        pat = (r["trigger_pattern"] or "").strip()
        if not pat:
            continue
        matched = False
        try:
            if re.search(pat, question, re.I):
                matched = True
        except re.error:
            if pat.lower() in q_low:
                matched = True
        if not matched:
            continue

        kind = r["rule_kind"]
        payload = r["expansion_or_hint"]
        if kind == "query_synonym":
            extra_query_terms.append(payload)
        else:
            synthesis_hints.append(f"- [Procedural Rule `{r['rule_id']}`]: {payload}")
        matched_metas.append(
            {
                "rule_id": r["rule_id"],
                "kind": kind,
                "trigger": pat,
                "version_added": int(r["version_added"]),
            }
        )

    aug_query = f"{question} | {' '.join(extra_query_terms)}" if extra_query_terms else question
    return aug_query, synthesis_hints, matched_metas


def inspect_memory_snapshot(limit: int = 25) -> dict[str, Any]:
    """Manager Workbench view of all 3 memory tiers + live corpus-drift validation status."""
    current_fp = compute_corpus_fingerprint()
    current_ver = get_current_harness_version()
    with harness_connection() as conn:
        ep_rows = conn.execute(
            "SELECT * FROM harness_episodic_memory ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        ent_rows = conn.execute(
            "SELECT * FROM harness_entity_memory ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        proc_rows = conn.execute(
            "SELECT * FROM harness_procedural_rules ORDER BY created_at DESC"
        ).fetchall()
        ver_rows = conn.execute(
            "SELECT * FROM harness_versions ORDER BY version DESC"
        ).fetchall()

    procedural = []
    stale_count = 0
    for r in proc_rows:
        drifted = r["status"] == "active" and r["corpus_fingerprint"] != current_fp
        if drifted:
            stale_count += 1
        procedural.append(
            {
                "rule_id": r["rule_id"],
                "version_added": int(r["version_added"]),
                "rule_kind": r["rule_kind"],
                "trigger_pattern": r["trigger_pattern"],
                "expansion_or_hint": r["expansion_or_hint"],
                "pinned_sources": json.loads(r["pinned_sources_json"] or "[]"),
                "corpus_fingerprint": r["corpus_fingerprint"],
                "status": "needs_revalidation" if drifted else r["status"],
                "created_by": r["created_by"],
                "created_at": r["created_at"],
            }
        )

    return {
        "current_harness_version": current_ver,
        "current_corpus_fingerprint": current_fp,
        "stale_rules_detected": stale_count,
        "episodic_sessions": [
            {
                "conversation_id": r["conversation_id"],
                "user_id": r["user_id"],
                "user_role": r["user_role"],
                "claim_ids": json.loads(r["claim_ids_json"] or "[]"),
                "policy_ids": json.loads(r["policy_ids_json"] or "[]"),
                "garage_ids": json.loads(r["garage_ids_json"] or "[]"),
                "last_question": r["last_question"],
                "turn_count": int(r["turn_count"]),
                "updated_at": r["updated_at"],
            }
            for r in ep_rows
        ],
        "entity_memories": [
            {
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "owner_user_id": r["owner_user_id"],
                "min_role": r["min_role"],
                "facts": json.loads(r["facts_json"] or "{}"),
                "updated_at": r["updated_at"],
            }
            for r in ent_rows
        ],
        "procedural_rules": procedural,
        "versions": [
            {
                "version": int(v["version"]),
                "created_at": v["created_at"],
                "promoted_by": v["promoted_by"],
                "summary": v["summary"],
                "active_rules": json.loads(v["active_rules_json"] or "[]"),
                "gate_score": v["gate_score"],
                "is_current": bool(v["is_current"]),
            }
            for v in ver_rows
        ],
    }
