import { useEffect, useState, type ReactNode } from "react";
import {
  ShieldCheck,
  MessageSquare,
  Files,
  Database,
  BarChart3,
  Sliders,
  ArrowUpRight,
  CircleHelp,
  ChevronDown,
} from "lucide-react";
import { api } from "../api";
import { identities, type Identity } from "../types";
import { Dialog } from "./Dialog";

type HealthState = {
  rag: string;
  ocr: boolean;
  corpus?: { ready: number; failed: number };
};

export function Layout({
  page,
  user,
  onUser,
  children,
}: {
  page: string;
  user: Identity;
  onUser: (u: Identity) => void;
  children: ReactNode;
}) {
  const [health, setHealth] = useState<HealthState | null>(null);
  const [help, setHelp] = useState(false);

  useEffect(() => {
    api<HealthState>("/health")
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const documentsUrl = import.meta.env.DEV ? "/documents.html" : "/documents";
  const dataUrl = import.meta.env.DEV ? "/data.html" : "/data";
  const dashboardUrl = import.meta.env.DEV ? "/dashboard.html" : "/dashboard";
  const workbenchUrl = import.meta.env.DEV ? "/workbench.html" : "/workbench";
  const pageTitle =
    page === "chat"
      ? "Assistant"
      : page === "documents"
        ? "My uploads"
        : page === "dashboard"
          ? "Manager dashboard"
          : page === "workbench"
            ? "Outer-loop workbench"
            : "Data explorer";

  const avatarCode =
    user.role === "customer"
      ? "CU"
      : user.role === "claims_manager"
        ? "MG"
        : "EX";

  return (
    <div className="workspace">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="sidebar-head">
          <a className="brand" href="/">
            <span className="brand-mark">
              <ShieldCheck size={22} />
            </span>
            <span>
              LaneSure<small>Claims desk</small>
            </span>
          </a>
          <button
            className="mobile-help-btn"
            aria-label="Workspace guide"
            onClick={() => setHelp(true)}
          >
            <CircleHelp size={18} />
          </button>
        </div>
        <nav>
          <a
            className={page === "chat" ? "active" : ""}
            href="/"
            aria-current={page === "chat" ? "page" : undefined}
          >
            <MessageSquare size={18} />
            Assistant
          </a>
          <a
            className={page === "documents" ? "active" : ""}
            href={documentsUrl}
            aria-current={page === "documents" ? "page" : undefined}
          >
            <Files size={18} />
            My uploads
          </a>
          <a
            className={page === "data" ? "active" : ""}
            href={dataUrl}
            aria-current={page === "data" ? "page" : undefined}
          >
            <Database size={18} />
            Data explorer
          </a>
          {user.role === "claims_manager" && (
            <>
              <a
                className={page === "dashboard" ? "active" : ""}
                href={dashboardUrl}
                aria-current={page === "dashboard" ? "page" : undefined}
              >
                <BarChart3 size={18} />
                Dashboard
              </a>
              <a
                className={page === "workbench" ? "active" : ""}
                href={workbenchUrl}
                aria-current={page === "workbench" ? "page" : undefined}
              >
                <Sliders size={18} />
                Workbench
              </a>
            </>
          )}
        </nav>
        <div className="sidebar-note">
          <strong>Evidence-backed desk</strong>
          <p>
            Calculations run deterministically in code and cite the governing
            clauses and records.
          </p>
        </div>
        <div className="sidebar-bottom">
          <button onClick={() => setHelp(true)}>
            <CircleHelp size={17} />
            Workspace guide
          </button>
          <a href="/docs" target="_blank" rel="noreferrer">
            API reference
            <ArrowUpRight size={15} />
          </a>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="breadcrumb">
            <span>Workspace</span>
            <span aria-hidden="true">/</span>
            <strong>{pageTitle}</strong>
          </div>
          <div className="top-right">
            <span className="status">
              <i className={health ? "green" : ""} />
              {health
                ? health.rag === "configured"
                  ? "AI synthesis active"
                  : `Evidence mode${health.corpus ? ` · ${health.corpus.ready} docs` : ""}`
                : "API unavailable"}
            </span>
            <div className="identity">
              <span className="avatar" aria-hidden="true">
                {avatarCode}
              </span>
              <label>
                <span className="identity-caption">Demo identity</span>
                <select
                  aria-label="Demo identity"
                  value={user.id}
                  onChange={(e) =>
                    onUser(identities.find((u) => u.id === e.target.value)!)
                  }
                >
                  {identities.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.label}
                    </option>
                  ))}
                </select>
              </label>
              <ChevronDown size={14} aria-hidden="true" />
            </div>
          </div>
        </header>

        <main>{children}</main>

        <footer>
          <span>LaneSure General Insurance · Synthetic hackathon data</span>
          <span>Read-only claims database</span>
        </footer>
      </div>

      {help && (
        <Dialog title="LaneSure claims workspace" onClose={() => setHelp(false)}>
          <p>
            Ask about claims, policy clauses, or uploaded documents. Every
            response cites the database tables or document passages used.
          </p>
          <p>
            Role permissions are enforced per demo identity: customers see only
            their own claims and public wordings, claims executives see masked
            contact details, and claims managers can access SIU files.
          </p>
          <p>
            Voice dictation and read-aloud depend on browser support; text input
            is always available.
          </p>
          <p>
            This identity selector is for hackathon demonstration only, not
            production authentication.
          </p>
        </Dialog>
      )}
    </div>
  );
}
