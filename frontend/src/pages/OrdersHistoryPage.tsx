import { useQueryClient } from "@tanstack/react-query";
import { Ban, Edit3, Printer, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { apiFetch, hasPermission, Invoice } from "../api/client";
import { useAuth } from "../context/AuthContext";

interface ParsedCustomItem {
  name: string;
  qty: number;
  line_total: number;
}

function parseCustomItems(raw: string | null | undefined): ParsedCustomItem[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null)
      .map((item) => {
        const qty = Number(item.qty);
        const lineTotal = Number(item.line_total);
        return {
          name: typeof item.name === "string" && item.name.trim() ? item.name : "Custom Item",
          qty: Number.isFinite(qty) && qty > 0 ? qty : 1,
          line_total: Number.isFinite(lineTotal) ? lineTotal : 0,
        };
      });
  } catch {
    return [];
  }
}

const ORDERS_PAGE_SIZE = 50;

export function OrdersHistoryPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const urlSearch = searchParams.get("q") ?? "";
  const loadSeqRef = useRef(0);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [searchQuery, setSearchQuery] = useState(urlSearch);
  const [filterStatus, setFilterStatus] = useState<string>("all");
  const [filterType, setFilterType] = useState<string>("all");

  useEffect(() => {
    setSearchQuery(urlSearch);
  }, [urlSearch, location.key]);
  const [editing, setEditing] = useState<Invoice | null>(null);
  const [editCustomer, setEditCustomer] = useState("");
  const [editDiscount, setEditDiscount] = useState("0");
  const [editNotes, setEditNotes] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [returning, setReturning] = useState<Invoice | null>(null);
  const [returnReason, setReturnReason] = useState("");
  const [returnError, setReturnError] = useState<string | null>(null);
  const [voidingTarget, setVoidingTarget] = useState<Invoice | null>(null);
  const [voidError, setVoidError] = useState<string | null>(null);
  const [receiptInvoice, setReceiptInvoice] = useState<Invoice | null>(null);
  const [isSavingEdit, setIsSavingEdit] = useState(false);
  const [isReturning, setIsReturning] = useState(false);
  const [voidingId, setVoidingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;

  const invalidateOrderQueries = useCallback(
    (targetStoreId: string) => {
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["analytics", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["products", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["stock-movements", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["invoices", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["accounting", targetStoreId] });
    },
    [queryClient]
  );

  useEffect(() => {
    loadSeqRef.current += 1;
    setInvoices([]);
    setIsLoading(false);
    setIsLoadingMore(false);
    setHasMore(false);
    setFilterStatus("all");
    setFilterType("all");
    setEditing(null);
    setEditError(null);
    setReturning(null);
    setReturnReason("");
    setReturnError(null);
    setVoidingTarget(null);
    setVoidError(null);
    setReceiptInvoice(null);
    setIsSavingEdit(false);
    setIsReturning(false);
    setVoidingId(null);
    setError(null);
  }, [storeId]);

  const loadOrders = useCallback(
    async (offset = 0, append = false, limit = ORDERS_PAGE_SIZE) => {
      if (!storeId) return;
      const seq = ++loadSeqRef.current;
      if (append) {
        setIsLoadingMore(true);
      } else {
        setIsLoading(true);
      }
      try {
        const data = await apiFetch<Invoice[]>(
          `/stores/${storeId}/invoices?limit=${limit}&offset=${offset}`
        );
        if (seq !== loadSeqRef.current) return;
        const rows = Array.isArray(data) ? data : [];
        setInvoices((prev) => {
          if (!append) return rows;
          const seen = new Set(prev.map((inv) => inv.id));
          return [...prev, ...rows.filter((inv) => !seen.has(inv.id))];
        });
        setHasMore(rows.length === limit);
      } catch (e) {
        if (seq !== loadSeqRef.current) return;
        setError((e as Error).message);
      } finally {
        if (seq === loadSeqRef.current) {
          setIsLoading(false);
          setIsLoadingMore(false);
        }
      }
    },
    [storeId]
  );

  useEffect(() => {
    void loadOrders(0, false);
  }, [loadOrders]);

  if (!activeStore) return null;

  const canManageOrders = hasPermission(activeStore, "orders:manage");

  const normalizedQuery = searchQuery.trim().toLowerCase();
  const filtered = invoices.filter((inv) => {
    if (filterStatus !== "all" && inv.status !== filterStatus) return false;
    if (filterType !== "all" && (inv.order_type || "sale") !== filterType) return false;
    if (normalizedQuery) {
      const matchesBill = inv.invoice_number.toLowerCase().includes(normalizedQuery);
      const matchesCustomer = (inv.customer_name || "").toLowerCase().includes(normalizedQuery);
      if (!matchesBill && !matchesCustomer) return false;
    }
    return true;
  });

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing || isSavingEdit) return;
    setEditError(null);
    const targetStoreId = activeStore.store_id;
    const isFinancialEditLocked =
      editing.status === "paid" || editing.status === "pending" || editing.status === "pending_payment";
    const patchBody: Record<string, unknown> = {
      customer_name: editCustomer.trim() || null,
      notes: editNotes.trim() || null,
    };
    if (!isFinancialEditLocked) {
      const trimmedDiscount = editDiscount.trim();
      const parsedDiscount = trimmedDiscount === "" ? 0 : Number(trimmedDiscount);
      if (!Number.isFinite(parsedDiscount) || parsedDiscount < 0) {
        setEditError("Discount must be a valid non-negative number.");
        return;
      }
      if (parsedDiscount > Number(editing.subtotal)) {
        setEditError("Discount cannot exceed subtotal.");
        return;
      }
      patchBody.discount = parsedDiscount;
    }
    setIsSavingEdit(true);
    try {
      await apiFetch(`/stores/${targetStoreId}/invoices/${editing.id}`, {
        method: "PATCH",
        body: JSON.stringify(patchBody),
      });
      invalidateOrderQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setEditing(null);
      setEditError(null);
      await loadOrders(0, false, Math.min(200, Math.max(ORDERS_PAGE_SIZE, invoices.length)));
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setEditError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsSavingEdit(false);
      }
    }
  };

  const handleConfirmVoid = async () => {
    if (!voidingTarget || voidingId !== null) return;
    setVoidError(null);
    setError(null);
    setVoidingId(voidingTarget.id);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/invoices/${voidingTarget.id}/void`, { method: "POST" });
      invalidateOrderQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setVoidingTarget(null);
      setVoidError(null);
      await loadOrders(0, false, Math.min(200, Math.max(ORDERS_PAGE_SIZE, invoices.length)));
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setVoidError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setVoidingId(null);
      }
    }
  };

  const handleReturn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!returning || isReturning) return;
    setReturnError(null);
    const trimmedReason = returnReason.trim();
    if (trimmedReason.length < 2) {
      setReturnError("Return reason must be at least 2 characters.");
      return;
    }
    setIsReturning(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/invoices/${returning.id}/return`, {
        method: "POST",
        body: JSON.stringify({ reason: trimmedReason }),
      });
      invalidateOrderQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setReturning(null);
      setReturnReason("");
      setReturnError(null);
      await loadOrders(0, false, Math.min(200, Math.max(ORDERS_PAGE_SIZE, invoices.length)));
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setReturnError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsReturning(false);
      }
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2 style={{ margin: 0 }}>Order History & Returns</h2>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Inspect sales & purchase orders, edit details, void orders, or process product returns.
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", maxWidth: "100%" }}>
          <input
            className="input"
            style={{ width: "auto", minWidth: 0, maxWidth: "100%", flex: "1 1 180px" }}
            placeholder="Search bill # or customer..."
            aria-label="Search orders"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <select className="select" style={{ width: "auto", maxWidth: "100%" }} value={filterType} onChange={(e) => setFilterType(e.target.value)}>
            <option value="all">All Types</option>
            <option value="sale">Sales</option>
            <option value="purchase">Purchases</option>
          </select>
          <select className="select" style={{ width: "auto", maxWidth: "100%" }} aria-label="Filter by status" value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}>
            <option value="all">All Statuses</option>
            <option value="paid">Paid</option>
            <option value="pending_payment">Pending Payment</option>
            <option value="draft">Draft</option>
            <option value="cancelled">Voided / Cancelled</option>
            <option value="refunded">Returned / Refunded</option>
          </select>
        </div>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}

      <div className="card" style={{ padding: 0 }}>
        <div className="table-wrap">
          <table className="table">
          <thead>
            <tr>
              <th>Bill #</th>
              <th>Type</th>
              <th>Party / Customer</th>
              <th>Payment</th>
              <th>Total</th>
              <th>Status</th>
              <th>Date</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && invoices.length === 0 ? (
              <tr>
                <td colSpan={8} style={{ textAlign: "center", color: "var(--text-muted)", padding: 24 }}>
                  Loading orders...
                </td>
              </tr>
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={8} style={{ textAlign: "center", color: "var(--text-muted)", padding: 24 }}>
                  No orders found.
                </td>
              </tr>
            ) : (
              filtered.map((inv) => (
                <tr key={inv.id}>
                  <td style={{ fontWeight: 700, whiteSpace: "nowrap" }}>{inv.invoice_number}</td>
                  <td>
                    <span className={`badge ${inv.order_type === "purchase" ? "badge-info" : "badge-neutral"}`}>
                      {(inv.order_type || "sale").toUpperCase()}
                    </span>
                  </td>
                  <td>{inv.customer_name || "Walk-in"}</td>
                  <td style={{ whiteSpace: "nowrap" }}>{(inv.payment_method || "cash").toUpperCase()}</td>
                  <td style={{ fontWeight: 700, whiteSpace: "nowrap" }}>
                    {activeStore.currency_code} {Number(inv.total).toFixed(2)}
                  </td>
                  <td>
                    <span
                      className={`badge ${
                        inv.status === "paid"
                          ? "badge-success"
                          : inv.status === "cancelled" || inv.status === "refunded"
                          ? "badge-danger"
                          : "badge-warning"
                      }`}
                    >
                      {inv.status}
                    </span>
                  </td>
                  <td style={{ fontSize: 12, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                    {new Date(inv.created_at).toLocaleString()}
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        className="btn btn-secondary"
                        style={{ padding: "5px 8px", fontSize: 12 }}
                        onClick={() => setReceiptInvoice(inv)}
                        title="View / Print Receipt"
                      >
                        <Printer size={13} />
                      </button>
                      {canManageOrders && inv.status !== "cancelled" && inv.status !== "refunded" && (
                        <>
                          <button
                            className="btn btn-secondary"
                            style={{ padding: "5px 8px", fontSize: 12 }}
                            onClick={() => {
                              setEditing(inv);
                              setEditError(null);
                              setEditCustomer(inv.customer_name || "");
                              setEditDiscount(String(inv.discount));
                              setEditNotes(inv.notes || "");
                            }}
                            title="Edit Order"
                          >
                            <Edit3 size={13} />
                          </button>
                          <button
                            className="btn btn-secondary"
                            style={{ padding: "5px 8px", fontSize: 12 }}
                            onClick={() => {
                              setVoidingTarget(inv);
                              setVoidError(null);
                            }}
                            disabled={voidingId !== null}
                            title="Void / Cancel Order"
                          >
                            <Ban size={13} />
                          </button>
                          {inv.status === "paid" && (
                            <button
                              className="btn btn-secondary"
                              style={{ padding: "5px 8px", fontSize: 12 }}
                              onClick={() => {
                                setReturning(inv);
                                setReturnError(null);
                              }}
                              title="Process Return"
                            >
                              <RotateCcw size={13} />
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
          </table>
        </div>
      </div>

      {hasMore && (
        <div style={{ display: "flex", justifyContent: "center" }}>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isLoadingMore}
            onClick={() => void loadOrders(invoices.length, true)}
          >
            {isLoadingMore ? "Loading..." : "Load More Orders"}
          </button>
        </div>
      )}

      {voidingTarget && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h3 style={{ marginTop: 0 }}>Void Order {voidingTarget.invoice_number}</h3>
            {voidError && (
              <div className="badge badge-danger" style={{ padding: "8px 12px", borderRadius: 10, marginBottom: 10, width: "100%" }}>
                {voidError}
              </div>
            )}
            <p style={{ fontSize: 13, color: "var(--text-muted)" }}>
              Voiding this order will cancel it and restore catalog stock quantities if it was already paid.
            </p>
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={voidingId !== null}
                onClick={() => {
                  setVoidingTarget(null);
                  setVoidError(null);
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={voidingId !== null}
                onClick={() => void handleConfirmVoid()}
              >
                {voidingId !== null ? "Voiding..." : "Confirm Void"}
              </button>
            </div>
          </div>
        </div>
      )}

      {editing && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={handleSaveEdit} noValidate>
            <h3 style={{ marginTop: 0 }}>Edit Order {editing.invoice_number}</h3>
            {editError && (
              <div className="badge badge-danger" style={{ padding: "8px 12px", borderRadius: 10, marginBottom: 10, width: "100%" }}>
                {editError}
              </div>
            )}
            <div style={{ display: "grid", gap: 10 }}>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Customer / Supplier Name
                <input
                  className="input"
                  placeholder="Customer / Supplier name"
                  value={editCustomer}
                  onChange={(e) => setEditCustomer(e.target.value)}
                />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Discount
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  placeholder="Discount"
                  disabled={editing.status === "paid" || editing.status === "pending" || editing.status === "pending_payment"}
                  value={editDiscount}
                  onChange={(e) => setEditDiscount(e.target.value)}
                />
                {(editing.status === "paid" || editing.status === "pending" || editing.status === "pending_payment") && (
                  <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    Discount is locked once payment is initiated or completed.
                  </span>
                )}
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Order Notes
                <textarea
                  className="input"
                  rows={3}
                  placeholder="Order notes"
                  value={editNotes}
                  onChange={(e) => setEditNotes(e.target.value)}
                />
              </label>
              <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setEditing(null);
                    setEditError(null);
                  }}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={isSavingEdit}>
                  {isSavingEdit ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {returning && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={handleReturn} noValidate>
            <h3 style={{ marginTop: 0 }}>Return Order {returning.invoice_number}</h3>
            {returnError && (
              <div className="badge badge-danger" style={{ padding: "8px 12px", borderRadius: 10, marginBottom: 10, width: "100%" }}>
                {returnError}
              </div>
            )}
            <p style={{ fontSize: 13, color: "var(--text-muted)" }}>
              Returning this order will restore catalog stock quantities and mark the order as refunded.
            </p>
            <textarea
              className="input"
              rows={3}
              required
              placeholder="Reason for product return..."
              value={returnReason}
              onChange={(e) => setReturnReason(e.target.value)}
              style={{ marginBottom: 12 }}
            />
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  setReturning(null);
                  setReturnError(null);
                }}
              >
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={isReturning}>
                {isReturning ? "Returning..." : "Confirm Return"}
              </button>
            </div>
          </form>
        </div>
      )}

      {receiptInvoice && (
        <div className="modal-backdrop receipt-print-modal">
          <div className="modal-card">
            <div style={{ textAlign: "center", borderBottom: "1px dashed var(--border)", paddingBottom: 12, marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>{activeStore.store_name}</h3>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Receipt #{receiptInvoice.invoice_number} · {new Date(receiptInvoice.created_at).toLocaleString()}
              </div>
            </div>
            <div style={{ display: "grid", gap: 6, fontSize: 13, marginBottom: 12 }}>
              {receiptInvoice.items.map((it) => (
                <div key={it.id} style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>
                    {it.product_name_snapshot} x {it.qty}
                  </span>
                  <span>
                    {activeStore.currency_code} {Number(it.line_total).toFixed(2)}
                  </span>
                </div>
              ))}
              {parseCustomItems(receiptInvoice.custom_items_json).map((ci, idx) => (
                <div key={idx} style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>
                    {ci.name} (Custom) x {ci.qty}
                  </span>
                  <span>
                    {activeStore.currency_code} {ci.line_total.toFixed(2)}
                  </span>
                </div>
              ))}
            </div>
            <div style={{ borderTop: "1px dashed var(--border)", paddingTop: 10, fontSize: 13, display: "grid", gap: 4 }}>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Subtotal</span>
                <span>{Number(receiptInvoice.subtotal).toFixed(2)}</span>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Discount</span>
                <span>-{Number(receiptInvoice.discount).toFixed(2)}</span>
              </div>
              {(Number(receiptInvoice.tax_rate ?? 0) > 0 || Number(receiptInvoice.tax_amount ?? 0) > 0) && (
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>
                    Tax ({Number(receiptInvoice.tax_rate ?? 0).toFixed(2)}%{receiptInvoice.is_tax_inclusive ? ", incl." : ""})
                  </span>
                  <span>{Number(receiptInvoice.tax_amount ?? 0).toFixed(2)}</span>
                </div>
              )}
              <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 800, fontSize: 15 }}>
                <span>Total</span>
                <span>
                  {activeStore.currency_code} {Number(receiptInvoice.total).toFixed(2)}
                </span>
              </div>
            </div>
            <div className="no-print" style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap", marginTop: 16 }}>
              <button className="btn btn-secondary" onClick={() => window.print()}>
                <Printer size={14} /> Print
              </button>
              <button className="btn btn-primary" onClick={() => setReceiptInvoice(null)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
