"""Pillar 4: Closed-Loop Feedback -> Improvement Engine (`app/harness/feedback_loop.py`).

Enforces strict Write-Privilege Separation & Automated Promotion Gating:
  1. Any caller (`customer`, `claims_executive`, `claims_manager`) can submit a 👍/👎 feedback signal
     on a trace or chat reply (`submit_feedback`).
  2. ONLY a `claims_manager` can synthesize/approve a Procedural Playbook Patch + Immutable Regression Test,
     run the Outer-Loop Eval Gate (`validate_and_promote_feedback`), or roll back a harness version (`rollback_version`).
  3. Every proposed patch passes through `sanitize_for_memory()` (blocking PII, prompt injections, and `_archive`
     poison traps) AND must score **100% on the Eval Gate** before bumping `harness_version` (`v1 -> v2`).
"""
from __future__ import annotations

import json
import re
import time
from typing import Any
import uuid

from harness.evals import append_feedback_regression_case, run_eval_suite
from harness.memory import get_current_harness_version, sanitize_for_memory
from harness.storage import compute_corpus_fingerprint, harness_connection

STOPWORDS = {
    "what", "when", "where", "which", "does", "under", "lanesure", "claim", "claims",
    "policy", "private", "car", "much", "will", "with", "from", "have", "that", "this",
    "about", "after", "before", "into", "their", "there", "would", "could", "should",
}


def _derive_trigger_pattern(question: str, custom_trigger: str | None = None) -> str:
    if custom_trigger and custom_trigger.strip():
        return custom_trigger.strip()[:120]
    tokens = [
        t.lower()
        for t in re.findall(r"[A-Za-z0-9\-]{4,}", question)
        if t.lower() not in STOPWORDS and not re.match(r"^(?:cl|ls|cu|st)\-", t.lower())
    ]
    if not tokens:
        return re.escape(question.strip()[:40])
    top_terms = tokens[:3]
    return r"(?=.*" + r")(?=.*".join(re.escape(w) for w in top_terms) + r")"


def build_candidate_patch(
    feedback_id: str,
    question: str,
    failure_tag: str,
    expected_value: Any,
    expected_source: str | None,
    manager_note: str,
    trigger_override: str | None = None,
) -> dict[str, Any]:
    """Deterministically compile a safe Procedural Playbook patch (query synonym or verified domain rule) from Manager feedback."""
    trigger = _derive_trigger_pattern(question, trigger_override)
    safe_note = sanitize_for_memory(manager_note, "customer")
    safe_src = sanitize_for_memory(expected_source or "", "customer")
    safe_val = sanitize_for_memory(str(expected_value), "customer") if expected_value is not None else ""

    if failure_tag in ("missing_synonym", "retrieval_miss"):
        rule_kind = "query_synonym"
        expansion = f"{safe_note} {safe_src}".strip() or safe_val
    else:
        rule_kind = "procedural_hint"
        parts = []
        if safe_note:
            parts.append(safe_note)
        if safe_src:
            parts.append(f"Governing citation: {safe_src}.")
        if safe_val:
            parts.append(f"Canonical value guideline: {safe_val}.")
        expansion = " ".join(parts) or "Verify hierarchy of authority (Contract Wording > Circular/Endorsement > Manual/SOP > FAQ)."

    return {
        "rule_id": f"rule-{feedback_id[-6:]}",
        "rule_kind": rule_kind,
        "trigger_pattern": trigger,
        "expansion_or_hint": expansion[:360],
        "pinned_sources": [safe_src] if safe_src else [],
        "corpus_fingerprint": compute_corpus_fingerprint(),
    }


