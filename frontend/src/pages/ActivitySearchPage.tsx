import { Activity, ChevronLeft, ChevronRight, Monitor } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, AuditEventItem, hasPermission } from "../api/client";
import { useAuth } from "../context/AuthContext";

interface AuditPageResponse {
  page: number;
  limit: number;
  total: number;
  items: AuditEventItem[];
}

export function ActivitySearchPage() {
  const { activeStore } = useAuth();
  const [page, setPage] = useState(1);
  const [deviceInput, setDeviceInput] = useState("");
  const [appliedDevice, setAppliedDevice] = useState("");
  const [data, setData] = useState<AuditPageResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadSeqRef = useRef(0);

  const storeId = activeStore?.store_id;
  const canReadAudit = hasPermission(activeStore, "audit:read");

  useEffect(() => {
    loadSeqRef.current += 1;
    setPage(1);
    setDeviceInput("");
    setAppliedDevice("");
    setData(null);
    setError(null);
    setIsLoading(false);
  }, [storeId]);

  const loadFeed = useCallback(async (targetPage: number, dev: string) => {
    if (!storeId || !canReadAudit) return;
    const seq = ++loadSeqRef.current;
    setError(null);
    setIsLoading(true);
    try {
      const qs = new URLSearchParams({ page: String(targetPage), limit: "15" });
      if (dev.trim()) qs.set("device", dev.trim());
      const res = await apiFetch<AuditPageResponse>(`/stores/${storeId}/audit?${qs.toString()}`);
      if (seq !== loadSeqRef.current) return;
      setData(res);
    } catch (e) {
      if (seq !== loadSeqRef.current) return;
      setError((e as Error).message);
    } finally {
      if (seq === loadSeqRef.current) {
        setIsLoading(false);
      }
    }
  }, [storeId, canReadAudit]);

  useEffect(() => {
    const trimmed = deviceInput.trim();
    if (trimmed === appliedDevice) return;
    const t = setTimeout(() => {
      setPage(1);
      setAppliedDevice(trimmed);
    }, 300);
    return () => clearTimeout(t);
  }, [deviceInput, appliedDevice]);

  useEffect(() => {
    void loadFeed(page, appliedDevice);
  }, [loadFeed, page, appliedDevice]);

  if (!activeStore) return null;

  if (!canReadAudit) {
    return (
      <div className="card" style={{ padding: 24 }}>
        <h2 style={{ marginTop: 0 }}>Activity Feed & Operational Audit</h2>
        <div style={{ fontSize: 14, color: "var(--text-muted)" }}>
          You do not have permission to view the store audit log.
        </div>
      </div>
    );
  }

  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.limit)) : 1;

  const handleFilterSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = deviceInput.trim();
    if (trimmed !== appliedDevice) {
      setPage(1);
      setAppliedDevice(trimmed);
    } else if (page !== 1) {
      setPage(1);
    } else {
      void loadFeed(1, appliedDevice);
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2 style={{ margin: 0 }}>Activity Feed & Operational Audit</h2>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Paginated cross-device activity feed and store-wide operational audit events.
          </div>
        </div>
        <form onSubmit={handleFilterSubmit} style={{ display: "flex", gap: 8, flexWrap: "wrap", maxWidth: "100%" }}>
          <input
            className="input"
            style={{ flex: "1 1 180px", minWidth: 0, maxWidth: "100%" }}
            placeholder="Filter by device name..."
            value={deviceInput}
            onChange={(e) => setDeviceInput(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary">
            Filter
          </button>
        </form>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}

      <div className="card" style={{ padding: 0 }}>
        <div className="table-wrap">
          <table className="table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Actor</th>
              <th>Device</th>
              <th>Action</th>
              <th>Summary</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && !data ? (
              <tr>
                <td colSpan={5} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                  Loading activity...
                </td>
              </tr>
            ) : !data || data.items.length === 0 ? (
              <tr>
                <td colSpan={5} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                  {appliedDevice
                    ? `No audit events match device "${appliedDevice}".`
                    : "No audit events recorded yet. Perform actions in POS, Inventory, or Settings to see events here."}
                </td>
              </tr>
            ) : (
              data.items.map((ev) => (
                <tr key={ev.id}>
                  <td style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {new Date(ev.created_at).toLocaleString()}
                  </td>
                  <td style={{ fontWeight: 600 }}>{ev.actor_name}</td>
                  <td>
                    <span className="badge badge-neutral">
                      <Monitor size={11} style={{ marginRight: 4 }} />
                      {ev.device_name}
                    </span>
                  </td>
                  <td>
                    <span className="badge badge-info">
                      <Activity size={11} style={{ marginRight: 4 }} />
                      {ev.action}
                    </span>
                  </td>
                  <td>{ev.summary}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        </div>
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Showing page {page} of {totalPages} ({data?.total ?? 0} total events)
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            className="btn btn-secondary"
            disabled={isLoading || page <= 1}
            onClick={() => setPage((p) => p - 1)}
          >
            <ChevronLeft size={15} /> Prev
          </button>
          <button
            className="btn btn-secondary"
            disabled={isLoading || page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
          >
            Next <ChevronRight size={15} />
          </button>
        </div>
      </div>
    </div>
  );
}
