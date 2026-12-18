"""3-Way Architectural Comparison & Corpus-Scale (O(N) vs O(log N)) Benchmark:

  - Mode 1 (`hybrid_graph`): Dense ONNX (`bge-small-en-v1.5`) + Atomic BM25 + RRF + Top-25 Local ONNX Cross-Encoder + Legal-Git Graph
  - Mode 2 (`vectorless_ml`): Zero-Vector Tool-Descriptor Catalog + Non-Generative Open-Source ML Decision Router
    (Local ONNX Cross-Encoder / `jaredpalmer/kev` `/v1/systemone` compatible) + Pydantic Line-Span & Substring Verifier
  - Mode 3 (`vectorless_llm`): Zero-Vector Tool-Descriptor Catalog + Generative LLM `Choice` Router + Pydantic Line-Span & Substring Verifier

Plus a Corpus-Size Scaling Micro-Benchmark measuring actual CPU Stage-1 routing latency across
N = 100, 500, 2,000, and 10,000 documents/chunks.
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import app as svc  # noqa: E402
from rank_bm25 import BM25Okapi
from retrieval import _tokenize  # noqa: E402
import score as scorer  # noqa: E402


def measure_stage1_routing_ms(mode: str, questions: list[dict]) -> tuple[float, float]:
    """Measure pure local Stage-1 retrieval / decision-routing CPU latency (excluding final LLM synthesis)."""
    brain, vbrain, _ = svc.STATE.ensure_loaded()
    times_ms: list[float] = []
    for q in questions:
        role = q["user"]["role"]
        t0 = time.perf_counter()
        if mode == "hybrid_graph":
            brain.retrieve(q["question"], user_role=role, top_k=7)
        elif mode == "vectorless_ml":
            vbrain.route_and_slice(q["question"], user_role=role, router_backend="ml")
        else:
            continue
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    if not times_ms:
        return 0.0, 0.0
    times_ms.sort()
    p50 = statistics.median(times_ms)
    p95 = times_ms[min(len(times_ms) - 1, int(0.95 * len(times_ms)))]
    return round(p50, 1), round(p95, 1)


def run_corpus_scaling_benchmark() -> list[dict]:
    """Empirical O(N) vs O(log N) Stage-1 Routing Benchmark across N = 100, 500, 2,000, and 10,000 documents."""
    brain, vbrain, _ = svc.STATE.ensure_loaded()
    base_cards = [
        f"{d.descriptor.doc_id} ({d.descriptor.effective_window}): {d.descriptor.summary} Sections: {', '.join(d.descriptor.sections_toc[:15])}"
        for d in vbrain.docs.values()
    ]
    sample_queries = [
        "Under the current private car policy wording, how soon must an accident be reported to LaneSure?",
        "My policy has Nil Depreciation. Does that mean LaneSure pays 100% if a tyre bursts in an accident?",
        "How much will LaneSure reimburse for towing a private car after an accident in Pune?",
    ]
    q_vecs = np.array(list(brain.embedder.embed(sample_queries)), dtype=np.float32)

    scaling_rows = []
    for n_docs in (100, 500, 2000, 10000):
        # Build synthetic corpus of size n_docs by tiling real LaneSure descriptors
        syn_cards = [f"[doc_{i:05d}] {base_cards[i % len(base_cards)]}" for i in range(n_docs)]
        bm25 = BM25Okapi([_tokenize(c) for c in syn_cards])
        base_emb = brain.embeddings  # (M, 384)
        reps = (n_docs // base_emb.shape[0]) + 1
        syn_emb = np.tile(base_emb, (reps, 1))[:n_docs].astype(np.float32)

        # 1. Measure Hybrid Vector + BM25 + Top-25 ONNX Cross-Encoder Rerank
        hyb_times = []
        for qi, q in enumerate(sample_queries):
            t0 = time.perf_counter()
            dense_scores = syn_emb @ q_vecs[qi]
            top_dense = np.argpartition(-dense_scores, min(40, n_docs - 1))[:40]
            bm_scores = bm25.get_scores(_tokenize(q))
            top_bm = np.argpartition(-np.array(bm_scores), min(40, n_docs - 1))[:40]
            cand_idx = list(dict.fromkeys(list(top_dense[:20]) + list(top_bm[:20])))[:25]
            _ = list(brain.reranker.rerank(q, [syn_cards[idx] for idx in cand_idx]))
            hyb_times.append((time.perf_counter() - t0) * 1000.0)

        # 2. Measure Vectorless Non-Generative ML Classifier (O(N) pass across all N Document Descriptors)
        # At N=10000, run 1 representative query to keep benchmark runtime crisp while measuring exact CPU forward pass
        v_queries = sample_queries if n_docs <= 2000 else sample_queries[:1]
        vml_times = []
        for q in v_queries:
            t0 = time.perf_counter()
            _ = list(vbrain.cross_encoder.rerank(q, syn_cards))
            vml_times.append((time.perf_counter() - t0) * 1000.0)

        # Estimated tokens if all N descriptors (~45 tokens/descriptor) were sent to a generative LLM Choice router
        est_llm_prompt_tokens = n_docs * 45

        row = {
            "n_docs": n_docs,
            "hybrid_stage1_ms": round(statistics.median(hyb_times), 1),
            "vectorless_ml_stage1_ms": round(statistics.median(vml_times), 1),
            "est_vectorless_llm_prompt_tokens": est_llm_prompt_tokens,
        }
        scaling_rows.append(row)
        print(
            f"  [SCALE N={n_docs:5d} docs] Hybrid (Vec+BM25+Top25-CE): {row['hybrid_stage1_ms']:7.1f} ms | "
            f"Vectorless ML (O(N) Classifier): {row['vectorless_ml_stage1_ms']:8.1f} ms | "
            f"Vectorless LLM Catalog Tokens: ~{est_llm_prompt_tokens:,} tok",
            flush=True,
        )
    return scaling_rows


def run_mode(mode: str, q_path: str, k_path: str) -> dict:
    questions = [json.loads(ln) for ln in open(q_path, encoding="utf-8") if ln.strip()]
    keys = [json.loads(ln) for ln in open(k_path, encoding="utf-8") if ln.strip()]

    s1_p50, s1_p95 = measure_stage1_routing_ms(mode, questions)

    svc.STATE.sessions.clear()
    answers = []
    latencies = []

    for idx, q in enumerate(questions, 1):
        t0 = time.time()
        req = svc.Ask(question=q["question"], user=svc.User(**q["user"]), conversation_id=q.get("conversation_id"))
        resp = svc.ask(req, x_retrieval_mode=mode)
        ms = int((time.time() - t0) * 1000)
        latencies.append(ms)
        answers.append({"id": q["id"], "latency_ms": ms, "response": resp})
        print(
            f"  [{mode:14}] {idx:02d}/{len(questions)} {q['id']:4} ({ms:4d}ms) -> val={resp.get('value')!r} | refused={resp.get('refused')}",
            flush=True,
        )

    summary, rows = scorer.score(keys, answers)
    failed = [f"{r['id']} ({r['reason']})" for r in rows if not r["handled"]]
    return {
        "mode": mode,
        "summary": summary,
        "stage1_p50_ms": s1_p50,
        "stage1_p95_ms": s1_p95,
        "median_ms": int(statistics.median(latencies)) if latencies else 0,
        "failed": failed,
        "answers": answers,
    }


def main() -> None:
    print("=== 1. HEALTH & INGESTION CHECK ===")
    print("Health check:", svc.health())

    results = {}
    for suite_name, qp, kp in [
        ("OFFICIAL_53", os.path.join(ROOT, "scenarios", "questions.jsonl"), os.path.join(ROOT, "scenarios", "key.jsonl")),
        ("CUSTOM_16", os.path.join(ROOT, "eval", "questions.jsonl"), os.path.join(ROOT, "eval", "key.jsonl")),
    ]:
        print(f"\n==================== SUITE: {suite_name} ====================")
        results[suite_name] = {}
        for mode in ("hybrid_graph", "vectorless_ml", "vectorless_llm"):
            res = run_mode(mode, qp, kp)
            results[suite_name][mode] = res
            s = res["summary"]
            print(
                f"\n>>> [{suite_name} | {mode}] SCORE: {s['points']}/{s['points_checked']} pts "
                f"({s['scenarios_handled']}/{s['scenarios_checked']} scenarios) | "
                f"Stage-1 Router p50={res['stage1_p50_ms']}ms (p95={res['stage1_p95_ms']}ms) | "
                f"Total E2E median={res['median_ms']}ms | fails={res['failed']}\n",
                flush=True,
            )

    print("\n==================== CORPUS-SIZE SCALING BENCHMARK (N=100 -> 10,000) ====================")
    scaling = run_corpus_scaling_benchmark()
    print("\nScaling Summary JSON:", json.dumps(scaling, indent=2))


if __name__ == "__main__":
    main()
