import { useEffect, useState } from "react";
import { ChevronDown, Database, Download, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { DataPage, DataSource, DataTable, Identity } from "../types";

export function DataExplorer({ user }: { user: Identity }) {
  const [tables, setTables] = useState<DataTable[]>([]);
  const [selected, setSelected] = useState("");
  const [data, setData] = useState<DataPage | null>(null);
  const [source, setSource] = useState<DataSource | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const headers = { "X-User-ID": user.id, "X-User-Role": user.role };

  async function loadTables() {
    setLoading(true);
    setError("");
    try {
      const result = await api<{ tables: DataTable[]; source?: DataSource }>(
        "/api/data/tables",
        { headers },
      );
      setTables(result.tables);
      if (result.source) setSource(result.source);
      setSelected((current) => current || result.tables[0]?.name || "");
    } catch (e) {
      setError((e as Error).message);
      setTables([]);
      setData(null);
      setSource(null);
    } finally {
      setLoading(false);
    }
  }

  async function loadPage(table: string, append = false) {
    if (!table) return;
    append ? setLoadingMore(true) : setLoading(true);
    setError("");
    try {
      const offset = append ? data?.rows.length || 0 : 0;
      const next = await api<DataPage>(
        `/api/data/${table}?offset=${offset}&limit=100`,
        { headers },
      );
      if (next.source) setSource(next.source);
      setData((current) =>
        append && current
          ? { ...next, rows: [...current.rows, ...next.rows] }
          : next,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      append ? setLoadingMore(false) : setLoading(false);
    }
  }

  useEffect(() => {
    void loadTables();
  }, [user.id]);

  useEffect(() => {
    if (selected) void loadPage(selected);
  }, [selected, user.id]);

  function exportVisible() {
    if (!data) return;
    const csv = [
      data.columns,
      ...data.rows.map((row) =>
        data.columns.map((column) => String(row[column] ?? "")),
      ),
    ]
      .map((row) =>
        row.map((value) => `"${value.replaceAll('"', '""')}"`).join(","),
      )
      .join("\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${data.table}-visible-rows.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const activeSource = data?.source ?? source;

  return (
    <div className="data-page">
      <div className="page-top">
        <div>
          <h1>Data explorer</h1>
          <p>
            Inspect read-only claims records from Neon PostgreSQL when online,
            with local SQLite fallback.
          </p>
        </div>
        <div className="data-head-actions">
          {activeSource && (
            <span
              className={`db-status ${activeSource === "neon" ? "live" : "fallback"}`}
              aria-live="polite"
            >
              <i
                className={`led-dot ${activeSource === "neon" ? "live" : "offline"}`}
                aria-hidden="true"
              />
              {activeSource === "neon"
                ? "Live · Neon DB"
                : "Fallback · Local SQLite"}
            </span>
          )}
          <button
            className="secondary"
            disabled={!selected || loading}
            onClick={() => void loadPage(selected)}
          >
            <RefreshCw size={16} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      <div className="data-toolbar">
        <label className="table-select">
          <Database size={17} /> <span>Table</span>
          <select
            aria-label="Database table"
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
            disabled={!tables.length}
          >
            <option value="">Choose a table</option>
            {tables.map((table) => (
              <option key={table.name} value={table.name}>
                {table.name}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </label>
        <span className="data-note">100 rows loaded per page</span>
        {data && (
          <button className="secondary" onClick={exportVisible}>
            <Download size={15} />
            <span>Export visible CSV</span>
          </button>
        )}
      </div>

      {error && (
        <div className="notice error" role="alert">
          {error}
          <button onClick={() => setError("")}>Dismiss</button>
        </div>
      )}

      {loading ? (
        <div className="empty">
          <span className="spinner" /> Loading database…
        </div>
      ) : data ? (
        <section className="data-card">
          <div className="data-card-head">
            <div>
              <h2>{data.table}</h2>
              <p>
                Showing {data.rows.length} of {data.total.toLocaleString()}{" "}
                records.
              </p>
            </div>
            <span className="badge ready">Read-only</span>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {data.columns.map((column) => (
                    <th key={column}>{column}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row, index) => (
                  <tr key={`${data.offset}-${index}`}>
                    {data.columns.map((column) => (
                      <td key={column}>{formatValue(row[column])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="load-more">
            {data.has_more ? (
              <button
                className="primary"
                disabled={loadingMore}
                onClick={() => void loadPage(selected, true)}
              >
                {loadingMore ? "Loading…" : "Load 100 more"}
              </button>
            ) : (
              <span>All available records are loaded.</span>
            )}
          </div>
        </section>
      ) : (
        <div className="empty">
          <Database size={34} />
          <h3>No table available</h3>
          <p>
            {user.role === "customer"
              ? "Switch to a staff demo identity (ST-003 or ST-031) to inspect database tables."
              : "Select a table above to inspect its records."}
          </p>
        </div>
      )}
    </div>
  );
}

function formatValue(value: unknown) {
  return value === null || value === undefined ? "—" : String(value);
}
