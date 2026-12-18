import { useEffect, useRef, useState } from "react";
import {
  Upload,
  FileText,
  Trash2,
  Eye,
  Search,
  FolderOpen,
  RefreshCw,
  CheckCircle2,
} from "lucide-react";
import { api } from "../api";
import type { DocumentRecord, Identity } from "../types";
import { Dialog } from "../components/Dialog";
export function Documents({ user }: { user: Identity }) {
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [phase, setPhase] = useState("");
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<DocumentRecord | null>(null);
  const [deleting, setDeleting] = useState<DocumentRecord | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const xhr = useRef<XMLHttpRequest | null>(null);
  const headers = { "X-User-ID": user.id };
  async function load() {
    try {
      setDocs(await api<DocumentRecord[]>("/api/documents", { headers }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
    return () => xhr.current?.abort();
  }, [user.id]);
  async function upload(file?: File) {
    if (!file || busy) return;
    if (file.size > 10 * 1024 * 1024) {
      setError("Choose a file smaller than 10 MB.");
      return;
    }
    setBusy(true);
    setError("");
    setProgress(0);
    setPhase("Uploading " + file.name);
    try {
      await new Promise<void>((resolve, reject) => {
        const request = new XMLHttpRequest();
        xhr.current = request;
        request.open("POST", "/api/documents");
        request.setRequestHeader("X-User-ID", user.id);
        request.timeout = 180000;
        request.upload.onprogress = (e) => {
          if (e.lengthComputable) {
            setProgress(Math.round((e.loaded / e.total) * 100));
            if (e.loaded === e.total)
              setPhase("Extracting and indexing " + file.name);
          }
        };
        request.onload = () => {
          let body;
          try {
            body = JSON.parse(request.responseText);
          } catch {
            reject(new Error("The server returned an invalid response."));
            return;
          }
          if (request.status >= 200 && request.status < 300) {
            if (body.status === "failed") setError(body.message);
            resolve();
          } else
            reject(
              new Error(
                typeof body.detail === "string"
                  ? body.detail
                  : "Upload failed.",
              ),
            );
        };
        request.onerror = () =>
          reject(new Error("Upload failed. Check the connection and retry."));
        request.ontimeout = () =>
          reject(
            new Error(
              "Processing took too long. Refresh the library to check its status.",
            ),
          );
        request.onabort = () => reject(new Error("Upload cancelled."));
        const form = new FormData();
        form.append("file", file);
        request.send(form);
      });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      await load();
      if (input.current) input.current.value = "";
    }
  }
  async function preview(doc: DocumentRecord) {
    try {
      setSelected(
        await api<DocumentRecord>("/api/documents/" + doc.id, { headers }),
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api("/api/documents/" + deleting.id, { method: "DELETE", headers });
      setDeleting(null);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const shown = docs.filter(
    (d) =>
      (filter === "all" || d.status === filter) &&
      d.name.toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <div className="documents-page">
      <div className="page-top">
        <div>
          <span className="eyebrow">YOUR SOURCE OF CLARITY</span>
          <h1>Document library</h1>
          <p>
            Give your assistant the context it needs. Keep the evidence in view.
          </p>
        </div>
        <span className="count-pill">{docs.length} / 50 files</span>
      </div>
      <div
        className="upload-zone"
        data-drag={drag}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          void upload(e.dataTransfer.files[0]);
        }}
      >
        <span className="upload-icon">
          <Upload size={25} />
        </span>
        <div>
          <h2>{busy ? phase : "A new document. A clearer answer."}</h2>
          <p>Drop a file here, or browse your computer.</p>
          <small>
            PDF, images, Word, Excel, CSV or text · up to 10 MB · one file at a
            time
          </small>
          {busy && (
            <div className="progress">
              <div style={{ width: progress + "%" }} />
            </div>
          )}
        </div>
        <button
          className="primary"
          disabled={busy}
          onClick={() => input.current?.click()}
        >
          <PlusIcon />
          Upload document
        </button>
        <input
          ref={input}
          type="file"
          className="sr-only"
          accept=".pdf,.png,.jpg,.jpeg,.webp,.docx,.xlsx,.csv,.txt,.md"
          onChange={(e) => void upload(e.target.files?.[0])}
        />
      </div>
      {error && (
        <div className="notice error" role="alert">
          {error}
          <button onClick={() => setError("")}>Dismiss</button>
        </div>
      )}
      <div className="library-toolbar">
        <div className="tabs" role="tablist" aria-label="Document status">
          {["all", "ready", "failed"].map((t) => (
            <button
              role="tab"
              key={t}
              aria-selected={filter === t}
              onClick={() => setFilter(t)}
            >
              {t === "all"
                ? "All documents"
                : t === "ready"
                  ? "Ready"
                  : "Needs attention"}
            </button>
          ))}
        </div>
        <label className="search-field">
          <Search size={17} />
          <input
            aria-label="Search documents"
            placeholder="Find a document…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <button
          className="icon-button"
          onClick={() => void load()}
          aria-label="Refresh documents"
        >
          <RefreshCw size={17} />
        </button>
      </div>
      <section className="library">
        {loading ? (
          <div className="empty">
            <span className="spinner" />
            Loading your library…
          </div>
        ) : shown.length ? (
          <div className="document-list">
            {shown.map((d) => (
              <div className="document-row" key={d.id}>
                <span className="file-icon">
                  <FileText size={23} />
                </span>
                <div className="file-description">
                  <strong>{d.name}</strong>
                  <small>
                    {(d.size / 1024).toFixed(1)} KB · {d.created} UTC
                  </small>
                  <p>{d.message}</p>
                </div>
                <span className={"badge " + d.status}>
                  {d.status === "ready" && <CheckCircle2 size={13} />}{" "}
                  {d.status}
                </span>
                <button
                  className="icon-button"
                  aria-label={"Preview " + d.name}
                  onClick={() => void preview(d)}
                >
                  <Eye size={18} />
                </button>
                <button
                  className="icon-button"
                  disabled={busy}
                  aria-label={"Delete " + d.name}
                  onClick={() => setDeleting(d)}
                >
                  <Trash2 size={17} />
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">
            <FolderOpen size={36} />
            <h3>
              {search || filter !== "all"
                ? "No matching documents"
                : "Your library starts here"}
            </h3>
            <p>
              {search || filter !== "all"
                ? "Try a different filter or search."
                : "Upload a document to extract its text and make it searchable."}
            </p>
          </div>
        )}
      </section>
      <div className="library-foot">
        <ShieldNote />
        Files stay in this demo identity’s workspace. Inspect extracted text
        before asking questions.
      </div>
      {selected && (
        <Dialog title={selected.name} onClose={() => setSelected(null)}>
          <div className="notice">{selected.message}</div>
          <div className="preview-blocks">
            {selected.blocks?.map((b, i) => (
              <section key={i}>
                <span className="eyebrow">{b.locator}</span>
                <pre>{b.text}</pre>
              </section>
            ))}
          </div>
        </Dialog>
      )}
      {deleting && (
        <Dialog
          title="Delete this document?"
          onClose={() => {
            if (!busy) setDeleting(null);
          }}
        >
          <p>
            Remove <strong>{deleting.name}</strong>, its file and extracted
            passages from this workspace. This cannot be undone.
          </p>
          <div className="dialog-actions">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => setDeleting(null)}
            >
              Keep document
            </button>
            <button
              className="danger"
              disabled={busy}
              onClick={() => void remove()}
            >
              Delete document
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
function PlusIcon() {
  return <Upload size={16} />;
}
function ShieldNote() {
  return <CheckCircle2 size={16} />;
}
