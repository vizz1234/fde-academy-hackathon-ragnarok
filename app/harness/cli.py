"""Outer-Loop Workbench CLI (`python -m harness.cli` or `python app/harness/cli.py`).

Examples:
  python app/harness/cli.py status
  python app/harness/cli.py eval --suite smoke_fast --mode hybrid_graph
  python app/harness/cli.py traces --limit 10
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from harness import evals, feedback_loop, memory, observability  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="LaneSure Outer-Loop Workbench Harness CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show observability SLAs, 3-tier memory status, and active harness version")

    p_eval = sub.add_parser("eval", help="Run an outer-loop evaluation suite with root-cause attribution")
    p_eval.add_argument("--suite", default="smoke_fast", choices=["smoke_fast", "custom_16", "official_53", "feedback_regression"])
    p_eval.add_argument("--mode", default=os.getenv("RETRIEVAL_MODE", "hybrid_graph"), choices=["hybrid_graph", "vectorless_ml", "vectorless_llm"])

    p_tr = sub.add_parser("traces", help="List recent OTel-schema inner-loop execution traces")
    p_tr.add_argument("--limit", type=int, default=10)
    p_tr.add_argument("--flagged", action="store_true")

    args = parser.parse_args()
    if args.cmd == "status":
        out = {
            "observability": observability.get_observability_summary(),
            "memory": memory.inspect_memory_snapshot(limit=10),
            "open_feedback": len([f for f in feedback_loop.list_feedback(limit=50) if f["status"] == "open"]),
        }
        print(json.dumps(out, indent=2))
    elif args.cmd == "eval":
        res = evals.run_eval_suite(suite_name=args.suite, retrieval_mode=args.mode, persist=True)
        print(json.dumps(res, indent=2))
    elif args.cmd == "traces":
        trs = observability.list_traces(limit=args.limit, only_flagged=args.flagged)
        print(json.dumps(trs, indent=2))


if __name__ == "__main__":
    main()
