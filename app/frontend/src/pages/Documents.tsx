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
  Lock,
} from "lucide-react";
import { api } from "../api";
import type { CorpusDocument, DocumentRecord, Identity } from "../types";
import { Dialog } from "../components/Dialog";

export function Documents({ user }: { user: Identity }) {
  const [sourceTab, setSourceTab] = useState<"uploads" | "corpus">("uploads");
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [corpusDocs, setCorpusDocs] = useState<CorpusDocument[]>([]);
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
  const headers = { "X-User-ID": user.id, "X-User-Role": user.role };

  async function load() {
    setLoading(true);
    try {
      const [uploads, builtIn] = await Promise.all([
        api<DocumentRecord[]>("/api/documents", { headers }),
        api<CorpusDocument[]>("/api/corpus", { headers }).catch(() => []),
      ]);
      setDocs(uploads);
      setCorpusDocs(builtIn);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    return () => xhr.current?.abort();
  }, [user.id, user.role]);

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
      setSourceTab("uploads");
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

  const shownUploads = docs.filter(
    (d) =>
      (filter === "all" || d.status === filter) &&
      d.name.toLowerCase().includes(search.toLowerCase()),
  );
  const shownCorpus = corpusDocs.filter(
    (d) =>
      (filter === "all" || d.status === filter) &&
      d.path.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <div className="documents-page">
      <div className="page-top">
        <div>
          <h1>My uploads</h1>
          <p>
            Manage your uploaded documents and browse the built-in LaneSure data
            room available to your role.
          </p>
        </div>
        <span className="count-pill">
          {sourceTab === "uploads"
            ? `${docs.length} / 50 uploads`
            : `${corpusDocs.length} data room files`}
        </span>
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
        <span className="upload-icon" aria-hidden="true">
          <Upload size={24} />
        </span>
        <div>
          <h2>{busy ? phase : "Upload a document or recording"}</h2>
          <p>Drag a file here, or choose one from your device.</p>
          <small>
            PDF, PNG/JPG/WEBP, DOCX, XLSX, CSV, TXT/MD, WAV · up to 10 MB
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
          <Upload size={16} />
          <span>Upload file</span>
        </button>
        <input
          ref={input}
          type="file"
          className="sr-only"
          accept=".pdf,.png,.jpg,.jpeg,.webp,.docx,.xlsx,.csv,.txt,.md,.wav"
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
        <div className="tabs" role="tablist" aria-label="Document source">
          <button
            role="tab"
            aria-selected={sourceTab === "uploads"}
            onClick={() => setSourceTab("uploads")}
          >
            My uploads <span>{docs.length}</span>
          </button>
          <button
            role="tab"
            aria-selected={sourceTab === "corpus"}
            onClick={() => setSourceTab("corpus")}
          >
            LaneSure data room <span>{corpusDocs.length}</span>
          </button>
        </div>

        <div className="toolbar-controls">
          <div className="status-pills" role="group" aria-label="Filter status">
            {["all", "ready", "failed"].map((t) => (
              <button
                key={t}
                className={filter === t ? "pill active" : "pill"}
                onClick={() => setFilter(t)}
              >
                {t === "all"
                  ? "All"
                  : t === "ready"
                    ? "Ready"
                    : "Needs attention"}
              </button>
            ))}
          </div>

          <label className="search-field">
            <Search size={16} />
            <input
              aria-label="Search documents"
              placeholder="Filter by filename…"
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
      </div>

      <section className="library">
        {loading ? (
          <div className="empty">
            <span className="spinner" />
            Loading documents…
          </div>
        ) : sourceTab === "uploads" ? (
          shownUploads.length ? (
            <div className="document-list">
              {shownUploads.map((d) => (
                <div className="document-row" key={d.id}>
                  <span className="file-icon" aria-hidden="true">
                    <FileText size={20} />
                  </span>
                  <div className="file-description">
                    <strong>{d.name}</strong>
                    <small>
                      {(d.size / 1024).toFixed(1)} KB · {d.created} UTC
                    </small>
                    <p>{d.message}</p>
                  </div>
                  <div className="row-actions">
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
                </div>
              ))}
            </div>
          ) : (
            <div className="empty">
              <FolderOpen size={34} />
              <h3>
                {search || filter !== "all"
                  ? "No matching uploads"
                  : "No uploaded files in this workspace"}
              </h3>
              <p>
                {search || filter !== "all"
                  ? "Try clearing the filter or search query."
                  : "Upload a document above, or switch to the LaneSure data room tab."}
              </p>
            </div>
          )
        ) : shownCorpus.length ? (
          <div className="document-list">
            {shownCorpus.map((d) => (
              <div className="document-row" key={d.path}>
                <span className="file-icon" aria-hidden="true">
                  {d.access_level === "manager" ? (
                    <Lock size={19} />
                  ) : (
                    <FileText size={20} />
                  )}
                </span>
                <div className="file-description">
                  <strong>{d.path}</strong>
                  <small>
                    {(d.size / 1024).toFixed(1)} KB · Access: {d.access_level}
                  </small>
                  <p>{d.message}</p>
                </div>
                <span className={"badge " + d.status}>
                  {d.status === "ready" && <CheckCircle2 size={13} />}{" "}
                  {d.status}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">
            <FolderOpen size={34} />
            <h3>No matching data room files</h3>
            <p>Adjust your search or status filter.</p>
          </div>
        )}
      </section>

      <div className="library-foot">
        <CheckCircle2 size={16} />
        <span>
          Uploads are isolated per demo identity ({user.id}). Data room access
          follows role permissions ({user.role.replace("_", " ")}).
        </span>
      </div>

      {selected && (
        <Dialog title={selected.name} onClose={() => setSelected(null)}>
          <div className="notice">{selected.message}</div>
          <div className="preview-blocks">
            {selected.blocks?.map((b, i) => (
              <section key={i}>
                <strong className="preview-locator">{b.locator}</strong>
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
            Remove <strong>{deleting.name}</strong> and its extracted passages
            from this workspace. This cannot be undone.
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
