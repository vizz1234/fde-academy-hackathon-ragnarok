"""Outer-Loop Workbench-Driven AI Harness Package (`app/harness/`).

Implements the 4 Closed-Loop Production Pillars without adding latency or external SaaS lock-in to `POST /ask`:
  1. `memory.py`        — 3-Tier RBAC-Scoped & PII-Sanitized Memory (Episodic Session, Case/Entity, Versioned Procedural Playbook + Corpus-Hash Drift Invalidation).
  2. `observability.py` — OpenTelemetry-compatible multi-span waterfall traces, p50/p95 SLAs, knowledge-gap (`not_found`) & security monitors, optional OTLP webhook exporter.
  3. `evals.py`         — Online reference-free invariant graders on every live call + Offline suite runner (`official_53`, `custom_16`, `redteam`, `feedback_regression`) with Root-Cause Attribution.
  4. `feedback_loop.py` — Thumbs-down / Claims Manager correction intake -> Auto-Regression Test + Synonym/Procedural Patch -> Fast Affected-Slice Eval Gate -> Versioned Promotion (`v1 -> v2`) & 1-Click Rollback.
"""
from __future__ import annotations
