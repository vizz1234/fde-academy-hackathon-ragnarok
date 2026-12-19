"""FastAPI Router for the 4-Pillar Outer-Loop Workbench Harness (`app/backend/workbench_api.py`).

Endpoints:
  - `POST /api/feedback`                     — Any role (`customer`, `claims_executive`, `claims_manager`) can submit 👍/👎 feedback.
  - `GET  /api/workbench/overview`           — Manager-only unified snapshot across all 4 pillars (Observability, Memory, Evals, Feedback).
  - `GET  /api/workbench/traces`             — Manager-only live multi-span trace list (`?only_flagged=true`).
  - `POST /api/workbench/evals/run`          — Manager-only trigger for `smoke_fast`, `custom_16`, `official_53`, or `feedback_regression`.
  - `POST /api/workbench/feedback/{id}/promote` — Manager-only closed-loop patch compilation -> Eval Gate -> `v1 -> v2` promotion.
  - `POST /api/workbench/versions/rollback`  — Manager-only 1-click rollback to any previous harness version.
"""
from __future__ import annotations

import re
import sys
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from starlette.concurrency import run_in_threadpool

from . import dashboard
from .config import APP_DIR
from .schemas import (
    EvalSuiteRequest,
    FeedbackSubmission,
    PromoteFeedbackRequest,
    RollbackVersionRequest,
)

app_dir_str = str(APP_DIR)
if app_dir_str not in sys.path:
    sys.path.insert(0, app_dir_str)

from harness import evals as h_evals  # noqa: E402
from harness import feedback_loop as h_fb  # noqa: E402
from harness import memory as h_mem  # noqa: E402
from harness import observability as h_obs  # noqa: E402

router = APIRouter()


def _caller_identity(x_user_id: str = Header(default="CU-11738")) -> str:
    if not re.fullmatch(r"(CU|ST)-[0-9]{3,10}", x_user_id):
        raise HTTPException(400, "Select a valid demo identity.")
    return x_user_id


def _caller_role(owner: str, requested_role: str | None) -> str:
    if owner.startswith("CU-"):
        return "customer"
    if owner == "ST-031" or requested_role == "claims_manager":
        return "claims_manager"
    return "claims_executive"


def _require_manager(owner: str, x_user_role: str | None) -> None:
    try:
        dashboard.require_manager(owner, x_user_role)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


@router.post("/api/feedback")
async def post_feedback(
    body: FeedbackSubmission,
    owner: Annotated[str, Depends(_caller_identity)],
    x_user_role: str | None = Header(default=None),
):
    role = _caller_role(owner, x_user_role)
    return await run_in_threadpool(
        h_fb.submit_feedback,
        owner,
        role,
        body.rating,
        body.question,
        body.trace_id,
        body.failure_tag,
        body.original_value,
        body.expected_value,
        body.expected_source,
        body.manager_note,
    )


@router.get("/api/workbench/overview")
async def get_workbench_overview(
    owner: Annotated[str, Depends(_caller_identity)],
    x_user_role: str | None = Header(default=None),
):
    _require_manager(owner, x_user_role)

    def _gather() -> dict:
        return {
            "active_retrieval_mode": dashboard.get_active_mode(),
            "observability": h_obs.get_observability_summary(),
            "traces": h_obs.list_traces(limit=30),
            "memory": h_mem.inspect_memory_snapshot(limit=20),
            "eval_runs": h_evals.list_eval_runs(limit=15),
            "feedback": h_fb.list_feedback(limit=30),
        }

    return await run_in_threadpool(_gather)


@router.get("/api/workbench/traces")
async def get_workbench_traces(
    owner: Annotated[str, Depends(_caller_identity)],
    only_flagged: bool = False,
    limit: int = 40,
    x_user_role: str | None = Header(default=None),
):
    _require_manager(owner, x_user_role)
    return await run_in_threadpool(h_obs.list_traces, min(max(1, limit), 100), only_flagged)


@router.post("/api/workbench/evals/run")
async def post_run_eval_suite(
    body: EvalSuiteRequest,
    owner: Annotated[str, Depends(_caller_identity)],
    x_user_role: str | None = Header(default=None),
):
    _require_manager(owner, x_user_role)
    return await run_in_threadpool(
        h_evals.run_eval_suite,
        body.suite_name,
        body.retrieval_mode,
        True,
    )


@router.post("/api/workbench/feedback/{feedback_id}/promote")
async def post_promote_feedback(
    feedback_id: str,
    body: PromoteFeedbackRequest,
    owner: Annotated[str, Depends(_caller_identity)],
    x_user_role: str | None = Header(default=None),
):
    _require_manager(owner, x_user_role)
    try:
        return await run_in_threadpool(
            h_fb.validate_and_promote_feedback,
            feedback_id,
            owner,
            "claims_manager",
            body.trigger_override,
            body.hint_override,
            body.retrieval_mode,
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/api/workbench/versions/rollback")
async def post_rollback_version(
    body: RollbackVersionRequest,
    owner: Annotated[str, Depends(_caller_identity)],
    x_user_role: str | None = Header(default=None),
):
    _require_manager(owner, x_user_role)
    try:
        return await run_in_threadpool(
            h_fb.rollback_harness_version,
            body.target_version,
            owner,
            "claims_manager",
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
