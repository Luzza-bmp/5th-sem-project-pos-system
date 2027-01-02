import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ClipboardCheck, History, PackageX, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, hasPermission, Product, StockCount, StockMovement } from "../api/client";
import { SearchableProductPicker } from "../components/SearchableProductPicker";
import { useAuth } from "../context/AuthContext";
import { useDebouncedValue } from "../utils/useDebouncedValue";

const MOVEMENT_PAGE_SIZE = 50;
const STOCK_PAGE_SIZE = 50;
const PG_INT32_MAX = 2_147_483_647;
const MOVEMENT_TYPES = ["restock", "sale", "purchase", "adjustment", "return", "damage"] as const;

interface StockCountItemSnapshot {
  product_id: string;
  product_name?: string;
  system_qty: number;
  counted_qty: number;
  variance: number;
}

function parseNonNegativeInteger(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed || !/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  if (!Number.isSafeInteger(parsed) || parsed < 0 || parsed > PG_INT32_MAX) return null;
  return parsed;
}

function parseStockCountItems(itemsJson: string): StockCountItemSnapshot[] {
  try {
    const parsed: unknown = JSON.parse(itemsJson || "[]");
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (entry): entry is Record<string, unknown> =>
          Boolean(entry && typeof entry === "object" && "product_id" in entry)
      )
      .map((entry) => {
        const systemQty = Number(entry.system_qty ?? 0);
        const countedQty = Number(entry.counted_qty ?? 0);
        const variance =
          typeof entry.variance === "number" && Number.isFinite(entry.variance)
            ? entry.variance
            : countedQty - systemQty;
        return {
          product_id: String(entry.product_id),
          product_name: typeof entry.product_name === "string" ? entry.product_name : undefined,
          system_qty: Number.isFinite(systemQty) ? systemQty : 0,
          counted_qty: Number.isFinite(countedQty) ? countedQty : 0,
          variance: Number.isFinite(variance) ? variance : 0,
        };
      });
  } catch {
    return [];
  }
}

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
  const queryClient = useQueryClient();
  const loadDataSeqRef = useRef(0);
  const countSeqRef = useRef(0);
  const movementsSeqRef = useRef(0);
  const [outOfStock, setOutOfStock] = useState<Product[]>([]);
  const [hasMoreOut, setHasMoreOut] = useState(false);
  const [loadingMoreOut, setLoadingMoreOut] = useState(false);
  const [lowStock, setLowStock] = useState<Product[]>([]);
  const [hasMoreLow, setHasMoreLow] = useState(false);
  const [loadingMoreLow, setLoadingMoreLow] = useState(false);
  const [countProducts, setCountProducts] = useState<Product[]>([]);
  const [hasMoreCountProducts, setHasMoreCountProducts] = useState(false);
  const [countProductsLoading, setCountProductsLoading] = useState(false);
  const [countSearch, setCountSearch] = useState("");
  const debouncedCountSearch = useDebouncedValue(countSearch, 250);
  const [counts, setCounts] = useState<StockCount[]>([]);
  const [tab, setTab] = useState<"alerts" | "adjust" | "count" | "history">("alerts");
  const [adjustProductId, setAdjustProductId] = useState("");
  const [adjustProduct, setAdjustProduct] = useState<Product | null>(null);
  const [adjustDelta, setAdjustDelta] = useState("0");
  const [adjustNote, setAdjustNote] = useState("");
  const [countTitle, setCountTitle] = useState("Monthly Physical Count");
  const [countedMap, setCountedMap] = useState<Record<string, string>>({});
  const [expandedCounts, setExpandedCounts] = useState<Record<string, boolean>>({});
  const [movements, setMovements] = useState<StockMovement[]>([]);
  const [movementsLoading, setMovementsLoading] = useState(false);
  const [hasMoreMovements, setHasMoreMovements] = useState(false);
  const [filterProductId, setFilterProductId] = useState("");
  const [filterProduct, setFilterProduct] = useState<Product | null>(null);
  const [filterType, setFilterType] = useState("");
  const [isAdjusting, setIsAdjusting] = useState(false);
  const [isSavingCount, setIsSavingCount] = useState(false);
  const [reconcilingId, setReconcilingId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;

  const invalidateStockQueries = useCallback(
    (targetStoreId: string) => {
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["analytics", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["products", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["stock-movements", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["notifications", targetStoreId] });
    },
    [queryClient]
  );

  useEffect(() => {
    loadDataSeqRef.current += 1;
    countSeqRef.current += 1;
    movementsSeqRef.current += 1;
    setOutOfStock([]);
    setHasMoreOut(false);
    setLoadingMoreOut(false);
    setLowStock([]);
    setHasMoreLow(false);
    setLoadingMoreLow(false);
    setCountProducts([]);
    setHasMoreCountProducts(false);
    setCountProductsLoading(false);
    setCountSearch("");
    setCounts([]);
    setMovements([]);
    setHasMoreMovements(false);
    setAdjustProductId("");
    setAdjustProduct(null);
    setAdjustDelta("0");
    setAdjustNote("");
    setCountedMap({});
    setExpandedCounts({});
    setFilterProductId("");
    setFilterProduct(null);
    setFilterType("");
    setIsAdjusting(false);
    setIsSavingCount(false);
    setReconcilingId(null);
    setMessage(null);
    setError(null);
  }, [storeId]);

  const productNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    [...outOfStock, ...lowStock, ...countProducts].forEach((p) => {
      map[p.id] = p.name;
    });
    return map;
  }, [outOfStock, lowStock, countProducts]);

  const loadAlertProducts = useCallback(
    async (kind: "out" | "low", offset: number, append: boolean) => {
      if (!storeId) return;
      if (kind === "out" && loadingMoreOut) return;
      if (kind === "low" && loadingMoreLow) return;
      const seq = loadDataSeqRef.current;
      setError(null);
      if (kind === "out") setLoadingMoreOut(true);
      else setLoadingMoreLow(true);
      try {
        const rows = await apiFetch<Product[]>(
          `/stores/${storeId}/products?stock_status=${kind}&limit=${STOCK_PAGE_SIZE}&offset=${offset}`
        );
        if (seq !== loadDataSeqRef.current) return;
        const list = Array.isArray(rows) ? rows : [];
        if (kind === "out") {
          setOutOfStock((prev) => {
            if (!append) return list;
            const seen = new Set(prev.map((p) => p.id));
            return [...prev, ...list.filter((p) => !seen.has(p.id))];
          });
          setHasMoreOut(list.length === STOCK_PAGE_SIZE);
        } else {
          setLowStock((prev) => {
            if (!append) return list;
            const seen = new Set(prev.map((p) => p.id));
            return [...prev, ...list.filter((p) => !seen.has(p.id))];
          });
          setHasMoreLow(list.length === STOCK_PAGE_SIZE);
        }
      } catch (e) {
        if (seq !== loadDataSeqRef.current) return;
        setError((e as Error).message);
      } finally {
        if (seq === loadDataSeqRef.current) {
          if (kind === "out") setLoadingMoreOut(false);
          else setLoadingMoreLow(false);
        }
      }
    },
    [storeId, loadingMoreOut, loadingMoreLow]
  );

  const loadData = useCallback(async () => {
    if (!storeId) return;
    const seq = ++loadDataSeqRef.current;
    setError(null);
    try {
      const [outRows, lowRows, sc] = await Promise.all([
        apiFetch<Product[]>(`/stores/${storeId}/products?stock_status=out&limit=${STOCK_PAGE_SIZE}&offset=0`),
        apiFetch<Product[]>(`/stores/${storeId}/products?stock_status=low&limit=${STOCK_PAGE_SIZE}&offset=0`),
        apiFetch<StockCount[]>(`/stores/${storeId}/products/stock-counts`),
      ]);
      if (seq !== loadDataSeqRef.current) return;
      const outList = Array.isArray(outRows) ? outRows : [];
      const lowList = Array.isArray(lowRows) ? lowRows : [];
      setOutOfStock(outList);
      setHasMoreOut(outList.length === STOCK_PAGE_SIZE);
      setLowStock(lowList);
      setHasMoreLow(lowList.length === STOCK_PAGE_SIZE);
      setCounts(Array.isArray(sc) ? sc : []);
    } catch (e) {
      if (seq !== loadDataSeqRef.current) return;
      setError((e as Error).message);
    }
  }, [storeId]);

  const loadCountProducts = useCallback(
    async (offset = 0, append = false, resetMap = false) => {
      if (!storeId) return;
      const seq = ++countSeqRef.current;
      setError(null);
      setCountProductsLoading(true);
      try {
        const params = new URLSearchParams({
          limit: String(STOCK_PAGE_SIZE),
          offset: String(offset),
        });
        const trimmed = debouncedCountSearch.trim();
        if (trimmed) params.set("q", trimmed);
        const rows = await apiFetch<Product[]>(`/stores/${storeId}/products?${params.toString()}`);
        if (seq !== countSeqRef.current) return;
        const list = Array.isArray(rows) ? rows : [];
        setCountProducts((prev) => {
          if (!append) return list;
          const seen = new Set(prev.map((p) => p.id));
          return [...prev, ...list.filter((p) => !seen.has(p.id))];
        });
        setHasMoreCountProducts(list.length === STOCK_PAGE_SIZE);
        setCountedMap((prev) => {
          const next = resetMap ? {} : { ...prev };
          list.forEach((p) => {
            if (next[p.id] === undefined) {
              next[p.id] = String(p.stock_qty);
            }
          });
          return next;
        });
      } catch (e) {
        if (seq !== countSeqRef.current) return;
        setError((e as Error).message);
      } finally {
        if (seq === countSeqRef.current) {
          setCountProductsLoading(false);
        }
      }
    },
    [storeId, debouncedCountSearch]
  );

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    void loadCountProducts(0, false);
  }, [loadCountProducts]);

  const loadMovements = useCallback(
    async (offset: number, append: boolean) => {
      if (!storeId) return;
      const seq = ++movementsSeqRef.current;
      setError(null);
      setMovementsLoading(true);
      try {
        const params = new URLSearchParams({
          limit: String(MOVEMENT_PAGE_SIZE),
          offset: String(offset),
        });
        if (filterProductId) params.set("product_id", filterProductId);
        if (filterType) params.set("movement_type", filterType);

        const rows = await apiFetch<StockMovement[]>(`/stores/${storeId}/products/movements?${params.toString()}`);
        if (seq !== movementsSeqRef.current) return;
        setMovements((prev) => (append ? [...prev, ...rows] : rows));
        setHasMoreMovements(rows.length === MOVEMENT_PAGE_SIZE);
      } catch (e) {
        if (seq !== movementsSeqRef.current) return;
        setError((e as Error).message);
      } finally {
        if (seq === movementsSeqRef.current) {
          setMovementsLoading(false);
        }
      }
    },
    [storeId, filterProductId, filterType]
  );

  useEffect(() => {
    void loadMovements(0, false);
  }, [loadMovements]);

  const countItemIds = useMemo(() => {
    const ids = new Set<string>(Object.keys(countedMap));
    countProducts.forEach((p) => ids.add(p.id));
    return Array.from(ids);
  }, [countedMap, countProducts]);

  if (!activeStore) return null;

  const canWriteStock = hasPermission(activeStore, "product:write");
  const activeTab = !canWriteStock && tab === "adjust" ? "alerts" : tab;
  const parsedAdjustDelta = Number(adjustDelta);
  const isValidAdjustDelta =
    adjustDelta.trim() !== "" && Number.isInteger(parsedAdjustDelta) && parsedAdjustDelta !== 0;

  const handleAdjust = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteStock || isAdjusting) return;
    if (!adjustProductId) {
      setError("Please select a product to adjust.");
      setMessage(null);
      return;
    }
    if (!isValidAdjustDelta) {
      setError("Adjustment quantity must be a non-zero whole number.");
      setMessage(null);
      return;
    }
    if (adjustNote.trim().length < 2) {
      setError("Please enter a reason/note (at least 2 characters).");
      setMessage(null);
      return;
    }
    setError(null);
    setMessage(null);
    setIsAdjusting(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/products/${adjustProductId}/adjust-stock`, {
        method: "POST",
        body: JSON.stringify({ delta_qty: parsedAdjustDelta, note: adjustNote.trim() }),
      });
      invalidateStockQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setMessage("Stock adjusted successfully.");
      setAdjustDelta("0");
      setAdjustNote("");
      await Promise.all([loadData(), loadCountProducts(0, false, true), loadMovements(0, false)]);
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsAdjusting(false);
      }
    }
  };

  const handleCreateCount = async () => {
    if (!canWriteStock || isSavingCount || countItemIds.length === 0) return;
    const trimmedTitle = countTitle.trim();
    if (trimmedTitle.length < 2) {
      setError("Stock count title must be at least 2 characters.");
      setMessage(null);
      return;
    }
    const productById = new Map(countProducts.map((p) => [p.id, p]));
    const items: Array<{ product_id: string; counted_qty: number }> = [];
    for (const pid of countItemIds) {
      const raw = countedMap[pid] ?? String(productById.get(pid)?.stock_qty ?? 0);
      const parsedQty = parseNonNegativeInteger(raw);
      if (parsedQty === null) {
        setError("Counted quantities must be non-negative whole numbers.");
        setMessage(null);
        return;
      }
      items.push({ product_id: pid, counted_qty: parsedQty });
    }
    setError(null);
    setMessage(null);
    setIsSavingCount(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/products/stock-counts`, {
        method: "POST",
        body: JSON.stringify({ title: trimmedTitle, items }),
      });
      if (activeStoreIdRef.current !== targetStoreId) return;
      setMessage("Physical stock count saved.");
      await Promise.all([loadData(), loadCountProducts(0, false, true)]);
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsSavingCount(false);
      }
    }
  };

  const handleReconcile = async (countId: string) => {
    if (!canWriteStock || reconcilingId !== null) return;
    setError(null);
    setMessage(null);
    setReconcilingId(countId);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/products/stock-counts/${countId}/reconcile`, {
        method: "POST",
      });
      invalidateStockQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setMessage("Stock count reconciled and inventory updated.");
      await Promise.all([loadData(), loadCountProducts(0, false, true), loadMovements(0, false)]);
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setReconcilingId(null);
      }
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
      <div>
        <h2 style={{ margin: 0 }}>Stock Operations</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Low-stock & out-of-stock indicators, manual stock adjustments, physical stock counting, and movement history.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${activeTab === "alerts" ? "active" : ""}`} onClick={() => setTab("alerts")}>
          Stock Indicators ({outOfStock.length + lowStock.length}{(hasMoreOut || hasMoreLow) ? "+" : ""})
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
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(280px, 100%), 1fr))", gap: 16 }}>
          <div className="card" style={{ padding: 18 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, color: "var(--danger)", marginBottom: 12 }}>
              <PackageX size={18} /> Out of Stock ({outOfStock.length}{hasMoreOut ? "+" : ""})
            </div>
            {outOfStock.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>No out-of-stock items.</div>
            ) : (
              <>
                {outOfStock.map((p) => (
                  <div key={p.id} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid var(--border)" }}>
                    <span>{p.name}</span>
                    <span className="badge badge-danger">0 {p.unit_type}</span>
                  </div>
                ))}
                {hasMoreOut && (
                  <div style={{ marginTop: 10, display: "flex", justifyContent: "center" }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={loadingMoreOut}
                      onClick={() => void loadAlertProducts("out", outOfStock.length, true)}
                    >
                      {loadingMoreOut ? "Loading..." : "Load More"}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="card" style={{ padding: 18 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, color: "#b45309", marginBottom: 12 }}>
              <AlertTriangle size={18} /> Low Stock ({lowStock.length}{hasMoreLow ? "+" : ""})
            </div>
            {lowStock.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>All stocked items are healthy.</div>
            ) : (
              <>
                {lowStock.map((p) => (
                  <div key={p.id} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid var(--border)" }}>
                    <span>{p.name}</span>
                    <span className="badge badge-warning">
                      {p.stock_qty} / {p.low_stock_threshold} {p.unit_type}
                    </span>
                  </div>
                ))}
                {hasMoreLow && (
                  <div style={{ marginTop: 10, display: "flex", justifyContent: "center" }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={loadingMoreLow}
                      onClick={() => void loadAlertProducts("low", lowStock.length, true)}
                    >
                      {loadingMoreLow ? "Loading..." : "Load More"}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {activeTab === "adjust" && canWriteStock && (
        <form className="card" style={{ padding: 20, maxWidth: 520, display: "grid", gap: 12 }} onSubmit={handleAdjust}>
          <h3 style={{ margin: 0 }}>Manual Stock Adjustment</h3>
          <SearchableProductPicker
            storeId={activeStore.store_id}
            value={adjustProductId}
            selectedProduct={adjustProduct}
            onChange={(productId, product) => {
              setAdjustProductId(productId);
              setAdjustProduct(product);
            }}
            placeholder="Search product to adjust..."
            ariaLabel="Product to adjust"
          />
          <input
            className="input"
            type="number"
            step={1}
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
          <button
            className="btn btn-primary"
            type="submit"
            disabled={isAdjusting || !adjustProductId || !isValidAdjustDelta}
          >
            <RefreshCw size={15} /> {isAdjusting ? "Applying..." : "Apply Adjustment"}
          </button>
        </form>
      )}

      {activeTab === "count" && (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
          {canWriteStock ? (
            <div className="card" style={{ padding: 18, minWidth: 0 }}>
              <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 14, flexWrap: "wrap" }}>
                <input
                  className="input"
                  style={{ flex: "1 1 200px", maxWidth: 300, width: "100%" }}
                  value={countTitle}
                  onChange={(e) => setCountTitle(e.target.value)}
                  placeholder="Stock count session title"
                />
                <input
                  className="input"
                  style={{ flex: "1 1 180px", maxWidth: 260, width: "100%" }}
                  aria-label="Search products for stock count"
                  value={countSearch}
                  onChange={(e) => setCountSearch(e.target.value)}
                  placeholder="Search products to count..."
                />
                <button className="btn btn-primary" onClick={handleCreateCount} disabled={countItemIds.length === 0 || isSavingCount}>
                  <ClipboardCheck size={15} /> {isSavingCount ? "Saving..." : `Save Physical Count (${countItemIds.length})`}
                </button>
              </div>
              <div className="table-wrap">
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
                    {countProductsLoading && countProducts.length === 0 ? (
                      <tr>
                        <td colSpan={4} style={{ textAlign: "center", padding: 20, color: "var(--text-muted)" }}>
                          Loading products...
                        </td>
                      </tr>
                    ) : countProducts.length === 0 ? (
                      <tr>
                        <td colSpan={4} style={{ textAlign: "center", padding: 20, color: "var(--text-muted)" }}>
                          {countSearch.trim() ? "No matching products found." : "No products available."}
                        </td>
                      </tr>
                    ) : (
                      countProducts.map((p) => {
                        const rawCounted = countedMap[p.id] ?? String(p.stock_qty);
                        const parsedCounted = parseNonNegativeInteger(rawCounted);
                        const variance = parsedCounted !== null ? parsedCounted - p.stock_qty : null;
                        return (
                          <tr key={p.id}>
                            <td style={{ fontWeight: 600 }}>{p.name}</td>
                            <td>{p.stock_qty}</td>
                            <td style={{ width: 130 }}>
                              <input
                                type="number"
                                min={0}
                                step={1}
                                aria-label={`Counted quantity for ${p.name}`}
                                aria-invalid={parsedCounted === null ? "true" : undefined}
                                className="input"
                                value={rawCounted}
                                onChange={(e) =>
                                  setCountedMap((prev) => ({ ...prev, [p.id]: e.target.value }))
                                }
                              />
                            </td>
                            <td>
                              {variance === null ? (
                                <span className="badge badge-danger">Invalid</span>
                              ) : (
                                <span className={`badge ${variance === 0 ? "badge-neutral" : variance > 0 ? "badge-success" : "badge-danger"}`}>
                                  {variance > 0 ? `+${variance}` : variance}
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
              {hasMoreCountProducts && (
                <div style={{ marginTop: 12, display: "flex", justifyContent: "center" }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={countProductsLoading}
                    onClick={() => void loadCountProducts(countProducts.length, true)}
                  >
                    {countProductsLoading ? "Loading..." : "Load More Products"}
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="card" style={{ padding: 16, fontSize: 13, color: "var(--text-muted)" }}>
              Read-only access: product:write permission is required to record or reconcile physical stock counts.
            </div>
          )}

          <div className="card" style={{ padding: 18, minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>Saved Stock Count Sessions</h3>
            {counts.length === 0 ? (
              <div style={{ color: "var(--text-muted)", fontSize: 13 }}>No stock counts recorded yet.</div>
            ) : (
              counts.map((sc) => {
                const items = parseStockCountItems(sc.items_json);
                const changedCount = items.filter((item) => item.variance !== 0).length;
                const isExpanded = expandedCounts[sc.id] ?? sc.status === "open";
                return (
                  <div
                    key={sc.id}
                    style={{
                      display: "grid",
                      gap: 10,
                      padding: "12px 0",
                      borderBottom: "1px solid var(--border)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        flexWrap: "wrap",
                        gap: 10,
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 700 }}>{sc.title}</div>
                        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                          {new Date(sc.created_at).toLocaleString()} · Status: {sc.status} · {items.length} items ·{" "}
                          {changedCount > 0 ? `${changedCount} with variance` : "All matched"}
                        </div>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        {items.length > 0 && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            style={{ fontSize: 12, padding: "6px 10px" }}
                            onClick={() =>
                              setExpandedCounts((prev) => ({
                                ...prev,
                                [sc.id]: !isExpanded,
                              }))
                            }
                          >
                            {isExpanded ? "Hide Variances" : "Preview Variances"}
                          </button>
                        )}
                        {sc.status === "open" ? (
                          canWriteStock ? (
                            <button className="btn btn-primary" onClick={() => handleReconcile(sc.id)} disabled={reconcilingId !== null}>
                              <CheckCircle2 size={14} /> {reconcilingId === sc.id ? "Reconciling..." : "Reconcile Stock"}
                            </button>
                          ) : (
                            <span className="badge badge-neutral">Open</span>
                          )
                        ) : (
                          <span className="badge badge-success">Reconciled</span>
                        )}
                      </div>
                    </div>
                    {isExpanded && items.length > 0 && (
                      <div style={{ display: "grid", gap: 6 }}>
                        <div className="table-wrap">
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
                              {items.map((item) => (
                                <tr key={`${sc.id}-${item.product_id}`}>
                                  <td style={{ fontWeight: 600 }}>
                                    {item.product_name ?? productNameMap[item.product_id] ?? item.product_id}
                                  </td>
                                  <td>{item.system_qty}</td>
                                  <td>{item.counted_qty}</td>
                                  <td>
                                    <span
                                      className={`badge ${
                                        item.variance === 0
                                          ? "badge-neutral"
                                          : item.variance > 0
                                            ? "badge-success"
                                            : "badge-danger"
                                      }`}
                                    >
                                      {item.variance > 0 ? `+${item.variance}` : item.variance}
                                    </span>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          System Qty reflects stock at count time; reconciling adjusts from current stock to Counted Qty.
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {activeTab === "history" && (
        <div style={{ display: "grid", gap: 16 }}>
          <div className="card" style={{ padding: 16, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <SearchableProductPicker
              storeId={activeStore.store_id}
              value={filterProductId}
              selectedProduct={filterProduct}
              onChange={(productId, product) => {
                setFilterProductId(productId);
                setFilterProduct(product);
              }}
              allowAll
              allLabel="All Products"
              placeholder="Filter by product..."
              ariaLabel="Filter by product"
              style={{ flex: "1 1 220px", maxWidth: 280 }}
            />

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
                <div className="table-wrap">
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
                </div>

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
