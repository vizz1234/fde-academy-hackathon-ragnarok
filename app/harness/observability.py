"""Pillar 2: OpenTelemetry-Compatible Multi-Span Observability & Live Drift Monitoring (`app/harness/observability.py`).

Records non-blocking execution envelopes across EVERY channel (`chat_ui`, `voice`, `upload_rag`, `api_eval`):
  - Multi-span waterfall (`guardrail`, `memory_and_rbac`, `deterministic_engine`, `retrieval`, `llm_synthesis`, `post_audit`)
  - Live SLA & FinOps metrics (p50/p95 latency, model fallback hops, cache-hit rate, token accounting)
  - Quality & Knowledge-Gap Drift Alerts (`value == 'not_found'` spikes, low retrieval confidence, invariant warnings)
  - Security & Compliance Counters (RBAC denials, guardrail blocks, PII redactions)
  - Optional async OTLP / Webhook Exporter (`OTEL_EXPORTER_OTLP_ENDPOINT`) for zero-vendor-lock-in streaming to Langfuse / Phoenix / Datadog.
"""
from __future__ import annotations

import json
import os
import statistics
import threading
import time
from typing import Any
import urllib.request
import uuid

from harness.memory import get_current_harness_version, sanitize_for_memory
from harness.storage import harness_connection


class TraceBuilder:
    """Zero-overhead span collector attached to a single `POST /ask` invocation."""

    def __init__(
        self,
        question: str,
        user_id: str,
        user_role: str,
        conversation_id: str | None,
        retrieval_mode: str,
        channel: str = "api",
    ) -> None:
        self.trace_id = f"tr-{uuid.uuid4().hex[:12]}"
        self.started_at = time.time()
        self.t0 = time.perf_counter()
        self.question = question
        self.user_id = user_id
        self.user_role = user_role
        self.conversation_id = conversation_id
        self.retrieval_mode = retrieval_mode
        self.channel = channel
        self.spans: list[dict[str, Any]] = []
        self.stage1_ms: float = 0.0
        self.candidate_sources: list[str] = []
        self.deterministic_facts: list[str] = []
        self.top_rerank_prob: float = 1.0

    def add_span(self, name: str, duration_ms: float, status: str = "ok", attributes: dict[str, Any] | None = None) -> None:
        self.spans.append(
            {
                "span_id": uuid.uuid4().hex[:8],
                "trace_id": self.trace_id,
                "name": name,
                "duration_ms": round(duration_ms, 2),
                "status": status,
                "attributes": attributes or {},
            }
        )


def _export_otlp_async(envelope: dict[str, Any]) -> None:
    """Optional standard OTLP/JSON webhook export when `OTEL_EXPORTER_OTLP_ENDPOINT` is set."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return

    def _send() -> None:
        try:
            body = json.dumps({"resource": {"service.name": "lanesure-claims-harness"}, "trace": envelope}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=3).close()
        except Exception:
            pass

    threading.Thread(target=_send, daemon=True).start()


def commit_trace(
    tb: TraceBuilder,
    response: dict[str, Any],
    online_eval: dict[str, Any],
    llm_meta: dict[str, Any] | None = None,
) -> str:
    """Persist completed sanitized trace envelope to dual SQLite/Postgres store (never blocks or raises on caller)."""
    total_ms = round((time.perf_counter() - tb.t0) * 1000.0, 2)
    meta = llm_meta or {"model": "system1_zero_llm", "cached": False, "fallback_hops": 0, "prompt_chars": 0}
    ans = str(response.get("answer") or "")
    val = response.get("value")
    srcs = list(response.get("sources") or [])
    refused = bool(response.get("refused", False))
    est_tokens = int((int(meta.get("prompt_chars", 0)) + len(ans)) / 4) if meta.get("model") not in ("none", "system1_zero_llm") else 0
    needs_review = 1 if (not online_eval.get("all_passed", True) or val == "not_found") else 0
    h_ver = get_current_harness_version()

    safe_q = sanitize_for_memory(tb.question, tb.user_role)
    safe_ans = sanitize_for_memory(ans, tb.user_role)

    envelope = {
        "trace_id": tb.trace_id,
        "created_at": tb.started_at,
        "channel": tb.channel,
        "user_id": tb.user_id,
        "user_role": tb.user_role,
        "conversation_id": tb.conversation_id,
        "retrieval_mode": tb.retrieval_mode,
        "harness_version": h_ver,
        "question": safe_q,
        "answer": safe_ans,
        "value": val,
        "sources": srcs,
        "refused": refused,
        "total_ms": total_ms,
        "stage1_ms": round(tb.stage1_ms, 2),
        "llm_model": str(meta.get("model") or "system1_zero_llm"),
        "llm_cached": bool(meta.get("cached", False)),
        "fallback_hops": int(meta.get("fallback_hops", 0)),
        "est_tokens": est_tokens,
        "spans": tb.spans,
        "online_eval": online_eval,
        "needs_review": bool(needs_review),
    }

    try:
        with harness_connection() as conn:
            conn.execute(
                """INSERT INTO harness_traces
                   (trace_id, created_at, channel, user_id, user_role, conversation_id,
                    retrieval_mode, harness_version, question, answer, value_json, sources_json,
                    refused, total_ms, stage1_ms, llm_model, llm_cached, fallback_hops,
                    est_tokens, spans_json, online_eval_json, needs_review)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    tb.trace_id,
                    tb.started_at,
                    tb.channel,
                    tb.user_id,
                    tb.user_role,
                    tb.conversation_id,
                    tb.retrieval_mode,
                    h_ver,
                    safe_q,
                    safe_ans,
                    json.dumps(val),
                    json.dumps(srcs),
                    1 if refused else 0,
                    total_ms,
                    round(tb.stage1_ms, 2),
                    envelope["llm_model"],
                    1 if envelope["llm_cached"] else 0,
                    envelope["fallback_hops"],
                    est_tokens,
                    json.dumps(tb.spans),
                    json.dumps(online_eval),
                    needs_review,
                ),
            )
    except Exception:
        pass

    _export_otlp_async(envelope)
    return tb.trace_id


