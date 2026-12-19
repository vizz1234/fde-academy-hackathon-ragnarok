import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Brain,
  CheckCircle2,
  FlaskConical,
  GitBranch,
  Lock,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import { api } from "../api";
import type {
  HarnessTrace,
  Identity,
  RetrievalMode,
  WorkbenchOverview,
} from "../types";

type TabId = "observability" | "memory" | "evals" | "feedback";

function fmtTime(ts: number): string {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleTimeString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function Workbench({ user }: { user: Identity }) {
  const [tab, setTab] = useState<TabId>("observability");
  const [data, setData] = useState<WorkbenchOverview | null>(null);
  const [selectedTrace, setSelectedTrace] = useState<HarnessTrace | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState("");
  const [banner, setBanner] = useState("");
  const [error, setError] = useState("");

  // Eval runner controls
  const [suiteName, setSuiteName] = useState<
    "smoke_fast" | "custom_16" | "official_53" | "feedback_regression"
  >("smoke_fast");
  const [evalMode, setEvalMode] = useState<RetrievalMode>("hybrid_graph");

  // Manual feedback / quick simulation controls in Workbench
  const [simQuestion, setSimQuestion] = useState("");
  const [simTag, setSimTag] = useState("missing_synonym");
  const [simExpectedVal, setSimExpectedVal] = useState("");
  const [simExpectedSrc, setSimExpectedSrc] = useState("");
  const [simNote, setSimNote] = useState("");

  const isManager = user.role === "claims_manager";
  const headers = { "X-User-ID": user.id, "X-User-Role": user.role };

  async function load() {
    if (!isManager) {
      setData(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await api<WorkbenchOverview>("/api/workbench/overview", {
        headers,
      });
      setData(res);
      setEvalMode(res.active_retrieval_mode);
      if (res.traces.length && !selectedTrace) {
        setSelectedTrace(res.traces[0]);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [user.id, user.role]);

  async function runSuite() {
    if (busyAction) return;
    setBusyAction("eval");
    setError("");
    setBanner("");
    try {
      const run = await api<{
        points_earned: number;
        points_total: number;
        scenarios_passed: number;
        scenarios_total: number;
        median_ms: number;
      }>("/api/workbench/evals/run", {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({
          suite_name: suiteName,
          retrieval_mode: evalMode,
        }),
      });
      setBanner(
        `Suite '${suiteName}' (${evalMode}) scored ${run.points_earned}/${run.points_total} pts (${run.scenarios_passed}/${run.scenarios_total} scenarios, median ${run.median_ms} ms).`,
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  async function promoteFeedback(feedbackId: string) {
    if (busyAction) return;
    setBusyAction(feedbackId);
    setError("");
    setBanner("");
    try {
      const res = await api<{
        promoted: boolean;
        new_version: number;
        gate_run: { points_earned: number; points_total: number };
      }>(`/api/workbench/feedback/${feedbackId}/promote`, {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({
          retrieval_mode: data?.active_retrieval_mode || "hybrid_graph",
        }),
      });
      if (res.promoted) {
        setBanner(
          `Eval Gate PASSED (${res.gate_run.points_earned}/${res.gate_run.points_total} pts)! Promoted Procedural Memory & Regression Test to Harness v${res.new_version}.`,
        );
      } else {
        setError(
          `Eval Gate blocked promotion (${res.gate_run.points_earned}/${res.gate_run.points_total} pts) — staged rule rolled back automatically.`,
        );
      }
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  async function rollbackTo(ver: number) {
    if (busyAction) return;
    setBusyAction(`rb-${ver}`);
    setError("");
    setBanner("");
    try {
      await api("/api/workbench/versions/rollback", {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ target_version: ver }),
      });
      setBanner(`Rolled active Outer-Loop Harness back to v${ver}.`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  async function createDirectFeedback() {
    if (!simQuestion.trim() || busyAction) return;
    setBusyAction("new-fb");
    setError("");
    try {
      await api("/api/feedback", {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({
          rating: "down",
          question: simQuestion.trim(),
          failure_tag: simTag,
          expected_value: simExpectedVal.trim() || null,
          expected_source: simExpectedSrc.trim() || null,
          manager_note: simNote.trim(),
        }),
      });
      setSimQuestion("");
      setSimExpectedVal("");
      setSimExpectedSrc("");
      setSimNote("");
      setBanner(
        "Queued correction in Feedback Loop — click 'Run Eval Gate & Promote' below to validate and ship it!",
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  if (!isManager) {
    return (
      <div className="dashboard-page">
        <div className="page-top">
          <div>
            <h1>Outer-loop workbench</h1>
            <p>
              Observability waterfall, 3-tier memory, automated evals, and
              eval-gated feedback improvement loop.
            </p>
          </div>
        </div>
        <div className="empty">
          <Lock size={34} />
          <h3>Claims Manager access required</h3>
          <p>
            Promoting Procedural Memory rules, inspecting multi-role OTel
            traces, and gating harness releases require{" "}
            <strong>Claims manager · ST-031</strong>.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="dashboard-page workbench-page">
      <div className="page-top">
        <div>
          <h1>Outer-loop harness workbench</h1>
          <p>
            Harness <strong>v{data?.memory.current_harness_version ?? 1}</strong>{" "}
            · Mode <code>{data?.active_retrieval_mode ?? "hybrid_graph"}</code>{" "}
            · Corpus hash{" "}
            <code>{data?.memory.current_corpus_fingerprint ?? "—"}</code>
          </p>
        </div>
        <button
          type="button"
          className="ghost-btn"
          onClick={() => void load()}
          disabled={loading}
        >
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>

      {banner && (
        <div className="notice" role="status">
          <CheckCircle2 size={16} /> {banner}
        </div>
      )}
      {error && (
        <div className="notice error" role="alert">
          <AlertTriangle size={16} /> {error}
        </div>
      )}

      <div className="wb-tabs" role="tablist">
        <button
          type="button"
          className={tab === "observability" ? "active" : ""}
          onClick={() => setTab("observability")}
        >
          <Activity size={16} />
          1. Observability & Traces
        </button>
        <button
          type="button"
          className={tab === "memory" ? "active" : ""}
          onClick={() => setTab("memory")}
        >
          <Brain size={16} />
          2. 3-Tier Memory
        </button>
        <button
          type="button"
          className={tab === "evals" ? "active" : ""}
          onClick={() => setTab("evals")}
        >
          <FlaskConical size={16} />
          3. Evals & Root-Cause
        </button>
        <button
          type="button"
          className={tab === "feedback" ? "active" : ""}
          onClick={() => setTab("feedback")}
        >
          <Sparkles size={16} />
          4. Feedback → Improvement Loop
        </button>
      </div>

      {loading || !data ? (
        <div className="thinking">
          <span className="spinner" /> Loading outer-loop harness state…
        </div>
      ) : tab === "observability" ? (
        <div className="wb-section">
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Live Traces Recorded</span>
              <strong className="kpi-value">
                {data.observability.total_traces}
              </strong>
              <small>
                p50 {data.observability.p50_ms} ms · p95{" "}
                {data.observability.p95_ms} ms
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Online Invariant Pass Rate</span>
              <strong className="kpi-value">
                {data.observability.invariant_pass_pct}%
              </strong>
              <small>
                PII hygiene · citation grounding · actuarial alignment
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">System-1 Zero-LLM & Cache</span>
              <strong className="kpi-value">
                {data.observability.zero_llm_pct}% 0-LLM
              </strong>
              <small>
                Cache hit {data.observability.cache_hit_pct}% · ~
                {data.observability.total_est_tokens.toLocaleString()} tok
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Guardrail & Drift Signals</span>
              <strong className="kpi-value">
                {data.observability.refusal_count} blocks
              </strong>
              <small>
                {data.observability.not_found_count} not_found ·{" "}
                {data.observability.needs_review_count} queued for review
              </small>
            </div>
          </div>

          {data.observability.drift_alerts.length > 0 && (
            <div className="wb-alerts">
              {data.observability.drift_alerts.map((al, i) => (
                <div key={i} className="notice">
                  <strong>[{al.code}]</strong> {al.message}
                </div>
              ))}
            </div>
          )}

          <div className="wb-split">
            <div className="wb-panel">
              <h3>Recent Multi-Channel Execution Envelopes</h3>
              {!data.traces.length ? (
                <p className="muted">
                  Ask any question in Assistant or Voice to watch live OTel
                  spans stream in here.
                </p>
              ) : (
                <div className="wb-trace-list">
                  {data.traces.map((tr) => (
                    <button
                      type="button"
                      key={tr.trace_id}
                      className={
                        "wb-trace-row " +
                        (selectedTrace?.trace_id === tr.trace_id ? "active" : "")
                      }
                      onClick={() => setSelectedTrace(tr)}
                    >
                      <div className="wb-trace-top">
                        <code>{tr.trace_id}</code>
                        <span className="badge ready">{tr.channel}</span>
                        <span className="badge">{tr.retrieval_mode}</span>
                        <span>{Math.round(tr.total_ms)} ms</span>
                      </div>
                      <div className="wb-trace-q">{tr.question}</div>
                      <div className="wb-trace-meta">
                        <span>
                          {tr.user_role} ({tr.user_id})
                        </span>
                        <span>val: {String(tr.value ?? "null")}</span>
                        <span>
                          {tr.online_eval.all_passed
                            ? "✓ Invariants OK"
                            : "⚠ Flagged"}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="wb-panel">
              <h3>Span Waterfall & Online Reference-Free Graders</h3>
              {!selectedTrace ? (
                <p className="muted">Select a trace on the left to inspect.</p>
              ) : (
                <div className="wb-xray">
                  <p>
                    <strong>Question:</strong> {selectedTrace.question}
                  </p>
                  <p>
                    <strong>Model:</strong>{" "}
                    <code>{selectedTrace.llm_model}</code>{" "}
                    {selectedTrace.llm_cached ? "(SQLite cache hit)" : ""} ·{" "}
                    <strong>Harness v{selectedTrace.harness_version}</strong> ·{" "}
                    {fmtTime(selectedTrace.created_at)}
                  </p>
                  <div className="wb-checks">
                    {Object.entries(selectedTrace.online_eval.checks || {}).map(
                      ([k, ok]) => (
                        <span
                          key={k}
                          className={ok ? "badge ready" : "badge failed"}
                        >
                          {ok ? "✓" : "✗"} {k}
                        </span>
                      ),
                    )}
                  </div>
                  <h4>OTel Span Waterfall</h4>
                  <ul className="wb-spans">
                    {selectedTrace.spans.map((sp) => (
                      <li key={sp.span_id}>
                        <div className="wb-span-head">
                          <strong>{sp.name}</strong>
                          <span>
                            {sp.duration_ms} ms · <code>{sp.status}</code>
                          </span>
                        </div>
                        {Object.keys(sp.attributes || {}).length > 0 && (
                          <pre>{JSON.stringify(sp.attributes, null, 2)}</pre>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        </div>
      ) : tab === "memory" ? (
        <div className="wb-section">
          <div className="wb-split">
            <div className="wb-panel">
              <h3>
                Tier 3: Versioned Procedural Playbook Rules (0-LLM Hot Path)
              </h3>
              <p className="muted">
                Corpus fingerprint{" "}
                <code>{data.memory.current_corpus_fingerprint}</code> · Stale
                rules detected: <strong>{data.memory.stale_rules_detected}</strong>
              </p>
              {!data.memory.procedural_rules.length ? (
                <p className="muted">
                  No custom procedural rules promoted yet (running clean v1
                  baseline). Promote a feedback correction in Tab 4 to create
                  v2!
                </p>
              ) : (
                <ul className="wb-list">
                  {data.memory.procedural_rules.map((r) => (
                    <li key={r.rule_id}>
                      <div className="wb-span-head">
                        <strong>
                          {r.rule_id} ({r.rule_kind}) — v{r.version_added}
                        </strong>
                        <span
                          className={
                            r.status === "active"
                              ? "badge ready"
                              : "badge failed"
                          }
                        >
                          {r.status}
                        </span>
                      </div>
                      <div>
                        <small>Trigger:</small> <code>{r.trigger_pattern}</code>
                      </div>
                      <div>
                        <small>Injected expansion / hint:</small>{" "}
                        {r.expansion_or_hint}
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              <h4>Harness Version Ledger & 1-Click Rollback</h4>
              <ul className="wb-list">
                {data.memory.versions.map((v) => (
                  <li key={v.version}>
                    <div className="wb-span-head">
                      <strong>
                        Harness v{v.version} {v.is_current ? "(ACTIVE)" : ""}
                      </strong>
                      <span>{v.gate_score}</span>
                    </div>
                    <p>{v.summary}</p>
                    {!v.is_current && (
                      <button
                        type="button"
                        className="ghost-btn"
                        disabled={Boolean(busyAction)}
                        onClick={() => void rollbackTo(v.version)}
                      >
                        <RotateCcw size={14} /> Roll back to v{v.version}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>

            <div className="wb-panel">
              <h3>Tier 1 & 2: RBAC-Isolated Episodic & Case/Entity Memory</h3>
              <h4>Active Case / Claim Entity Ledger (PII-Scrubbed)</h4>
              {!data.memory.entity_memories.length ? (
                <p className="muted">
                  Entity memories populate automatically as claims are queried.
                </p>
              ) : (
                <ul className="wb-list">
                  {data.memory.entity_memories.map((em) => (
                    <li key={em.entity_type + em.entity_id}>
                      <div className="wb-span-head">
                        <strong>
                          {em.entity_type.toUpperCase()} · {em.entity_id}
                        </strong>
                        <span>
                          Owner: <code>{em.owner_user_id}</code> · min_role:{" "}
                          <code>{em.min_role}</code>
                        </span>
                      </div>
                      <pre>{JSON.stringify(em.facts, null, 2)}</pre>
                    </li>
                  ))}
                </ul>
              )}

              <h4>Episodic Multi-Turn Sessions</h4>
              {!data.memory.episodic_sessions.length ? (
                <p className="muted">No multi-turn sessions recorded yet.</p>
              ) : (
                <ul className="wb-list">
                  {data.memory.episodic_sessions.map((ep) => (
                    <li key={ep.user_id + ep.conversation_id}>
                      <strong>
                        {ep.user_id} ({ep.user_role})
                      </strong>{" "}
                      · {ep.turn_count} turn(s) · claims:{" "}
                      <code>{ep.claim_ids.join(", ") || "none"}</code>
                      <div className="muted">{ep.last_question}</div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      ) : tab === "evals" ? (
        <div className="wb-section">
          <div className="wb-panel">
            <h3>Run Outer-Loop Evaluation Suite</h3>
            <div className="wb-controls">
              <select
                value={suiteName}
                onChange={(e) =>
                  setSuiteName(e.target.value as typeof suiteName)
                }
              >
                <option value="smoke_fast">
                  Fast Affected-Slice & Feedback Gate (10+ Qs, ~2s)
                </option>
                <option value="custom_16">
                  Custom OOD, Adversarial & Guardrail Suite (16 Qs / 38 pts)
                </option>
                <option value="official_53">
                  Official RAGnarök Full Suite (53 Qs / 110 pts)
                </option>
                <option value="feedback_regression">
                  Manager Feedback Regression Suite Only
                </option>
              </select>
              <select
                value={evalMode}
                onChange={(e) => setEvalMode(e.target.value as RetrievalMode)}
              >
                <option value="hybrid_graph">hybrid_graph (Vector + Legal-Git)</option>
                <option value="vectorless_ml">vectorless_ml (Local ONNX / Kev Router)</option>
                <option value="vectorless_llm">vectorless_llm (LLM Choice Router)</option>
              </select>
              <button
                type="button"
                className="fb-submit"
                disabled={busyAction === "eval"}
                onClick={() => void runSuite()}
              >
                <Play size={15} />
                {busyAction === "eval" ? "Running suite…" : "Run Eval Suite"}
              </button>
            </div>

            <table className="data-table">
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Suite</th>
                  <th>Architecture</th>
                  <th>Harness</th>
                  <th>Score</th>
                  <th>Scenarios</th>
                  <th>Median</th>
                  <th>Root-Cause Attribution</th>
                </tr>
              </thead>
              <tbody>
                {data.eval_runs.map((r) => (
                  <tr key={r.run_id}>
                    <td>
                      <code>{r.run_id}</code>
                    </td>
                    <td>{r.suite_name}</td>
                    <td>
                      <code>{r.retrieval_mode}</code>
                    </td>
                    <td>v{r.harness_version}</td>
                    <td>
                      <strong>
                        {r.points_earned} / {r.points_total}
                      </strong>
                    </td>
                    <td>
                      {r.scenarios_passed} / {r.scenarios_total}
                    </td>
                    <td>{Math.round(r.median_ms)} ms</td>
                    <td>
                      {Object.entries(r.root_causes).map(([k, v]) => (
                        <span
                          key={k}
                          className={
                            k === "PASS" ? "badge ready" : "badge failed"
                          }
                        >
                          {k}: {v}
                        </span>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="wb-section">
          <div className="wb-split">
            <div className="wb-panel">
              <h3>Queue New Desk Correction / Edge-Case Lesson</h3>
              <p className="muted">
                Corrections flagged via 👎 in Chat appear automatically on the
                right, or you can author a new desk correction directly here.
              </p>
              <div className="wb-form-stack">
                <input
                  type="text"
                  placeholder="Question (e.g. Gadi breakdown ho gayi Pune ke paas, flatbed karcha kitna milega?)"
                  value={simQuestion}
                  onChange={(e) => setSimQuestion(e.target.value)}
                />
                <select
                  value={simTag}
                  onChange={(e) => setSimTag(e.target.value)}
                >
                  <option value="missing_synonym">
                    Missing Hinglish / Domain Synonym → Query Expansion Rule
                  </option>
                  <option value="retrieval_miss">
                    Clause / Hierarchy Miss → Procedural Playbook Hint
                  </option>
                  <option value="value_drift">
                    Canonical Value Formatting → Procedural Playbook Hint
                  </option>
                  <option value="should_refuse">
                    Out-of-Scope / Compliance → Refusal Regression Test
                  </option>
                </select>
                <input
                  type="text"
                  placeholder="Expected canonical value (e.g. 2500)"
                  value={simExpectedVal}
                  onChange={(e) => setSimExpectedVal(e.target.value)}
                />
                <input
                  type="text"
                  placeholder="Expected governing citation (e.g. 16_Motor_Claims_Manual_2026.pdf, endorsement E-07)"
                  value={simExpectedSrc}
                  onChange={(e) => setSimExpectedSrc(e.target.value)}
                />
                <input
                  type="text"
                  placeholder="Procedural hint / synonym terms (e.g. towing flatbed section 7.3 endorsement E-07 non-metro)"
                  value={simNote}
                  onChange={(e) => setSimNote(e.target.value)}
                />
                <button
                  type="button"
                  className="fb-submit"
                  disabled={!simQuestion.trim() || busyAction === "new-fb"}
                  onClick={() => void createDirectFeedback()}
                >
                  Queue in Outer-Loop Feedback Inbox
                </button>
              </div>
            </div>

            <div className="wb-panel">
              <h3>Feedback Inbox → Eval Gate → Live Promotion</h3>
              {!data.feedback.length ? (
                <p className="muted">
                  No feedback items yet. Click 👎 on any Chat answer or queue a
                  lesson on the left.
                </p>
              ) : (
                <ul className="wb-list">
                  {data.feedback.map((fb) => (
                    <li key={fb.feedback_id}>
                      <div className="wb-span-head">
                        <strong>
                          {fb.rating === "up" ? "👍" : "👎"} {fb.feedback_id} ·{" "}
                          {fb.failure_tag}
                        </strong>
                        <span
                          className={
                            fb.status === "promoted" ||
                            fb.status === "acknowledged"
                              ? "badge ready"
                              : "badge failed"
                          }
                        >
                          {fb.status}
                        </span>
                      </div>
                      <p>
                        <strong>Q:</strong> {fb.question}
                      </p>
                      {(fb.expected_value !== null || fb.expected_source) && (
                        <p className="muted">
                          Expected: <code>{String(fb.expected_value ?? "—")}</code>{" "}
                          · Cite: <code>{fb.expected_source || "—"}</code>
                        </p>
                      )}
                      {fb.proposed_patch && (
                        <div className="wb-patch-preview">
                          <small>
                            <GitBranch size={13} /> Proposed{" "}
                            <code>{fb.proposed_patch.rule_kind}</code> (
                            {fb.proposed_patch.rule_id}):
                          </small>
                          <div>
                            Trigger: <code>{fb.proposed_patch.trigger_pattern}</code>
                          </div>
                          <div>{fb.proposed_patch.expansion_or_hint}</div>
                        </div>
                      )}
                      {fb.rating === "down" && fb.status !== "promoted" && (
                        <button
                          type="button"
                          className="fb-submit"
                          disabled={Boolean(busyAction)}
                          onClick={() => void promoteFeedback(fb.feedback_id)}
                        >
                          <Sparkles size={14} />
                          {busyAction === fb.feedback_id
                            ? "Running Eval Gate…"
                            : "Run Eval Gate & Promote to Live Harness"}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