def submit_feedback(
    submitted_by: str,
    submitted_role: str,
    rating: str,
    question: str,
    trace_id: str | None = None,
    failure_tag: str = "general",
    original_value: Any = None,
    expected_value: Any = None,
    expected_source: str | None = None,
    manager_note: str = "",
) -> dict[str, Any]:
    """Record thumbs-up / thumbs-down + optional correction note on a chat reply or trace."""
    fb_id = f"fb-{uuid.uuid4().hex[:8]}"
    now = time.time()
    clean_rating = "up" if rating == "up" else "down"
    safe_q = sanitize_for_memory(question, submitted_role)[:600]
    safe_note = sanitize_for_memory(manager_note, submitted_role)[:500]
    safe_src = sanitize_for_memory(expected_source or "", submitted_role)[:200]

    proposed = None
    if clean_rating == "down":
        proposed = build_candidate_patch(
            fb_id, safe_q, failure_tag, expected_value, safe_src, safe_note
        )

    with harness_connection() as conn:
        conn.execute(
            """INSERT INTO harness_feedback
               (feedback_id, trace_id, created_at, submitted_by, submitted_role,
                rating, failure_tag, question, original_value_json, expected_value_json,
                expected_source, manager_note, status, proposed_patch_json, gate_report_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                fb_id,
                trace_id,
                now,
                submitted_by,
                submitted_role,
                clean_rating,
                failure_tag,
                safe_q,
                json.dumps(original_value),
                json.dumps(expected_value),
                safe_src,
                safe_note,
                "acknowledged" if clean_rating == "up" else "open",
                json.dumps(proposed) if proposed else None,
                None,
            ),
        )
        if trace_id and clean_rating == "down":
            conn.execute(
                "UPDATE harness_traces SET needs_review = 1 WHERE trace_id = ?",
                (trace_id,),
            )

    return {
        "feedback_id": fb_id,
        "status": "acknowledged" if clean_rating == "up" else "open",
        "proposed_patch": proposed,
    }


def list_feedback(limit: int = 40) -> list[dict[str, Any]]:
    with harness_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM harness_feedback ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "feedback_id": r["feedback_id"],
            "trace_id": r["trace_id"],
            "created_at": r["created_at"],
            "submitted_by": r["submitted_by"],
            "submitted_role": r["submitted_role"],
            "rating": r["rating"],
            "failure_tag": r["failure_tag"],
            "question": r["question"],
            "original_value": json.loads(r["original_value_json"]) if r["original_value_json"] else None,
            "expected_value": json.loads(r["expected_value_json"]) if r["expected_value_json"] else None,
            "expected_source": r["expected_source"],
            "manager_note": r["manager_note"],
            "status": r["status"],
            "proposed_patch": json.loads(r["proposed_patch_json"]) if r["proposed_patch_json"] else None,
            "gate_report": json.loads(r["gate_report_json"]) if r["gate_report_json"] else None,
        }
        for r in rows
    ]


def validate_and_promote_feedback(
    feedback_id: str,
    manager_id: str,
    manager_role: str,
    trigger_override: str | None = None,
    hint_override: str | None = None,
    retrieval_mode: str = "hybrid_graph",
) -> dict[str, Any]:
    """Manager-Only Outer-Loop Promotion Flow:
      1. Compiles Procedural Rule + appends immutable Feedback Regression test case.
      2. Stages the rule, runs the Fast Smoke + Feedback Regression Eval Gate (`smoke_fast`).
      3. If 100% of scenarios pass (`failures == []`), promotes Harness Version `vN -> v(N+1)`!
      4. If ANY regression occurs, automatically rolls back the staged rule and marks gate failed.
    """
    if manager_role != "claims_manager":
        raise PermissionError("Only a Claims Manager can validate and promote Procedural Memory updates.")

    with harness_connection() as conn:
        row = conn.execute(
            "SELECT * FROM harness_feedback WHERE feedback_id = ?",
            (feedback_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Feedback {feedback_id} not found.")

    expected_val = json.loads(row["expected_value_json"]) if row["expected_value_json"] else None
    expected_src = row["expected_source"]
    note = hint_override.strip() if hint_override and hint_override.strip() else row["manager_note"]
    patch = build_candidate_patch(
        feedback_id,
        row["question"],
        row["failure_tag"],
        expected_val,
        expected_src,
        note,
        trigger_override=trigger_override,
    )

    cur_ver = get_current_harness_version()
    next_ver = cur_ver + 1
    now = time.time()

    # 1. Stage candidate rule into procedural memory
    with harness_connection() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO harness_procedural_rules
               (rule_id, version_added, rule_kind, trigger_pattern, expansion_or_hint,
                pinned_sources_json, corpus_fingerprint, status, created_by, source_feedback_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
            (
                patch["rule_id"],
                next_ver,
                patch["rule_kind"],
                patch["trigger_pattern"],
                patch["expansion_or_hint"],
                json.dumps(patch["pinned_sources"]),
                patch["corpus_fingerprint"],
                manager_id,
                feedback_id,
                now,
            ),
        )

    # 2. Append permanent regression test case if expected_value or should_refuse was supplied
    should_refuse = row["failure_tag"] == "should_refuse"
    reg_case = None
    if should_refuse or (expected_val is not None and str(expected_val).strip() != "") or (expected_src and expected_src.strip()):
        case_id = f"FB_{feedback_id[-4:].upper()}"
        reg_case = append_feedback_regression_case(
            case_id=case_id,
            question=row["question"],
            user_id=manager_id,
            user_role="claims_manager",
            expected_value=expected_val,
            expected_source=expected_src,
            should_refuse=should_refuse,
        )

    # 3. Execute Outer-Loop Eval Gate (`smoke_fast` includes 10 core scenarios + all feedback_regression cases!)
    gate_run = run_eval_suite(suite_name="smoke_fast", retrieval_mode=retrieval_mode, persist=True)
    gate_passed = gate_run["scenarios_passed"] == gate_run["scenarios_total"] and gate_run["points_earned"] == gate_run["points_total"]

    gate_score_str = (
        f"{gate_run['points_earned']}/{gate_run['points_total']} pts "
        f"({gate_run['scenarios_passed']}/{gate_run['scenarios_total']} scenarios)"
    )

    if gate_passed:
        with harness_connection() as conn:
            active_rows = conn.execute(
                "SELECT rule_id FROM harness_procedural_rules WHERE status = 'active'"
            ).fetchall()
            active_ids = [r["rule_id"] for r in active_rows]
            conn.execute("UPDATE harness_versions SET is_current = 0")
            conn.execute(
                """INSERT OR REPLACE INTO harness_versions
                   (version, created_at, promoted_by, summary, active_rules_json, gate_score, is_current)
                   VALUES (?, ?, ?, ?, ?, ?, 1)""",
                (
                    next_ver,
                    now,
                    manager_id,
                    f"Promoted {patch['rule_id']} ({patch['rule_kind']}) from {feedback_id}",
                    json.dumps(active_ids),
                    gate_score_str,
                ),
            )
            conn.execute(
                """UPDATE harness_feedback
                   SET status = 'promoted', proposed_patch_json = ?, gate_report_json = ?
                   WHERE feedback_id = ?""",
                (json.dumps(patch), json.dumps(gate_run), feedback_id),
            )
            if row["trace_id"]:
                conn.execute(
                    "UPDATE harness_traces SET needs_review = 0 WHERE trace_id = ?",
                    (row["trace_id"]),
                ) if False else None
                conn.execute(
                    "UPDATE harness_traces SET needs_review = 0 WHERE trace_id = ?",
                    (row["trace_id"],),
                )
        return {
            "promoted": True,
            "new_version": next_ver,
            "rule": patch,
            "regression_case": reg_case,
            "gate_run": gate_run,
        }

    # Gate failed -> rollback staged rule automatically!
    with harness_connection() as conn:
        conn.execute(
            "UPDATE harness_procedural_rules SET status = 'rejected_by_gate' WHERE rule_id = ?",
            (patch["rule_id"],),
        )
        conn.execute(
            """UPDATE harness_feedback
               SET status = 'gate_failed', proposed_patch_json = ?, gate_report_json = ?
               WHERE feedback_id = ?""",
            (json.dumps(patch), json.dumps(gate_run), feedback_id),
        )
    return {
        "promoted": False,
        "new_version": cur_ver,
        "rule": patch,
        "regression_case": reg_case,
        "gate_run": gate_run,
    }


def rollback_harness_version(target_version: int, manager_id: str, manager_role: str) -> dict[str, Any]:
    """1-Click Manager Rollback to any previous Harness Version."""
    if manager_role != "claims_manager":
        raise PermissionError("Only a Claims Manager can roll back harness versions.")

    with harness_connection() as conn:
        ver_row = conn.execute(
            "SELECT * FROM harness_versions WHERE version = ?",
            (target_version,),
        ).fetchone()
        if not ver_row:
            raise ValueError(f"Harness version v{target_version} does not exist.")
        allowed_rules = set(json.loads(ver_row["active_rules_json"] or "[]"))
        all_rules = conn.execute("SELECT rule_id FROM harness_procedural_rules").fetchall()
        for r in all_rules:
            rid = r["rule_id"]
            new_st = "active" if rid in allowed_rules else "rolled_back"
            conn.execute("UPDATE harness_procedural_rules SET status = ? WHERE rule_id = ?", (new_st, rid))
        conn.execute("UPDATE harness_versions SET is_current = 0")
        conn.execute("UPDATE harness_versions SET is_current = 1 WHERE version = ?", (target_version,))

    return {
        "rolled_back_to": target_version,
        "active_rules": sorted(allowed_rules),
        "performed_by": manager_id,
    }
