import { AlertTriangle, CheckCircle2, ClipboardCheck, History, PackageX, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch, hasPermission, Product, StockCount, StockMovement } from "../api/client";
import { useAuth } from "../context/AuthContext";

const MOVEMENT_PAGE_SIZE = 50;
const MOVEMENT_TYPES = ["restock", "sale", "purchase", "adjustment", "return", "damage"] as const;

function movementTypeBadgeClass(type: string): string {
  switch (type) {
    case "restock":
    case "purchase":
      return "badge-success";
    case "sale":
    case "damage":
      return "badge-danger";
    case "return":
      return "badge-info";
    case "adjustment":
      return "badge-warning";
    default:
      return "badge-neutral";
  }
}

export function StockOperationsPage() {
  const { activeStore } = useAuth();
  const [products, setProducts] = useState<Product[]>([]);
  const [counts, setCounts] = useState<StockCount[]>([]);
  const [tab, setTab] = useState<"alerts" | "adjust" | "count" | "history">("alerts");
  const [adjustProductId, setAdjustProductId] = useState("");
  const [adjustDelta, setAdjustDelta] = useState("0");
  const [adjustNote, setAdjustNote] = useState("");
  const [countTitle, setCountTitle] = useState("Monthly Physical Count");
  const [countedMap, setCountedMap] = useState<Record<string, number>>({});
  const [movements, setMovements] = useState<StockMovement[]>([]);
  const [movementsLoading, setMovementsLoading] = useState(false);
  const [hasMoreMovements, setHasMoreMovements] = useState(false);
  const [filterProductId, setFilterProductId] = useState("");
  const [filterType, setFilterType] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;

  const productNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    products.forEach((p) => {
      map[p.id] = p.name;
    });
    return map;
  }, [products]);

  const loadData = useCallback(async () => {
    if (!storeId) return;
    try {
      const [prods, sc] = await Promise.all([
        apiFetch<Product[]>(`/stores/${storeId}/products`),
        apiFetch<StockCount[]>(`/stores/${storeId}/products/stock-counts`),
      ]);
      setProducts(prods);
      setCounts(sc);
      if (prods.length > 0) {
        setAdjustProductId((prev) => prev || prods[0].id);
      }
      const initial: Record<string, number> = {};
      prods.forEach((p) => {
        initial[p.id] = p.stock_qty;
      });
      setCountedMap(initial);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [storeId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const loadMovements = useCallback(
    async (offset: number, append: boolean) => {
      if (!storeId) return;
      setMovementsLoading(true);
      try {
        const params = new URLSearchParams({
          limit: String(MOVEMENT_PAGE_SIZE),
          offset: String(offset),
        });
        if (filterProductId) params.set("product_id", filterProductId);
        if (filterType) params.set("movement_type", filterType);

        const rows = await apiFetch<StockMovement[]>(`/stores/${storeId}/products/movements?${params.toString()}`);
        setMovements((prev) => (append ? [...prev, ...rows] : rows));
        setHasMoreMovements(rows.length === MOVEMENT_PAGE_SIZE);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setMovementsLoading(false);
      }
    },
    [storeId, filterProductId, filterType]
  );

  useEffect(() => {
    void loadMovements(0, false);
  }, [loadMovements]);

  if (!activeStore) return null;

  const canWriteStock = hasPermission(activeStore, "product:write");
  const activeTab = !canWriteStock && tab === "adjust" ? "alerts" : tab;
  const outOfStock = products.filter((p) => p.stock_qty === 0);
  const lowStock = products.filter((p) => p.stock_qty > 0 && p.stock_qty <= p.low_stock_threshold);

  const handleAdjust = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteStock) return;
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/stores/${activeStore.store_id}/products/${adjustProductId}/adjust-stock`, {
        method: "POST",
        body: JSON.stringify({ delta_qty: Number(adjustDelta), note: adjustNote }),
      });
      setMessage("Stock adjusted successfully.");
      setAdjustDelta("0");
      setAdjustNote("");
      await Promise.all([loadData(), loadMovements(0, false)]);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleCreateCount = async () => {
    if (!canWriteStock) return;
    setError(null);
    setMessage(null);
    try {
      const items = products.map((p) => ({
        product_id: p.id,
        counted_qty: countedMap[p.id] ?? p.stock_qty,
      }));
      await apiFetch(`/stores/${activeStore.store_id}/products/stock-counts`, {
        method: "POST",
        body: JSON.stringify({ title: countTitle, items }),
      });
      setMessage("Physical stock count saved.");
      await loadData();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleReconcile = async (countId: string) => {
    if (!canWriteStock) return;
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/stores/${activeStore.store_id}/products/stock-counts/${countId}/reconcile`, {
        method: "POST",
      });
      setMessage("Stock count reconciled and inventory updated.");
      await Promise.all([loadData(), loadMovements(0, false)]);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div>
        <h2 style={{ margin: 0 }}>Stock Operations</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Low-stock & out-of-stock indicators, manual stock adjustments, physical stock counting, and movement history.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${activeTab === "alerts" ? "active" : ""}`} onClick={() => setTab("alerts")}>
          Stock Indicators ({outOfStock.length + lowStock.length})
        </button>
        {canWriteStock && (
          <button className={`tab-btn ${activeTab === "adjust" ? "active" : ""}`} onClick={() => setTab("adjust")}>
            Stock Adjustments
          </button>
        )}
        <button className={`tab-btn ${activeTab === "count" ? "active" : ""}`} onClick={() => setTab("count")}>
          Physical Stock Count
        </button>
        <button className={`tab-btn ${activeTab === "history" ? "active" : ""}`} onClick={() => setTab("history")}>
          <History size={14} style={{ marginRight: 6, verticalAlign: "text-bottom" }} />
          Movement History
        </button>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}
      {message && <div className="badge badge-success">{message}</div>}

      {activeTab === "alerts" && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 16 }}>
          <div className="card" style={{ padding: 18 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, color: "var(--danger)", marginBottom: 12 }}>
              <PackageX size={18} /> Out of Stock ({outOfStock.length})
            </div>
            {outOfStock.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>No out-of-stock items.</div>
            ) : (
              outOfStock.map((p) => (
                <div key={p.id} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid var(--border)" }}>
                  <span>{p.name}</span>
                  <span className="badge badge-danger">0 {p.unit_type}</span>
                </div>
              ))
            )}
          </div>

          <div className="card" style={{ padding: 18 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, color: "#b45309", marginBottom: 12 }}>
              <AlertTriangle size={18} /> Low Stock ({lowStock.length})
            </div>
            {lowStock.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>All stocked items are healthy.</div>
            ) : (
              lowStock.map((p) => (
                <div key={p.id} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid var(--border)" }}>
                  <span>{p.name}</span>
                  <span className="badge badge-warning">
                    {p.stock_qty} / {p.low_stock_threshold} {p.unit_type}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {activeTab === "adjust" && canWriteStock && (
        <form className="card" style={{ padding: 20, maxWidth: 520, display: "grid", gap: 12 }} onSubmit={handleAdjust}>
          <h3 style={{ margin: 0 }}>Manual Stock Adjustment</h3>
          <select className="select" value={adjustProductId} onChange={(e) => setAdjustProductId(e.target.value)}>
            {products.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} (Current: {p.stock_qty} {p.unit_type})
              </option>
            ))}
          </select>
          <input
            className="input"
            type="number"
            placeholder="Delta quantity (e.g. +10 or -2)"
            value={adjustDelta}
            onChange={(e) => setAdjustDelta(e.target.value)}
            required
          />
          <input
            className="input"
            placeholder="Reason / Note (e.g., Damaged, Restocked)"
            value={adjustNote}
            onChange={(e) => setAdjustNote(e.target.value)}
            required
            minLength={2}
          />
          <button className="btn btn-primary" type="submit">
            <RefreshCw size={15} /> Apply Adjustment
          </button>
        </form>
      )}

      {activeTab === "count" && (
        <div style={{ display: "grid", gap: 16 }}>
          {canWriteStock ? (
            <div className="card" style={{ padding: 18 }}>
              <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 14, flexWrap: "wrap" }}>
                <input
                  className="input"
                  style={{ maxWidth: 300 }}
                  value={countTitle}
                  onChange={(e) => setCountTitle(e.target.value)}
                  placeholder="Stock count session title"
                />
                <button className="btn btn-primary" onClick={handleCreateCount} disabled={products.length === 0}>
                  <ClipboardCheck size={15} /> Save Physical Count
                </button>
              </div>
              <table className="table">
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>System Qty</th>
                    <th>Counted Qty</th>
                    <th>Variance</th>
                  </tr>
                </thead>
                <tbody>
                  {products.map((p) => {
                    const counted = countedMap[p.id] ?? p.stock_qty;
                    const variance = counted - p.stock_qty;
                    return (
                      <tr key={p.id}>
                        <td style={{ fontWeight: 600 }}>{p.name}</td>
                        <td>{p.stock_qty}</td>
                        <td style={{ width: 130 }}>
                          <input
                            type="number"
                            min={0}
                            className="input"
                            value={counted}
                            onChange={(e) =>
                              setCountedMap((prev) => ({ ...prev, [p.id]: Math.max(0, Number(e.target.value) || 0) }))
                            }
                          />
                        </td>
                        <td>
                          <span className={`badge ${variance === 0 ? "badge-neutral" : variance > 0 ? "badge-success" : "badge-danger"}`}>
                            {variance > 0 ? `+${variance}` : variance}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="card" style={{ padding: 16, fontSize: 13, color: "var(--text-muted)" }}>
              Read-only access: product:write permission is required to record or reconcile physical stock counts.
            </div>
          )}

          <div className="card" style={{ padding: 18 }}>
            <h3 style={{ marginTop: 0 }}>Saved Stock Count Sessions</h3>
            {counts.length === 0 ? (
              <div style={{ color: "var(--text-muted)", fontSize: 13 }}>No stock counts recorded yet.</div>
            ) : (
              counts.map((sc) => (
                <div
                  key={sc.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "10px 0",
                    borderBottom: "1px solid var(--border)",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700 }}>{sc.title}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {new Date(sc.created_at).toLocaleString()} · Status: {sc.status}
                    </div>
                  </div>
                  {sc.status === "open" ? (
                    canWriteStock ? (
                      <button className="btn btn-primary" onClick={() => handleReconcile(sc.id)}>
                        <CheckCircle2 size={14} /> Reconcile Stock
                      </button>
                    ) : (
                      <span className="badge badge-neutral">Open</span>
                    )
                  ) : (
                    <span className="badge badge-success">Reconciled</span>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {activeTab === "history" && (
        <div style={{ display: "grid", gap: 16 }}>
          <div className="card" style={{ padding: 16, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <select
              aria-label="Filter by product"
              className="select"
              style={{ maxWidth: 260 }}
              value={filterProductId}
              onChange={(e) => setFilterProductId(e.target.value)}
            >
              <option value="">All Products</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by movement type"
              className="select"
              style={{ maxWidth: 200 }}
              value={filterType}
              onChange={(e) => setFilterType(e.target.value)}
            >
              <option value="">All Types</option>
              {MOVEMENT_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>

            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadMovements(0, false)}
              disabled={movementsLoading}
            >
              <RefreshCw size={14} /> Refresh
            </button>
          </div>

          <div className="card" style={{ padding: 18, overflowX: "auto" }}>
            {movementsLoading && movements.length === 0 ? (
              <div style={{ color: "var(--text-muted)", fontSize: 13 }}>Loading stock movements...</div>
            ) : movements.length === 0 ? (
              <div style={{ color: "var(--text-muted)", fontSize: 13 }}>No stock movements found.</div>
            ) : (
              <>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Date / Time</th>
                      <th>Product</th>
                      <th>Type</th>
                      <th>Change</th>
                      <th>Balance</th>
                      <th>By</th>
                      <th>Note / Ref</th>
                    </tr>
                  </thead>
                  <tbody>
                    {movements.map((m) => (
                      <tr key={m.id}>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--text-muted)" }}>
                          {new Date(m.created_at).toLocaleString()}
                        </td>
                        <td style={{ fontWeight: 600 }}>
                          {m.product_name ?? productNameMap[m.product_id] ?? m.product_id}
                        </td>
                        <td>
                          <span className={`badge ${movementTypeBadgeClass(m.movement_type)}`}>{m.movement_type}</span>
                        </td>
                        <td>
                          <span className={`badge ${m.delta_qty > 0 ? "badge-success" : "badge-danger"}`}>
                            {m.delta_qty > 0 ? `+${m.delta_qty}` : m.delta_qty}
                          </span>
                        </td>
                        <td style={{ fontWeight: 600 }}>{m.balance_after}</td>
                        <td style={{ fontSize: 13 }}>{m.actor_name || "System"}</td>
                        <td style={{ fontSize: 13 }}>
                          <div>{m.note || "—"}</div>
                          {m.reference_type && (
                            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{m.reference_type}</div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {hasMoreMovements && (
                  <div style={{ marginTop: 14, display: "flex", justifyContent: "center" }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => void loadMovements(movements.length, true)}
                      disabled={movementsLoading}
                    >
                      {movementsLoading ? "Loading..." : "Load More"}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
