import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Cpu,
  Lock,
  RefreshCw,
  ShieldAlert,
  Sliders,
  TrendingDown,
  Wallet,
} from "lucide-react";
import { api } from "../api";
import { ArchitectureFlowchart } from "../components/ArchitectureFlowchart";
import type { DashboardSummary, Identity, RetrievalMode } from "../types";

const CORPUS_SCALE_OPTIONS = ["100", "500", "2000", "10000"] as const;

function formatINR(amount: number): string {
  const abs = Math.abs(amount);
  if (abs >= 10_000_000) return `₹${(amount / 10_000_000).toFixed(2)} Cr`;
  if (abs >= 100_000) return `₹${(amount / 100_000).toFixed(2)} L`;
  return `₹${amount.toLocaleString("en-IN")}`;
}

function formatMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

export function Dashboard({ user }: { user: Identity }) {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [savingMode, setSavingMode] = useState(false);
  const [error, setError] = useState("");
  const [monthlyQueries, setMonthlyQueries] = useState(25000);
  const [corpusScale, setCorpusScale] =
    useState<(typeof CORPUS_SCALE_OPTIONS)[number]>("100");
  const [inspectedMode, setInspectedMode] =
    useState<RetrievalMode>("hybrid_graph");
  const workbenchUrl = import.meta.env.DEV ? "/workbench.html" : "/workbench";

  const headers = { "X-User-ID": user.id, "X-User-Role": user.role };
  const isManager = user.role === "claims_manager";

  async function load() {
    if (!isManager) {
      setData(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await api<DashboardSummary>("/api/dashboard", { headers });
      setData(res);
      setInspectedMode(res.active_retrieval_mode);
    } catch (e) {
      setError((e as Error).message);
      setData(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [user.id, user.role]);

  async function switchMode(mode: RetrievalMode) {
    if (!data || savingMode || data.active_retrieval_mode === mode) return;
    setSavingMode(true);
    setError("");
    try {
      const res = await api<{ mode: RetrievalMode }>("/api/dashboard/mode", {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
      });
      setData((prev) =>
        prev ? { ...prev, active_retrieval_mode: res.mode } : prev,
      );
      setInspectedMode(res.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingMode(false);
    }
  }

  if (!isManager) {
    return (
      <div className="dashboard-page">
        <div className="page-top">
          <div>
            <h1>Manager dashboard</h1>
            <p>Portfolio economics, SIU fraud risk, and RAG model controls.</p>
          </div>
        </div>
        <div className="empty">
          <Lock size={34} />
          <h3>Claims Manager access required</h3>
          <p>
            This dashboard exposes SIU fraud exposure, reserve economics, and
            model switching. Switch the demo identity to{" "}
            <strong>Claims manager · ST-031</strong> to inspect it.
          </p>
        </div>
      </div>
    );
  }

  const maxStatusCount = Math.max(
    1,
    ...(data?.claims.by_status.map((s) => s.count) ?? [1]),
  );
  const scaleNum = Number(corpusScale);
  const recommendedArch = scaleNum <= 250 ? "vectorless_ml" : "hybrid_graph";
  const recommendationReason =
    scaleNum <= 100
      ? "0 vector-DB upkeep + L0001..LNNNN line proof in <1s (1 LLM call)."
      : scaleNum <= 500
        ? "Crossover zone: O(N) ML climbs to 4.1s on CPU; hybrid_graph stays flat at 243 ms."
        : scaleNum <= 2000
          ? "O(N) wall hits vectorless (17.8s / 90k tok); hybrid_graph stays flat at 257 ms."
          : "Enterprise scale: hybrid_graph stays 290 ms (337x faster than O(N) scan).";

  return (
    <div className="dashboard-page">
      <div className="page-top">
        <div>
          <h1>Manager dashboard</h1>
          <p>
            Live portfolio economics across{" "}
            {data ? data.claims.total.toLocaleString() : "—"} claims and{" "}
            {data ? data.portfolio.policies_count.toLocaleString() : "—"}{" "}
            policies, plus 3-architecture RAG cost & scaling controls.
          </p>
        </div>
        <div className="data-head-actions">
          {data && (
            <span
              className={`db-status ${data.source === "neon" ? "live" : "fallback"}`}
              aria-live="polite"
            >
              <i
                className={`led-dot ${data.source === "neon" ? "live" : "offline"}`}
                aria-hidden="true"
              />
              {data.source === "neon"
                ? "Live · Neon DB"
                : "Fallback · Local SQLite"}
            </span>
          )}
            <button
            className="secondary"
            disabled={loading}
            onClick={() => void load()}
          >
            <RefreshCw size={16} />
            <span>Refresh</span>
          </button>
          <a className="fb-submit" href={workbenchUrl} style={{ textDecoration: "none" }}>
            <Sliders size={15} />
            <span>Traces & Harness Workbench</span>
            <ArrowUpRight size={14} />
          </a>
        </div>
      </div>

      {error && (
        <div className="notice error" role="alert">
          {error}
          <button onClick={() => setError("")}>Dismiss</button>
        </div>
      )}

      {loading ? (
        <div className="empty">
          <span className="spinner" /> Loading portfolio and model economics…
        </div>
      ) : data ? (
        <>
          <section className="kpi-grid" aria-label="Portfolio economics">
            <article className="kpi-card">
              <div className="kpi-head">
                <span>Portfolio premium</span>
                <Wallet size={17} />
              </div>
              <strong>{formatINR(data.portfolio.total_premium)}</strong>
              <small>
                {data.portfolio.policies_count.toLocaleString()} policies · Avg
                IDV {formatINR(data.portfolio.avg_idv)}
              </small>
            </article>

            <article className="kpi-card">
              <div className="kpi-head">
                <span>Settled loss containment</span>
                <TrendingDown size={17} />
              </div>
              <strong>{formatINR(data.claims.loss_containment_saved)}</strong>
              <small>
                {data.claims.loss_containment_pct}% saved vs{" "}
                {formatINR(data.claims.settled_estimate_sum)} estimated (
                {data.claims.settled_count} settled)
              </small>
            </article>

            <article className="kpi-card">
              <div className="kpi-head">
                <span>Manager review queue</span>
                <AlertTriangle size={17} />
              </div>
              <strong>{data.claims.referred_count} claims</strong>
              <small>
                {formatINR(data.claims.referred_estimate_sum)} referred ·{" "}
                {data.claims.in_progress_count} in-progress (
                {formatINR(data.claims.in_progress_estimate_sum)})
              </small>
            </article>

            <article className="kpi-card alert">
              <div className="kpi-head">
                <span>SIU fraud & grievances</span>
                <ShieldAlert size={17} />
              </div>
              <strong>{data.claims.fraud_count} flagged</strong>
              <small>
                {formatINR(data.claims.fraud_estimate_sum)} SIU exposure ·{" "}
                {data.grievances.open_count} open / {data.grievances.total}{" "}
                grievances
              </small>
            </article>
          </section>

          <section className="dash-section">
            <div className="dash-section-head">
              <div>
                <h2>RAG architecture & economics switcher</h2>
                <p>
                  Compare the 1 Vector + Legal-Git architecture and 2 Vectorless
                  architectures before switching the active claims-desk model.
                </p>
              </div>
              <span className="badge ready">
                <Cpu size={13} /> Active: {data.active_retrieval_mode}
              </span>
            </div>

            <div className="arch-cards">
              {data.architectures.map((arch) => {
                const active = data.active_retrieval_mode === arch.id;
                return (
                  <button
                    key={arch.id}
                    type="button"
                    disabled={savingMode}
                    className={`arch-card ${active ? "active" : ""}`}
                    onMouseEnter={() => setInspectedMode(arch.id)}
                    onClick={() => void switchMode(arch.id)}
                  >
                    <div className="arch-card-top">
                      <strong>{arch.short_label}</strong>
                      <span className={active ? "badge ready" : "badge"}>
                        {active ? (
                          <>
                            <CheckCircle2 size={12} /> Active
                          </>
                        ) : (
                          "Switch"
                        )}
                      </span>
                    </div>
                    <div className="arch-metrics">
                      <div>
                        <small>Score</small>
                        <span>{arch.official_score}</span>
                      </div>
                      <div>
                        <small>LLM / query</small>
                        <span>{arch.llm_calls_per_query}</span>
                      </div>
                      <div>
                        <small>Scaling</small>
                        <span>{arch.scaling}</span>
                      </div>
                    </div>
                    <p className="arch-fit">{arch.best_for}</p>
                  </button>
                );
              })}
            </div>

            <ArchitectureFlowchart
              architectures={data.architectures}
              activeMode={data.active_retrieval_mode}
              inspectedMode={inspectedMode}
              onInspect={setInspectedMode}
              onActivate={(m) => void switchMode(m)}
              corpusScale={corpusScale}
              recommendedArch={recommendedArch}
              savingMode={savingMode}
            />

            <div className="simulator-box">
              <div className="sim-controls">
                <label>
                  <span>
                    Monthly queries:{" "}
                    <strong>{monthlyQueries.toLocaleString()}</strong>
                  </span>
                  <input
                    type="range"
                    min={1000}
                    max={100000}
                    step={1000}
                    value={monthlyQueries}
                    onChange={(e) => setMonthlyQueries(Number(e.target.value))}
                  />
                </label>

                <div className="sim-scale">
                  <span>Simulated corpus size (N docs)</span>
                  <div className="status-pills" role="group">
                    {CORPUS_SCALE_OPTIONS.map((opt) => (
                      <button
                        key={opt}
                        type="button"
                        className={corpusScale === opt ? "pill active" : "pill"}
                        onClick={() => setCorpusScale(opt)}
                      >
                        {Number(opt).toLocaleString()} docs
                      </button>
                    ))}
                  </div>
                </div>

                <div className="sim-recommendation">
                  <small>
                    Best fit @ N = {scaleNum.toLocaleString()}
                    {scaleNum === 100 ? " (LaneSure today)" : ""}
                  </small>
                  <strong>{recommendedArch}</strong>
                  <span>{recommendationReason}</span>
                  <small style={{ display: "block", marginTop: "3px", opacity: 0.85 }}>
                    Fast Gate handles ~12% ({Math.round(monthlyQueries * 0.12).toLocaleString()}/mo) in 0 LLM calls; ~88% ({Math.round(monthlyQueries * 0.88).toLocaleString()}/mo) run RAG.
                  </small>
                </div>
              </div>

              <div className="table-scroll">
                <table className="econ-table">
                  <thead>
                    <tr>
                      <th>Architecture</th>
                      <th>Stage-1 @ N={scaleNum.toLocaleString()}</th>
                      <th>Est. LLM calls / mo</th>
                      <th>Routing tokens / mo</th>
                      <th>Infra footprint</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.architectures.map((arch) => {
                      const llmEligible = Math.round(
                        monthlyQueries * (1 - arch.system1_zero_llm_pct / 100),
                      );
                      const monthlyCalls =
                        llmEligible * arch.llm_calls_per_query;
                      const routingTokens =
                        llmEligible *
                        (arch.routing_tokens_per_query[corpusScale] ?? 0);
                      const stage1Ms = arch.stage1_ms[corpusScale] ?? 0;
                      const isRec = arch.id === recommendedArch;
                      return (
                        <tr
                          key={arch.id}
                          className={
                            data.active_retrieval_mode === arch.id
                              ? "active-row"
                              : ""
                          }
                        >
                          <td>
                            <strong>{arch.id}</strong>
                            {isRec && (
                              <span className="badge ready">Recommended</span>
                            )}
                          </td>
                          <td>{formatMs(stage1Ms)}</td>
                          <td>{monthlyCalls.toLocaleString()}</td>
                          <td>
                            {routingTokens
                              ? `${(routingTokens / 1_000_000).toFixed(2)}M`
                              : "0 (local ONNX)"}
                          </td>
                          <td>{arch.ram_footprint}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          <div className="dash-grid-2">
            <section className="dash-card">
              <div className="dash-card-head">
                <div>
                  <h2>Claims pipeline by status</h2>
                  <p>
                    {data.claims.by_mode
                      .map((m) => `${m.mode}: ${m.count}`)
                      .join(" · ")}{" "}
                    · {data.claims.rejected_count} rejected (
                    {formatINR(data.claims.rejected_avoided_sum)} avoided)
                  </p>
                </div>
              </div>
              <div className="status-bars">
                {data.claims.by_status.map((row) => (
                  <div className="status-bar-row" key={row.status}>
                    <div className="status-bar-meta">
                      <strong>{row.status}</strong>
                      <span>
                        {row.count} ({formatINR(row.estimate_sum)})
                      </span>
                    </div>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{
                          width: `${Math.round((row.count / maxStatusCount) * 100)}%`,
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="dash-card">
              <div className="dash-card-head">
                <div>
                  <h2>Parts vs. labour cost drivers</h2>
                  <p>
                    {data.items_breakdown.total_items.toLocaleString()} claim
                    items · Parts{" "}
                    {formatINR(data.items_breakdown.parts_cost_sum)} · Labour{" "}
                    {formatINR(data.items_breakdown.labour_cost_sum)}
                  </p>
                </div>
              </div>
              <div className="table-scroll">
                <table className="compact-table">
                  <thead>
                    <tr>
                      <th>Material</th>
                      <th>Items</th>
                      <th>Parts</th>
                      <th>Labour</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items_breakdown.by_material.map((m) => (
                      <tr key={m.material}>
                        <td>
                          <strong>{m.material}</strong>
                        </td>
                        <td>{m.count.toLocaleString()}</td>
                        <td>{formatINR(m.parts_sum)}</td>
                        <td>{formatINR(m.labour_sum)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          <div className="dash-grid-2">
            <section className="dash-card">
              <div className="dash-card-head">
                <div>
                  <h2>Highest-value referred claims</h2>
                  <p>Top pending manager approvals sorted by estimate.</p>
                </div>
              </div>
              <div className="table-scroll">
                <table className="compact-table">
                  <thead>
                    <tr>
                      <th>Claim</th>
                      <th>City</th>
                      <th>Cause</th>
                      <th>Estimate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.claims.referred_sample.map((c) => (
                      <tr key={c.claim_no}>
                        <td>
                          <strong>{c.claim_no}</strong>
                        </td>
                        <td>{c.loss_city}</td>
                        <td>{c.cause}</td>
                        <td>{formatINR(c.estimate_amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="dash-card">
              <div className="dash-card-head">
                <div>
                  <h2>Top loss cities & network</h2>
                  <p>
                    {data.portfolio.garages_count} garages (avg rating{" "}
                    {data.portfolio.avg_garage_rating}) ·{" "}
                    {data.payments.count} payments totaling{" "}
                    {formatINR(data.payments.total_paid)}
                  </p>
                </div>
              </div>
              <div className="table-scroll">
                <table className="compact-table">
                  <thead>
                    <tr>
                      <th>City</th>
                      <th>Claims</th>
                      <th>Settled</th>
                      <th>Estimate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.top_cities.map((c) => (
                      <tr key={c.city}>
                        <td>
                          <strong>{c.city}</strong>
                        </td>
                        <td>{c.count}</td>
                        <td>{c.settled_count}</td>
                        <td>{formatINR(c.estimate_sum)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          <section className="infra-strip" aria-label="Infrastructure status">
            <span>
              DB: <strong>{data.infrastructure.database}</strong>
            </span>
            <span>
              Blob storage: <strong>{data.infrastructure.storage}</strong>
            </span>
            <span>
              Corpus indexed:{" "}
              <strong>{data.infrastructure.corpus.ready} ready</strong> (
              {data.infrastructure.corpus.failed} failed)
            </span>
            <span>
              Workspace uploads:{" "}
              <strong>{data.infrastructure.uploads_count}</strong>
            </span>
            <span>
              Conversations:{" "}
              <strong>{data.infrastructure.conversations_count}</strong>
            </span>
          </section>
        </>
      ) : null}
    </div>
  );
}