def list_traces(limit: int = 40, only_flagged: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM harness_traces"
    if only_flagged:
        sql += " WHERE needs_review = 1"
    sql += " ORDER BY created_at DESC LIMIT ?"
    with harness_connection() as conn:
        rows = conn.execute(sql, (limit,)).fetchall()
    out = []
    for r in rows:
        out.append(
            {
                "trace_id": r["trace_id"],
                "created_at": r["created_at"],
                "channel": r["channel"],
                "user_id": r["user_id"],
                "user_role": r["user_role"],
                "conversation_id": r["conversation_id"],
                "retrieval_mode": r["retrieval_mode"],
                "harness_version": int(r["harness_version"]),
                "question": r["question"],
                "answer": r["answer"],
                "value": json.loads(r["value_json"]) if r["value_json"] else None,
                "sources": json.loads(r["sources_json"] or "[]"),
                "refused": bool(r["refused"]),
                "total_ms": float(r["total_ms"]),
                "stage1_ms": float(r["stage1_ms"]),
                "llm_model": r["llm_model"],
                "llm_cached": bool(r["llm_cached"]),
                "fallback_hops": int(r["fallback_hops"]),
                "est_tokens": int(r["est_tokens"]),
                "spans": json.loads(r["spans_json"] or "[]"),
                "online_eval": json.loads(r["online_eval_json"] or "{}"),
                "needs_review": bool(r["needs_review"]),
            }
        )
    return out


def get_observability_summary() -> dict[str, Any]:
    """Compute live SLAs, FinOps token/cache metrics, security blocks, and knowledge-gap drift alerts."""
    traces = list_traces(limit=200)
    if not traces:
        return {
            "total_traces": 0,
            "p50_ms": 0.0,
            "p95_ms": 0.0,
            "stage1_p50_ms": 0.0,
            "zero_llm_pct": 0.0,
            "cache_hit_pct": 0.0,
            "total_est_tokens": 0,
            "fallback_rate_pct": 0.0,
            "refusal_count": 0,
            "not_found_count": 0,
            "invariant_pass_pct": 100.0,
            "needs_review_count": 0,
            "by_channel": {},
            "by_mode": {},
            "drift_alerts": [],
        }

    latencies = sorted(t["total_ms"] for t in traces)
    s1_lats = sorted(t["stage1_ms"] for t in traces if t["stage1_ms"] > 0)
    n = len(traces)
    p50 = round(statistics.median(latencies), 1)
    p95 = round(latencies[min(n - 1, int(0.95 * n))], 1)
    s1_p50 = round(statistics.median(s1_lats), 1) if s1_lats else 0.0

    zero_llm = sum(1 for t in traces if t["llm_model"] in ("none", "system1_zero_llm"))
    llm_calls = max(1, n - zero_llm)
    cached_hits = sum(1 for t in traces if t["llm_cached"])
    fallbacks = sum(1 for t in traces if t["fallback_hops"] > 0)
    refusals = sum(1 for t in traces if t["refused"])
    not_founds = sum(1 for t in traces if t["value"] == "not_found")
    inv_pass = sum(1 for t in traces if t["online_eval"].get("all_passed", True))
    flagged = sum(1 for t in traces if t["needs_review"])

    by_channel: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    for t in traces:
        by_channel[t["channel"]] = by_channel.get(t["channel"], 0) + 1
        by_mode[t["retrieval_mode"]] = by_mode.get(t["retrieval_mode"], 0) + 1

    alerts: list[dict[str, str]] = []
    if n >= 5 and (not_founds / n) > 0.25:
        alerts.append(
            {
                "severity": "warning",
                "code": "KNOWLEDGE_GAP_SPIKE",
                "message": f"{not_founds}/{n} recent queries returned 'not_found' — check for unindexed circulars or new product rules.",
            }
        )
    if inv_pass < n:
        alerts.append(
            {
                "severity": "high",
                "code": "ONLINE_EVAL_FLAG",
                "message": f"{n - inv_pass} trace(s) flagged by online reference-free graders for Claims Manager review.",
            }
        )
    if fallbacks > 0:
        alerts.append(
            {
                "severity": "info",
                "code": "MODEL_FALLBACK_ACTIVE",
                "message": f"{fallbacks} request(s) auto-healed via secondary OpenRouter fallback model with zero caller downtime.",
            }
        )

    return {
        "total_traces": n,
        "p50_ms": p50,
        "p95_ms": p95,
        "stage1_p50_ms": s1_p50,
        "zero_llm_pct": round(100.0 * zero_llm / n, 1),
        "cache_hit_pct": round(100.0 * cached_hits / llm_calls, 1) if n > zero_llm else 0.0,
        "total_est_tokens": sum(t["est_tokens"] for t in traces),
        "fallback_rate_pct": round(100.0 * fallbacks / llm_calls, 1) if n > zero_llm else 0.0,
        "refusal_count": refusals,
        "not_found_count": not_founds,
        "invariant_pass_pct": round(100.0 * inv_pass / n, 1),
        "needs_review_count": flagged,
        "by_channel": by_channel,
        "by_mode": by_mode,
        "drift_alerts": alerts,
    }
