"""Claims Manager analytics, portfolio economics, and 3-architecture RAG mode control."""

import os
from contextlib import suppress

from . import blob_store, config, corpus, db, memory, store

RETRIEVAL_MODES = ("hybrid_graph", "vectorless_ml", "vectorless_llm")

ARCHITECTURE_CATALOG = [
    {
        "id": "hybrid_graph",
        "name": "Hybrid Vector + BM25 + Legal-Git Graph",
        "short_label": "Vector + Legal-Git",
        "llm_calls_per_query": 1,
        "system1_zero_llm_pct": 12,
        "official_score": "110 / 110",
        "custom_score": "38 / 38",
        "scaling": "O(log N) + O(25)",
        "stage1_ms": {"100": 292, "500": 243, "2000": 257, "10000": 290},
        "routing_tokens_per_query": {"100": 0, "500": 0, "2000": 0, "10000": 0},
        "ram_footprint": "~450 MB (ONNX embeddings + reranker; high chunking upkeep)",
        "summary": "Dense bge-small-en-v1.5 + Atomic BM25 + RRF + Top-25 Cross-Encoder + Legal-Git supersession graph.",
        "best_for": "Growing or enterprise data rooms (N >= 500) needing flat ~290ms Stage-1 latency at 10,000+ docs.",
    },
    {
        "id": "vectorless_ml",
        "name": "Vectorless Descriptor + Local ML Router",
        "short_label": "Vectorless ML",
        "llm_calls_per_query": 1,
        "system1_zero_llm_pct": 12,
        "official_score": "110 / 110",
        "custom_score": "38 / 38",
        "scaling": "O(N) local ML",
        "stage1_ms": {"100": 915, "500": 4129, "2000": 17773, "10000": 97681},
        "routing_tokens_per_query": {"100": 0, "500": 0, "2000": 0, "10000": 0},
        "ram_footprint": "~180 MB (0 vector DB, 0 chunking upkeep; Pydantic L0001..LNNNN audit)",
        "summary": "Zero embeddings; scores Document Descriptors locally via ONNX / Kev + Pydantic line-span verification.",
        "best_for": "Compact regulatory rooms like LaneSure today (N ~ 100) wanting zero vector-index upkeep & line-level proof.",
    },
    {
        "id": "vectorless_llm",
        "name": "Vectorless Descriptor + LLM Choice Router",
        "short_label": "Vectorless LLM",
        "llm_calls_per_query": 2,
        "system1_zero_llm_pct": 12,
        "official_score": "110 / 110",
        "custom_score": "38 / 38",
        "scaling": "O(N) prompt tokens",
        "stage1_ms": {"100": 2500, "500": 4200, "2000": 8500, "10000": 22000},
        "routing_tokens_per_query": {"100": 4500, "500": 22500, "2000": 90000, "10000": 450000},
        "ram_footprint": "~20 MB local RAM (0 local ML models; 2x external API calls & O(N) prompt tokens)",
        "summary": "Sends full Document Descriptor catalog to an LLM Choice router, then synthesizes & verifies line spans.",
        "best_for": "Serverless / ultra-low-RAM containers at N <= 100 with paid high-RPM LLM quotas (overflows context at N >= 2,000).",
    },
]


def is_manager(owner: str, requested_role: str | None = None) -> bool:
    if owner == "ST-031":
        return True
    return owner.startswith("ST-") and requested_role == "claims_manager"


def require_manager(owner: str, requested_role: str | None = None) -> None:
    if not is_manager(owner, requested_role):
        raise PermissionError("Manager dashboard is restricted to Claims Managers.")


def _mode_file():
    return config.STATE_DIR / "retrieval_mode.txt"


def get_active_mode() -> str:
    path = _mode_file()
    if path.exists():
        saved = path.read_text(encoding="utf-8").strip().lower()
        if saved in RETRIEVAL_MODES:
            return saved
    env_default = os.getenv("RETRIEVAL_MODE", "hybrid_graph").strip().lower()
    return env_default if env_default in RETRIEVAL_MODES else "hybrid_graph"


def set_active_mode(mode: str) -> str:
    clean = mode.strip().lower()
    if clean not in RETRIEVAL_MODES:
        raise ValueError(f"Mode must be one of: {', '.join(RETRIEVAL_MODES)}")
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    _mode_file().write_text(clean, encoding="utf-8")
    return clean


def _safe_state_counts() -> tuple[int, int]:
    uploads = 0
    conversations = 0
    with suppress(Exception), store.connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM documents").fetchone()
        uploads = int(row["cnt"])
    with suppress(Exception), memory.connection() as conn:
        row = conn.execute(
            "SELECT COUNT(DISTINCT conversation_id) AS cnt FROM turns"
        ).fetchone()
        conversations = int(row["cnt"])
    return uploads, conversations


