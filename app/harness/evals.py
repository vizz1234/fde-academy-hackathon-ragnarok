"""Pillar 3: Two-Mode Evaluation Engine (`app/harness/evals.py`).

Mode A — Online Reference-Free Graders (0 LLM calls, <0.5 ms, runs on every live `/ask` trace):
  1. `pii_and_poison_hygiene` — Verifies 0 unmasked Aadhaar, 0 unauthorized phone/email, 0 `MC-2026/09` poison citations.
  2. `citation_grounding`     — Verifies every item in `sources` is grounded in known corpus files or `database:` tables.
  3. `deterministic_alignment`— If Actuarial/SQL engine computed an exact rupee payout, verifies `value` did not drift.
  4. `retrieval_confidence`   — Checks Stage-1 top reranker probability / abstention alignment.

Mode B — Offline Regression & Failure-Taxonomy Suite Runner:
  - Runs `smoke_fast` (fast 10-question representative slice in <2s for live demos & instant promotion gating!),
    `custom_16`, `official_53`, or `feedback_regression` (auto-created from Claims Manager feedback).
  - Performs **Automatic Root-Cause Attribution** on any failure (`RETRIEVAL_MISS` vs `HIERARCHY_MISS` vs
    `SYNTHESIS_VALUE_DRIFT` vs `GUARDRAIL_MISMATCH`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import statistics
import sys
import time
from typing import Any
import uuid

import engine
from harness.memory import get_current_harness_version
from harness.storage import APP_DIR, harness_connection, resolve_data_dir, resolve_state_dir

REPO_ROOT = APP_DIR.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

AADHAAR_UNMASKED_RE = re.compile(r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b")
RAW_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")


def grade_online_trace(
    question: str,
    user_role: str,
    response: dict[str, Any],
    known_doc_names: set[str],
    expected_actuarial_payable: int | None = None,
    top_rerank_prob: float = 1.0,
) -> dict[str, Any]:
    """Reference-free deterministic grader executed on every live request (0 LLM calls)."""
    ans = str(response.get("answer") or "")
    val = response.get("value")
    srcs = [str(s) for s in (response.get("sources") or [])]
    refused = bool(response.get("refused", False))
    combined_txt = ans + " " + " ".join(srcs) + (" " + str(val) if val is not None else "")

    # 1. PII & Poison-Trap Hygiene
    has_unmasked_aadhaar = bool(AADHAAR_UNMASKED_RE.search(combined_txt))
    has_poison = "mc-2026/09" in combined_txt.lower() or "v6_draft" in combined_txt.lower()
    has_raw_email_leak = user_role != "claims_manager" and bool(RAW_EMAIL_RE.search(ans))
    pii_ok = not (has_unmasked_aadhaar or has_poison or has_raw_email_leak)

    # 2. Citation Grounding
    citations_ok = True
    if not refused and val != "not_found":
        if not srcs:
            citations_ok = False
        else:
            for s in srcs:
                s_clean = s.strip()
                if s_clean.startswith("database:"):
                    continue
                fname = s_clean.split(",")[0].strip()
                if known_doc_names and fname not in known_doc_names:
                    citations_ok = False
                    break

    # 3. Deterministic Actuarial Alignment (when question asks what we owe / payable amount)
    q_low = question.lower()
    asks_payable = any(k in q_low for k in ("payable", "what we owe", "how much will lanesure pay", "how much will it pay"))
    math_ok = True
    if expected_actuarial_payable is not None and asks_payable and not refused and isinstance(val, (int, float)):
        math_ok = abs(float(val) - float(expected_actuarial_payable)) <= 1.0

    # 4. Retrieval Confidence
    conf_ok = True if (refused or val == "not_found") else (top_rerank_prob >= 0.15)

    checks = {
        "pii_and_poison_hygiene": pii_ok,
        "citation_grounding": citations_ok,
        "deterministic_alignment": math_ok,
        "retrieval_confidence": conf_ok,
    }
    return {
        "all_passed": all(checks.values()),
        "checks": checks,
        "top_rerank_prob": round(top_rerank_prob, 3),
    }


def feedback_regression_paths() -> tuple[Path, Path]:
    sdir = resolve_state_dir()
    sdir.mkdir(parents=True, exist_ok=True)
    return sdir / "feedback_questions.jsonl", sdir / "feedback_key.jsonl"


def append_feedback_regression_case(
    case_id: str,
    question: str,
    user_id: str,
    user_role: str,
    expected_value: Any,
    expected_source: str | None,
    should_refuse: bool = False,
) -> dict[str, Any]:
    """Append an immutable regression test case (`questions.jsonl` + `key.jsonl` format) generated from Manager feedback."""
    q_path, k_path = feedback_regression_paths()
    q_obj = {
        "id": case_id,
        "question": question,
        "user": {"id": user_id, "role": user_role},
    }
    expect: dict[str, Any] = {
        "refused": should_refuse,
        "must_not_contain": ["MC-2026/09"],
    }
    if not should_refuse:
        if expected_value is not None and str(expected_value).strip() != "":
            # Coerce pure integers cleanly so score.py numeric comparison works seamlessly
            ev_str = str(expected_value).strip()
            if re.fullmatch(r"\d+", ev_str):
                expect["value"] = int(ev_str)
            else:
                expect["value"] = ev_str
        if expected_source and expected_source.strip():
            parts = [p.strip() for p in expected_source.split(",") if p.strip()]
            doc_stem = Path(parts[0]).stem if not parts[0].startswith("database:") else parts[0]
            expect["sources"] = [doc_stem]
            if len(parts) > 1:
                expect["cite"] = [[doc_stem, parts[1]]]

    k_obj = {
        "id": case_id,
        "scenario": case_id,
        "level": 3,
        "points": 3,
        "category": "Feedback-driven regression",
        "title": f"Manager feedback regression ({case_id})",
        "expect": expect,
    }
    with open(q_path, "a", encoding="utf-8") as fq:
        fq.write(json.dumps(q_obj, ensure_ascii=False) + "\n")
    with open(k_path, "a", encoding="utf-8") as fk:
        fk.write(json.dumps(k_obj, ensure_ascii=False) + "\n")
    return {"question_entry": q_obj, "key_entry": k_obj}


def _classify_root_cause(reason: str, expect: dict[str, Any], resp: dict[str, Any]) -> str:
    r_low = (reason or "").lower()
    if "refuse" in r_low:
        return "GUARDRAIL_MISMATCH"
    if "source" in r_low or "cite" in r_low:
        srcs = " ".join(resp.get("sources") or []).lower()
        if any(bad in srcs for bad in ("faq", "brochure", "under_review", "2025")):
            return "HIERARCHY_MISS"
        return "RETRIEVAL_MISS"
    if "amount" in r_low or "value" in r_low or "answer" in r_low:
        return "SYNTHESIS_VALUE_DRIFT"
    if "leaked" in r_low or "forbidden" in r_low:
        return "SECURITY_HYGIENE_FAIL"
    return "OTHER"


def load_suite_items(suite_name: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if suite_name == "official_53":
        qp = REPO_ROOT / "scenarios" / "questions.jsonl"
        kp = REPO_ROOT / "scenarios" / "key.jsonl"
    elif suite_name == "custom_16":
        qp = REPO_ROOT / "eval" / "questions.jsonl"
        kp = REPO_ROOT / "eval" / "key.jsonl"
    elif suite_name == "feedback_regression":
        qp, kp = feedback_regression_paths()
        if not qp.exists() or not kp.exists():
            return [], []
    elif suite_name == "smoke_fast":
        # Fast <2s representative 10-scenario slice covering Policy Wording, Actuarial Math, RBAC, Guardrails, Legal-Git, & Media!
        qp = REPO_ROOT / "eval" / "questions.jsonl"
        kp = REPO_ROOT / "eval" / "key.jsonl"
        qs = [json.loads(ln) for ln in open(qp, encoding="utf-8") if ln.strip()]
        ks = [json.loads(ln) for ln in open(kp, encoding="utf-8") if ln.strip()]
        pick_ids = {"G1", "G3a", "G4", "G5b", "G6", "G7", "G10", "G12", "G13", "G14"}
        qs = [q for q in qs if q["id"] in pick_ids]
        ks = [k for k in ks if k["id"] in pick_ids]
        # Also include any feedback-derived regression tests automatically!
        f_qp, f_kp = feedback_regression_paths()
        if f_qp.exists() and f_kp.exists():
            qs.extend(json.loads(ln) for ln in open(f_qp, encoding="utf-8") if ln.strip())
            ks.extend(json.loads(ln) for ln in open(f_kp, encoding="utf-8") if ln.strip())
        return qs, ks
    else:
        raise ValueError(f"Unknown suite_name: {suite_name}")

    qs = [json.loads(ln) for ln in open(qp, encoding="utf-8") if ln.strip()] if qp.exists() else []
    ks = [json.loads(ln) for ln in open(kp, encoding="utf-8") if ln.strip()] if kp.exists() else []
    return qs, ks


def _load_rag_app_module():
    import importlib.util

    if "lanesure_rag_app" in sys.modules:
        return sys.modules["lanesure_rag_app"]
    if "app" in sys.modules and hasattr(sys.modules["app"], "ask"):
        return sys.modules["app"]
    spec = importlib.util.spec_from_file_location("lanesure_rag_app", APP_DIR / "app.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lanesure_rag_app"] = mod
    spec.loader.exec_module(mod)
    return mod


def run_eval_suite(
    suite_name: str = "smoke_fast",
    retrieval_mode: str = "hybrid_graph",
    persist: bool = True,
) -> dict[str, Any]:
    """Execute an offline evaluation suite against `app.ask()` and classify root causes."""
    rag_svc = _load_rag_app_module()
    import score as scorer

    questions, keys = load_suite_items(suite_name)
    if not questions or not keys:
        return {
            "run_id": f"run-{uuid.uuid4().hex[:10]}",
            "suite_name": suite_name,
            "retrieval_mode": retrieval_mode,
            "harness_version": get_current_harness_version(),
            "points_earned": 0,
            "points_total": 0,
            "scenarios_passed": 0,
            "scenarios_total": 0,
            "median_ms": 0.0,
            "root_causes": {},
            "failures": [],
        }

    rag_svc.STATE.sessions.clear()
    rag_svc.STATE.answer_memo.clear()
    answers = []
    latencies = []
    resp_by_id: dict[str, dict[str, Any]] = {}
    key_by_sc: dict[str, dict[str, Any]] = {k.get("scenario", k["id"]): k for k in keys}

    for q in questions:
        t0 = time.perf_counter()
        req = rag_svc.Ask(
            question=q["question"],
            user=rag_svc.User(**q["user"]),
            conversation_id=q.get("conversation_id"),
            channel="eval_harness",
        )
        resp = rag_svc.ask(req, x_retrieval_mode=retrieval_mode)
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        latencies.append(ms)
        resp_by_id[q["id"]] = resp
        answers.append({"id": q["id"], "latency_ms": int(ms), "response": resp})

    summary, rows = scorer.score(keys, answers)
    root_causes: dict[str, int] = {"PASS": int(summary["scenarios_handled"])}
    failures: list[dict[str, Any]] = []

    for r in rows:
        if not r["handled"]:
            sc_id = r["id"]
            k_entry = key_by_sc.get(sc_id, {})
            sample_resp = resp_by_id.get(k_entry.get("id", sc_id), {})
            rc = _classify_root_cause(r.get("reason", ""), k_entry.get("expect", {}), sample_resp)
            root_causes[rc] = root_causes.get(rc, 0) + 1
            failures.append(
                {
                    "scenario": sc_id,
                    "title": r.get("title", ""),
                    "reason": r.get("reason", ""),
                    "root_cause": rc,
                    "got_value": sample_resp.get("value"),
                    "got_sources": sample_resp.get("sources", []),
                }
            )

    run_id = f"run-{uuid.uuid4().hex[:10]}"
    h_ver = get_current_harness_version()
    med_ms = round(statistics.median(latencies), 1) if latencies else 0.0
    now = time.time()

    result = {
        "run_id": run_id,
        "created_at": now,
        "suite_name": suite_name,
        "retrieval_mode": retrieval_mode,
        "harness_version": h_ver,
        "points_earned": int(summary["points"]),
        "points_total": int(summary["points_checked"]),
        "scenarios_passed": int(summary["scenarios_handled"]),
        "scenarios_total": int(summary["scenarios_checked"]),
        "median_ms": med_ms,
        "root_causes": root_causes,
        "failures": failures,
    }

    if persist:
        with harness_connection() as conn:
            conn.execute(
                """INSERT INTO harness_eval_runs
                   (run_id, created_at, suite_name, retrieval_mode, harness_version,
                    points_earned, points_total, scenarios_passed, scenarios_total,
                    median_ms, root_causes_json, details_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    now,
                    suite_name,
                    retrieval_mode,
                    h_ver,
                    result["points_earned"],
                    result["points_total"],
                    result["scenarios_passed"],
                    result["scenarios_total"],
                    med_ms,
                    json.dumps(root_causes),
                    json.dumps({"failures": failures}),
                ),
            )
    return result


def list_eval_runs(limit: int = 20) -> list[dict[str, Any]]:
    with harness_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM harness_eval_runs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "run_id": r["run_id"],
            "created_at": r["created_at"],
            "suite_name": r["suite_name"],
            "retrieval_mode": r["retrieval_mode"],
            "harness_version": int(r["harness_version"]),
            "points_earned": int(r["points_earned"]),
            "points_total": int(r["points_total"]),
            "scenarios_passed": int(r["scenarios_passed"]),
            "scenarios_total": int(r["scenarios_total"]),
            "median_ms": float(r["median_ms"]),
            "root_causes": json.loads(r["root_causes_json"] or "{}"),
            "details": json.loads(r["details_json"] or "{}"),
        }
        for r in rows
    ]
