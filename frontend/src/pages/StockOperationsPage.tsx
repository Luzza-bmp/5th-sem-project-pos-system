import { AlertTriangle, CheckCircle2, ClipboardCheck, PackageX, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { apiFetch, Product, StockCount } from "../api/client";
import { useAuth } from "../context/AuthContext";

export function StockOperationsPage() {
  const { activeStore } = useAuth();
  const [products, setProducts] = useState<Product[]>([]);
  const [counts, setCounts] = useState<StockCount[]>([]);
  const [tab, setTab] = useState<"alerts" | "adjust" | "count">("alerts");
  const [adjustProductId, setAdjustProductId] = useState("");
  const [adjustDelta, setAdjustDelta] = useState("0");
  const [adjustNote, setAdjustNote] = useState("");
  const [countTitle, setCountTitle] = useState("Monthly Physical Count");
  const [countedMap, setCountedMap] = useState<Record<string, number>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;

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

  if (!activeStore) return null;

  const outOfStock = products.filter((p) => p.stock_qty === 0);
  const lowStock = products.filter((p) => p.stock_qty > 0 && p.stock_qty <= p.low_stock_threshold);

  const handleAdjust = async (e: React.FormEvent) => {
    e.preventDefault();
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
      await loadData();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleCreateCount = async () => {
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
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/stores/${activeStore.store_id}/products/stock-counts/${countId}/reconcile`, {
        method: "POST",
      });
      setMessage("Stock count reconciled and inventory updated.");
      await loadData();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div>
        <h2 style={{ margin: 0 }}>Stock Operations</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Low-stock & out-of-stock indicators, manual stock adjustments, and physical stock counting.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${tab === "alerts" ? "active" : ""}`} onClick={() => setTab("alerts")}>
          Stock Indicators ({outOfStock.length + lowStock.length})
        </button>
        <button className={`tab-btn ${tab === "adjust" ? "active" : ""}`} onClick={() => setTab("adjust")}>
          Stock Adjustments
        </button>
        <button className={`tab-btn ${tab === "count" ? "active" : ""}`} onClick={() => setTab("count")}>
          Physical Stock Count
        </button>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}
      {message && <div className="badge badge-success">{message}</div>}

      {tab === "alerts" && (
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

      {tab === "adjust" && (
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

      {tab === "count" && (
        <div style={{ display: "grid", gap: 16 }}>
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
                    <button className="btn btn-primary" onClick={() => handleReconcile(sc.id)}>
                      <CheckCircle2 size={14} /> Reconcile Stock
                    </button>
                  ) : (
                    <span className="badge badge-success">Reconciled</span>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