def summary(owner: str, requested_role: str | None = None) -> dict:
    require_manager(owner, requested_role)
    with db.claims_connection() as conn:
        source = conn.source

        pol = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(premium), 0) AS premium_sum, "
            "COALESCE(AVG(idv), 0) AS avg_idv FROM policies"
        ).fetchone()
        gar = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(AVG(rating), 0) AS avg_rating FROM garages"
        ).fetchone()
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt, "
            "COALESCE(SUM(estimate_amount), 0) AS estimate_sum, "
            "COALESCE(SUM(payable_amount), 0) AS payable_sum "
            "FROM claims GROUP BY status ORDER BY cnt DESC"
        ).fetchall()
        mode_rows = conn.execute(
            "SELECT mode, COUNT(*) AS cnt FROM claims GROUP BY mode ORDER BY cnt DESC"
        ).fetchall()
        fraud_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(estimate_amount), 0) AS estimate_sum "
            "FROM claims WHERE fraud_flag = 1"
        ).fetchone()
        referred_rows = conn.execute(
            "SELECT claim_no, loss_city, cause, estimate_amount, intimation_date "
            "FROM claims WHERE status = 'referred' "
            "ORDER BY estimate_amount DESC LIMIT 6"
        ).fetchall()
        griev_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM grievances GROUP BY status"
        ).fetchall()
        pay_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total_paid FROM payments"
        ).fetchone()
        mat_rows = conn.execute(
            "SELECT material, COUNT(*) AS cnt, "
            "COALESCE(SUM(part_cost), 0) AS parts_sum, "
            "COALESCE(SUM(labour_cost), 0) AS labour_sum "
            "FROM claim_items GROUP BY material ORDER BY parts_sum DESC"
        ).fetchall()
        city_rows = conn.execute(
            "SELECT loss_city AS city, COUNT(*) AS cnt, "
            "SUM(CASE WHEN status = 'settled' THEN 1 ELSE 0 END) AS settled_cnt, "
            "COALESCE(SUM(estimate_amount), 0) AS estimate_sum "
            "FROM claims GROUP BY loss_city ORDER BY cnt DESC LIMIT 6"
        ).fetchall()

    by_status = [
        {
            "status": r["status"],
            "count": int(r["cnt"]),
            "estimate_sum": int(r["estimate_sum"]),
            "payable_sum": int(r["payable_sum"]),
        }
        for r in status_rows
    ]
    status_map = {item["status"]: item for item in by_status}
    settled = status_map.get("settled", {"count": 0, "estimate_sum": 0, "payable_sum": 0})
    referred = status_map.get("referred", {"count": 0, "estimate_sum": 0, "payable_sum": 0})
    rejected = status_map.get("rejected", {"count": 0, "estimate_sum": 0, "payable_sum": 0})
    approved = status_map.get("approved", {"count": 0, "estimate_sum": 0, "payable_sum": 0})
    in_progress_count = sum(
        status_map.get(s, {}).get("count", 0)
        for s in ("intimated", "surveyed", "assessed")
    )
    in_progress_estimate = sum(
        status_map.get(s, {}).get("estimate_sum", 0)
        for s in ("intimated", "surveyed", "assessed")
    )
    settled_saved = max(0, settled["estimate_sum"] - settled["payable_sum"])
    settled_saved_pct = (
        round((settled_saved / settled["estimate_sum"]) * 100, 1)
        if settled["estimate_sum"]
        else 0.0
    )

    griev_map = {r["status"]: int(r["cnt"]) for r in griev_rows}
    by_material = [
        {
            "material": r["material"],
            "count": int(r["cnt"]),
            "parts_sum": int(r["parts_sum"]),
            "labour_sum": int(r["labour_sum"]),
        }
        for r in mat_rows
    ]
    uploads_count, conversations_count = _safe_state_counts()

    return {
        "source": source,
        "active_retrieval_mode": get_active_mode(),
        "rag_configured": bool(config.RAG_URL),
        "portfolio": {
            "policies_count": int(pol["cnt"]),
            "total_premium": int(pol["premium_sum"]),
            "avg_idv": round(float(pol["avg_idv"])),
            "garages_count": int(gar["cnt"]),
            "avg_garage_rating": round(float(gar["avg_rating"]), 2),
        },
        "claims": {
            "total": sum(item["count"] for item in by_status),
            "by_status": by_status,
            "by_mode": [
                {"mode": r["mode"], "count": int(r["cnt"])} for r in mode_rows
            ],
            "settled_count": settled["count"],
            "settled_estimate_sum": settled["estimate_sum"],
            "settled_paid_sum": settled["payable_sum"],
            "loss_containment_saved": settled_saved,
            "loss_containment_pct": settled_saved_pct,
            "approved_payable_sum": approved["payable_sum"],
            "in_progress_count": in_progress_count,
            "in_progress_estimate_sum": in_progress_estimate,
            "rejected_count": rejected["count"],
            "rejected_avoided_sum": rejected["estimate_sum"],
            "referred_count": referred["count"],
            "referred_estimate_sum": referred["estimate_sum"],
            "referred_sample": [dict(r) for r in referred_rows],
            "fraud_count": int(fraud_row["cnt"]),
            "fraud_estimate_sum": int(fraud_row["estimate_sum"]),
        },
        "grievances": {
            "total": sum(griev_map.values()),
            "open_count": griev_map.get("open", 0),
            "resolved_count": griev_map.get("resolved", 0),
        },
        "payments": {
            "count": int(pay_row["cnt"]),
            "total_paid": int(pay_row["total_paid"]),
        },
        "items_breakdown": {
            "total_items": sum(m["count"] for m in by_material),
            "parts_cost_sum": sum(m["parts_sum"] for m in by_material),
            "labour_cost_sum": sum(m["labour_sum"] for m in by_material),
            "by_material": by_material,
        },
        "top_cities": [
            {
                "city": r["city"],
                "count": int(r["cnt"]),
                "settled_count": int(r["settled_cnt"]),
                "estimate_sum": int(r["estimate_sum"]),
            }
            for r in city_rows
        ],
        "infrastructure": {
            "database": source,
            "storage": "gcs" if blob_store.is_online() else "local volume",
            "corpus": corpus.stats(),
            "uploads_count": uploads_count,
            "conversations_count": conversations_count,
        },
        "architectures": ARCHITECTURE_CATALOG,
    }
