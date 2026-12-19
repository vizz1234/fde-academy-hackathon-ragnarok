import {
  CheckCircle2,
  Cpu,
  Database,
  FileSearch,
  GitBranch,
  Layers,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import type { ArchitectureSpec, RetrievalMode } from "../types";

function fmtMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

type StageNode = {
  step: string;
  title: string;
  badge: string;
  badgeTone: "local" | "llm" | "verify";
  detail: string;
  icon: "gate" | "db" | "search" | "graph" | "llm" | "verify";
};

function getStagesForMode(
  mode: RetrievalMode,
  corpusScale: string,
  stage1Ms: number,
): StageNode[] {
  const sharedPrefix: StageNode[] = [
    {
      step: "1 · Fast Gate",
      title: "Guardrail & RBAC",
      badge: "0 LLM · <2 ms",
      badgeTone: "local",
      detail: "Blocks off-topic, competitor quotes & unauthorized claims (~12% exit here)",
      icon: "gate",
    },
    {
      step: "2 · Symbolic",
      title: "Actuarial & DB Engine",
      badge: "0 LLM · <5 ms",
      badgeTone: "local",
      detail: "Exact ₹ math (v3/v4/v5), Nil-Dep limit & garage timeline from SQLite/Neon",
      icon: "db",
    },
  ];

  if (mode === "hybrid_graph") {
    return [
      ...sharedPrefix,
      {
        step: "3 · Stage-1 Index",
        title: "Vector + Atomic BM25",
        badge: `O(log N) · ${fmtMs(stage1Ms)} @ N=${Number(corpusScale).toLocaleString()}`,
        badgeTone: "local",
        detail: "bge-small ONNX + BM25 narrows 10,000+ chunks -> Top-25 Cross-Encoder rerank",
        icon: "search",
      },
      {
        step: "4 · Graph Walk",
        title: "Legal-Git Hierarchy",
        badge: "0 LLM · <3 ms",
        badgeTone: "verify",
        detail: "Walks circular supersessions, † footnotes (E-07) & Contract > Manual rank",
        icon: "graph",
      },
      {
        step: "5 · System-2",
        title: "1x LLM + PII Masker",
        badge: "1 LLM call",
        badgeTone: "llm",
        detail: "Drafts clause-cited JSON + masks Aadhaar/phone/email + records OTel trace",
        icon: "llm",
      },
    ];
  }

  if (mode === "vectorless_ml") {
    return [
      ...sharedPrefix,
      {
        step: "3 · Stage-1 ML",
        title: "Local ONNX / Kev Router",
        badge: `O(N) · ${fmtMs(stage1Ms)} @ N=${Number(corpusScale).toLocaleString()}`,
        badgeTone: "local",
        detail: "0 vectors! Scores all N Tool-Descriptors locally (0 routing tokens)",
        icon: "search",
      },
      {
        step: "4 · Line Slicer",
        title: "L0001..LNNNN Ledger",
        badge: "0 chunking upkeep",
        badgeTone: "verify",
        detail: "Slices exact numbered lines & upgrades superseded circulars via Legal-Git",
        icon: "graph",
      },
      {
        step: "5 · System-2",
        title: "1x LLM + Substring Proof",
        badge: "1 LLM call",
        badgeTone: "llm",
        detail: "Verifies verbatim quote against line_no -> clause table + masks PII",
        icon: "llm",
      },
    ];
  }

  return [
    ...sharedPrefix,
    {
      step: "3 · Stage-1 LLM",
      title: "LLM Choice Router",
      badge: `LLM #1 · ~${((Number(corpusScale) * 45) / 1000).toFixed(1)}k tok`,
      badgeTone: "llm",
      detail: "Sends full Descriptor Catalog in prompt to pick docs & ToC sections",
      icon: "llm",
    },
    {
      step: "4 · Line Slicer",
      title: "L0001..LNNNN Ledger",
      badge: "0 local ML RAM",
      badgeTone: "verify",
      detail: "Extracts numbered line spans for chosen documents & sections",
      icon: "graph",
    },
    {
      step: "5 · System-2",
      title: "2nd LLM + Substring Proof",
      badge: "LLM #2 (2x quota)",
      badgeTone: "llm",
      detail: "Synthesizes answer + deterministically verifies verbatim quote & PII",
      icon: "llm",
    },
  ];
}

function NodeIcon({ kind }: { kind: StageNode["icon"] }) {
  if (kind === "gate") return <ShieldCheck size={16} />;
  if (kind === "db") return <Database size={16} />;
  if (kind === "search") return <FileSearch size={16} />;
  if (kind === "graph") return <GitBranch size={16} />;
  if (kind === "verify") return <Layers size={16} />;
  return <Sparkles size={16} />;
}

export function ArchitectureFlowchart({
  architectures,
  activeMode,
  inspectedMode,
  onInspect,
  onActivate,
  corpusScale,
  recommendedArch,
  savingMode,
}: {
  architectures: ArchitectureSpec[];
  activeMode: RetrievalMode;
  inspectedMode: RetrievalMode;
  onInspect: (m: RetrievalMode) => void;
  onActivate: (m: RetrievalMode) => void;
  corpusScale: string;
  recommendedArch: RetrievalMode;
  savingMode: boolean;
}) {
  const spec =
    architectures.find((a) => a.id === inspectedMode) || architectures[0];
  if (!spec) return null;

  const stage1Ms = spec.stage1_ms[corpusScale] ?? 290;
  const stages = getStagesForMode(inspectedMode, corpusScale, stage1Ms);
  const isLive = activeMode === inspectedMode;
  const isRec = recommendedArch === inspectedMode;

  const maxLogMs = Math.log10(100000); // 100s log scale so 290ms vs 97.7s is crystal clear visually

  return (
    <div className="flow-diagram-card" aria-label="Architecture execution flow">
      <div className="flow-header">
        <div className="flow-tabs" role="tablist" aria-label="Inspect pipeline diagram">
          {architectures.map((a) => {
            const selected = a.id === inspectedMode;
            const live = a.id === activeMode;
            return (
              <button
                key={a.id}
                type="button"
                role="tab"
                aria-selected={selected}
                className={`flow-tab ${selected ? "selected" : ""}`}
                onClick={() => onInspect(a.id)}
              >
                <span>{a.short_label}</span>
                {live && <i className="flow-live-dot" title="Active in production" />}
              </button>
            );
          })}
        </div>

        <div className="flow-header-actions">
          {isRec && (
            <span className="badge ready">
              Recommended @ N={Number(corpusScale).toLocaleString()}
            </span>
          )}
          {isLive ? (
            <span className="badge ready">
              <CheckCircle2 size={12} /> Live on /ask
            </span>
          ) : (
            <button
              type="button"
              className="fb-submit"
              disabled={savingMode}
              onClick={() => onActivate(inspectedMode)}
            >
              <Cpu size={14} /> Activate {spec.short_label}
            </button>
          )}
        </div>
      </div>

      {/* Horizontal 5-Stage Visual Pipeline Flowchart */}
      <div className="flow-rail">
        {stages.map((st, idx) => (
          <div className="flow-step-wrap" key={st.step}>
            <div className={`flow-node tone-${st.badgeTone}`}>
              <div className="flow-node-top">
                <span className="flow-step-num">{st.step}</span>
                <span className={`flow-chip chip-${st.badgeTone}`}>
                  {st.badge}
                </span>
              </div>
              <div className="flow-node-title">
                <NodeIcon kind={st.icon} />
                <strong>{st.title}</strong>
              </div>
              <p>{st.detail}</p>
            </div>
            {idx < stages.length - 1 && (
              <div className="flow-arrow" aria-hidden="true">
                <svg width="26" height="20" viewBox="0 0 26 20" fill="none">
                  <path
                    d="M2 10H22M22 10L16 4M22 10L16 16"
                    stroke="#6a8876"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Visual Stage-1 Latency Bar Comparison @ N */}
      <div className="flow-scale-strip">
        <div className="flow-scale-title">
          <Zap size={14} />
          <span>
            Stage-1 routing speed @{" "}
            <strong>N = {Number(corpusScale).toLocaleString()} docs</strong>
          </span>
          <small className="flow-legend">
            <i className="leg-dot local" /> Local System-1 (0 tokens)
            <i className="leg-dot verify" /> Deterministic Verifier
            <i className="leg-dot llm" /> External LLM API Call
          </small>
        </div>
        <div className="flow-bars">
          {architectures.map((a) => {
            const ms = a.stage1_ms[corpusScale] ?? 290;
            const pct = Math.min(
              100,
              Math.max(8, Math.round((Math.log10(Math.max(10, ms)) / maxLogMs) * 100)),
            );
            const slow = ms >= 4000;
            return (
              <div
                key={a.id}
                className={`flow-bar-row ${a.id === inspectedMode ? "highlight" : ""}`}
                onClick={() => onInspect(a.id)}
              >
                <span className="flow-bar-label">
                  {a.short_label}
                  {a.id === recommendedArch && <em>★</em>}
                </span>
                <div className="flow-bar-track">
                  <div
                    className={`flow-bar-fill ${slow ? "warn" : "fast"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <strong className="flow-bar-val">{fmtMs(ms)}</strong>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
