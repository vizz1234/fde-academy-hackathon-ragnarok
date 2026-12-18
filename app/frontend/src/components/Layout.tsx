import { useEffect, useState, type ReactNode } from "react";
import {
  ShieldCheck,
  MessageSquare,
  Files,
  Database,
  ArrowUpRight,
  CircleHelp,
  ChevronDown,
} from "lucide-react";
import { api } from "../api";
import { identities, type Identity } from "../types";
import { Dialog } from "./Dialog";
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
  const [health, setHealth] = useState<{ rag: string; ocr: boolean } | null>(
    null,
  );
  const [help, setHelp] = useState(false);
  useEffect(() => {
    api<{ rag: string; ocr: boolean }>("/health")
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);
  const documentsUrl = import.meta.env.DEV ? "/documents.html" : "/documents";
  const dataUrl = import.meta.env.DEV ? "/data.html" : "/data";
  return (
    <div className="workspace">
      <aside className="sidebar">
        <a className="brand" href="/">
          <span className="brand-mark">
            <ShieldCheck size={25} />
          </span>
          <span>
            LaneSure<small>CLAIMS WORKSPACE</small>
          </span>
        </a>
        <div className="nav-label">WORKSPACE</div>
        <nav>
          <a className={page === "chat" ? "active" : ""} href="/">
            <MessageSquare size={19} />
            Assistant<span>01</span>
          </a>
          <a
            className={page === "documents" ? "active" : ""}
            href={documentsUrl}
          >
            <Files size={19} />
            Documents<span>02</span>
          </a>
          <a className={page === "data" ? "active" : ""} href={dataUrl}>
            <Database size={19} />
            Data explorer<span>03</span>
          </a>
        </nav>
        <div className="sidebar-note">
          <ShieldCheck size={22} />
          <strong>Answers with evidence.</strong>
          <p>Keep the conversation close to the source.</p>
        </div>
        <div className="sidebar-bottom">
          <button onClick={() => setHelp(true)}>
            <CircleHelp size={17} />
            Workspace guide
          </button>
          <a href="/docs" target="_blank" rel="noreferrer">
            API documentation
            <ArrowUpRight size={15} />
          </a>
          <span>RAGnarök / 2026</span>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div>
            Workspace <span>/</span>{" "}
            <strong>
              {page === "chat"
                ? "Assistant"
                : page === "documents"
                  ? "Documents"
                  : "Data explorer"}
            </strong>
          </div>
          <div className="top-right">
            <span className="status">
              <i className={health ? "green" : ""} />
              {health
                ? health.rag === "configured"
                  ? "AI configured"
                  : "Evidence mode"
                : "API unavailable"}
            </span>
            <div className="identity">
              <span className="avatar">
                {user.role === "customer" ? "CU" : "ST"}
              </span>
              <label>
                <small>DEMO IDENTITY</small>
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
              <ChevronDown size={13} />
            </div>
          </div>
        </header>
        <main>{children}</main>
        <footer>
          LaneSure General Insurance · Synthetic demonstration data
          <span>Read-only claims access</span>
        </footer>
      </div>
      {help && (
        <Dialog title="Your claims workspace" onClose={() => setHelp(false)}>
          <p>
            Upload documents, check the extracted text, then ask questions about
            your files. Citations show exactly where matching evidence was
            found.
          </p>
          <p>
            Voice input depends on your browser. Text chat always remains
            available.
          </p>
          <p>
            This is a hackathon demo: the identity selector is not
            authentication. Uploaded files belong to the selected demo identity.
            Use synthetic data only.
          </p>
          <p>
            AI synthesis requires a configured RAG service. Without it, the
            assistant displays matching excerpts. OCR is{" "}
            {health?.ocr ? "available" : "not installed on this host"}.
          </p>
        </Dialog>
      )}
    </div>
  );
}
