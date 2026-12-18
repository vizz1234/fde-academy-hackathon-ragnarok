"""Head-to-Head Architectural Comparison Benchmark:
Architecture A (`hybrid_graph`): Dense ONNX + Atomic BM25 + RRF + Local ONNX Cross-Encoder + Legal-Git Graph
Architecture B (`vectorless`): Tool-Descriptor Catalog + Jev-style Choice Router + Pydantic Line-Span & Substring Verifier

Evaluates both architectures across the official RAGnarök 53-question suite (`scenarios/`) AND
our 16-question custom out-of-distribution & guardrail suite (`eval/`).
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import app as svc  # noqa: E402
import score as scorer  # noqa: E402


def run_mode(mode: str, q_path: str, k_path: str) -> dict:
    questions = [json.loads(ln) for ln in open(q_path, encoding="utf-8") if ln.strip()]
    keys = [json.loads(ln) for ln in open(k_path, encoding="utf-8") if ln.strip()]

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
        print(f"  [{mode:12}] {idx:02d}/{len(questions)} {q['id']:4} ({ms:4d}ms) -> val={resp.get('value')!r} | refused={resp.get('refused')}", flush=True)

    summary, rows = scorer.score(keys, answers)
    failed = [f"{r['id']} ({r['reason']})" for r in rows if not r["handled"]]
    return {
        "mode": mode,
        "summary": summary,
        "median_ms": int(statistics.median(latencies)) if latencies else 0,
        "failed": failed,
        "answers": answers,
    }


def main() -> None:
    print("=== VERIFYING DYNAMIC SYSTEM DATE & LLM+PYDANTIC WRITTEN AUTHORISATION ===")
    print("Health check:", svc.health())
    brain, _, _ = svc.STATE.ensure_loaded()
    auth_meta = {k: {kk: vv for kk, vv in v.items() if kk != "text"} for k, v in brain.data_room.written_authorisations.items()}
    print("LLM+Pydantic Extracted Written Authorisations:", json.dumps(auth_meta, indent=2))

    results = {}
    for suite_name, qp, kp in [
        ("OFFICIAL_53", os.path.join(ROOT, "scenarios", "questions.jsonl"), os.path.join(ROOT, "scenarios", "key.jsonl")),
        ("CUSTOM_16", os.path.join(ROOT, "eval", "questions.jsonl"), os.path.join(ROOT, "eval", "key.jsonl")),
    ]:
        print(f"\n==================== SUITE: {suite_name} ====================")
        results[suite_name] = {}
        for mode in ("hybrid_graph", "vectorless"):
            res = run_mode(mode, qp, kp)
            results[suite_name][mode] = res
            s = res["summary"]
            print(
                f"\n>>> [{suite_name} | {mode}] SCORE: {s['points']}/{s['points_checked']} pts "
                f"({s['scenarios_handled']}/{s['scenarios_checked']} scenarios) | median={res['median_ms']}ms | fails={res['failed']}\n",
                flush=True,
            )


if __name__ == "__main__":
    main()
