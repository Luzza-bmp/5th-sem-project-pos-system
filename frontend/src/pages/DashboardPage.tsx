import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, BarChart3, CreditCard, DollarSign, PackagePlus, ShoppingBag, Sparkles, TrendingUp } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { apiFetch, hasPermission } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { getOrderStatusBadgeClass } from "../utils/orderStatus";

interface StoreSummaryReport {
  store_name: string;
  currency_code: string;
  total_products: number;
  low_stock_count: number;
  paid_invoices_count: number;
  total_revenue: string | number;
  pending_restock_batches: number;
}

interface DailyAnalyticsReport {
  period: string;
  currency_code: string;
  kpis: {
    total_sales: number;
    total_tax?: number;
    paid_orders: number;
    average_order_value: number;
    inventory_value: number;
    low_stock_count: number;
    out_of_stock_count: number;
  };
  profit_breakdown: {
    gross_profit: number;
    net_profit: number;
  };
  payment_breakdown: Array<{ method: string; amount: number }>;
  low_stock_items: Array<{
    id: string;
    name: string;
    stock_qty: number;
    low_stock_threshold: number;
  }>;
  recent_orders: Array<{
    id: string;
    invoice_number: string;
    order_type: string;
    customer_name: string;
    status: string;
    payment_method: string;
    total: number;
    created_at: string;
  }>;
}

export function DashboardPage() {
  const { activeStore } = useAuth();
  const navigate = useNavigate();
  const storeId = activeStore?.store_id ?? "";

  const summaryQuery = useQuery({
    queryKey: ["summary", storeId],
    queryFn: () => apiFetch<StoreSummaryReport>(`/stores/${storeId}/reports/summary`),
    enabled: Boolean(storeId),
  });

  const analyticsQuery = useQuery({
    queryKey: ["analytics", storeId, "daily"],
    queryFn: () => apiFetch<DailyAnalyticsReport>(`/stores/${storeId}/reports/analytics?period=daily`),
    enabled: Boolean(storeId),
  });

  if (!activeStore) return null;

  const currency = activeStore.currency_code;
  const canWriteStock = hasPermission(activeStore, "product:write");
  const canWriteAccounting = hasPermission(activeStore, "accounting:write");
  const canUseAiRestock = hasPermission(activeStore, "ai:propose");

  const isLoading = summaryQuery.isLoading || analyticsQuery.isLoading;
  const error = summaryQuery.error || analyticsQuery.error;
  const summary = summaryQuery.data;
  const analytics = analyticsQuery.data;

  const totalPaymentAmount =
    analytics?.payment_breakdown.reduce((acc, item) => acc + item.amount, 0) ?? 0;
  const recentOrders = analytics?.recent_orders ?? [];
  const visibleRecentOrders = recentOrders.slice(0, 8);

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0 }}>Dashboard</h2>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            {activeStore.store_name} · Today&apos;s operational overview
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <button className="btn btn-primary" onClick={() => navigate("/")}>
            <ShoppingBag size={15} /> New Sale (POS)
          </button>
          {canWriteStock && (
            <button className="btn btn-secondary" onClick={() => navigate("/stock")}>
              <PackagePlus size={15} /> Receive Stock
            </button>
          )}
          {canWriteAccounting && (
            <button className="btn btn-secondary" onClick={() => navigate("/accounting")}>
              <DollarSign size={15} /> Record Expense
            </button>
          )}
          <button className="btn btn-secondary" onClick={() => navigate("/reports")}>
            <BarChart3 size={15} /> Full Reports
          </button>
        </div>
      </div>

      {error ? (
        <div className="card" style={{ padding: 18, color: "var(--danger)", borderColor: "var(--danger)" }}>
          Failed to load dashboard data: {(error as Error).message}
        </div>
      ) : isLoading || !summary || !analytics ? (
        <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
          Loading dashboard...
        </div>
      ) : (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(185px, 100%), 1fr))", gap: 12 }}>
            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Today&apos;s Sales</div>
              <div style={{ fontSize: 22, fontWeight: 800, color: "var(--primary)" }}>
                {currency} {analytics.kpis.total_sales.toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                {analytics.kpis.paid_orders} paid orders today · Tax: {currency}{" "}
                {(analytics.kpis.total_tax ?? 0).toFixed(2)}
              </div>
            </div>

            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Today&apos;s Net Profit</div>
              <div
                style={{
                  fontSize: 22,
                  fontWeight: 800,
                  color: analytics.profit_breakdown.net_profit >= 0 ? "var(--success)" : "var(--danger)",
                }}
              >
                {currency} {analytics.profit_breakdown.net_profit.toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                Gross: {currency} {analytics.profit_breakdown.gross_profit.toFixed(2)}
              </div>
            </div>

            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>All-Time Revenue</div>
              <div style={{ fontSize: 22, fontWeight: 800 }}>
                {currency} {Number(summary.total_revenue).toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                {summary.paid_invoices_count} paid sales · {summary.total_products} active products
              </div>
            </div>

            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Stock &amp; Restock Alerts</div>
              <div style={{ fontSize: 22, fontWeight: 800, color: summary.low_stock_count > 0 ? "var(--danger)" : "var(--text)" }}>
                {summary.low_stock_count} Low Stock
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)", display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span>
                  {analytics.kpis.out_of_stock_count} out of stock · {summary.pending_restock_batches} pending restock
                </span>
                {canUseAiRestock && summary.pending_restock_batches > 0 && (
                  <button
                    className="btn btn-secondary"
                    style={{ padding: "2px 8px", fontSize: 11 }}
                    onClick={() => navigate("/ai-restock")}
                  >
                    Review
                  </button>
                )}
              </div>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(300px, 100%), 1fr))", gap: 16 }}>
            <div className="card" style={{ padding: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", marginBottom: 14, gap: 8 }}>
                <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
                  <AlertTriangle size={17} /> Low Stock Alerts
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {canWriteStock && (
                    <button className="btn btn-secondary" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => navigate("/stock")}>
                      Manage Stock
                    </button>
                  )}
                  {canUseAiRestock && (
                    <button className="btn btn-secondary" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => navigate("/ai-restock")}>
                      <Sparkles size={13} /> AI Restock
                    </button>
                  )}
                </div>
              </div>
              {analytics.low_stock_items.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-muted)" }}>All products are sufficiently stocked.</div>
              ) : (
                <div style={{ display: "grid", gap: 8 }}>
                  {analytics.low_stock_items.slice(0, 8).map((item) => (
                    <div
                      key={item.id}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--surface-subtle)",
                        fontSize: 13,
                      }}
                    >
                      <div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                        <div style={{ fontWeight: 600 }}>{item.name}</div>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {item.stock_qty} left (min {item.low_stock_threshold})
                        </div>
                      </div>
                      <span className={`badge ${item.stock_qty === 0 ? "badge-danger" : "badge-neutral"}`} style={{ flexShrink: 0 }}>
                        {item.stock_qty === 0 ? "Out of stock" : "Low"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="card" style={{ padding: 18 }}>
              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                <CreditCard size={17} /> Today&apos;s Payment Breakdown
              </div>
              {analytics.payment_breakdown.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-muted)" }}>No paid sales recorded today.</div>
              ) : (
                <div style={{ display: "grid", gap: 12 }}>
                  {analytics.payment_breakdown.map((pm) => {
                    const pct = totalPaymentAmount > 0 ? Math.round((pm.amount / totalPaymentAmount) * 100) : 0;
                    return (
                      <div key={pm.method} style={{ display: "grid", gap: 5 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
                          <span style={{ fontWeight: 600 }}>{pm.method.toUpperCase()}</span>
                          <span>
                            <strong>{currency} {pm.amount.toFixed(2)}</strong>{" "}
                            <span style={{ color: "var(--text-muted)", fontSize: 12 }}>({pct}%)</span>
                          </span>
                        </div>
                        <div style={{ height: 8, borderRadius: 999, background: "var(--surface-subtle)", overflow: "hidden" }}>
                          <div
                            style={{
                              width: `${Math.max(4, pct)}%`,
                              height: "100%",
                              background: "var(--primary)",
                              borderRadius: 999,
                            }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          <div className="card" style={{ padding: 0 }}>
            <div
              style={{
                padding: "14px 18px",
                fontWeight: 700,
                borderBottom: "1px solid var(--border)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 8,
              }}
            >
              <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <TrendingUp size={17} /> Today&apos;s Recent Orders (
                {recentOrders.length > 8
                  ? `Showing ${visibleRecentOrders.length} of ${recentOrders.length}`
                  : visibleRecentOrders.length}
                )
              </span>
              <button className="btn btn-secondary" style={{ padding: "5px 10px", fontSize: 12 }} onClick={() => navigate("/orders")}>
                View All Orders <ArrowRight size={13} />
              </button>
            </div>
            {recentOrders.length === 0 ? (
              <div style={{ padding: 18, fontSize: 13, color: "var(--text-muted)" }}>No orders recorded today.</div>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Bill #</th>
                      <th>Type</th>
                      <th>Customer</th>
                      <th>Payment</th>
                      <th>Status</th>
                      <th>Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleRecentOrders.map((o) => (
                      <tr key={o.id}>
                        <td style={{ fontWeight: 700, whiteSpace: "nowrap" }}>{o.invoice_number}</td>
                        <td>{o.order_type.toUpperCase()}</td>
                        <td>{o.customer_name}</td>
                        <td>{o.payment_method.toUpperCase()}</td>
                        <td>
                          <span className={`badge ${getOrderStatusBadgeClass(o.status)}`}>{o.status}</span>
                        </td>
                        <td style={{ fontWeight: 700, whiteSpace: "nowrap" }}>
                          {currency} {o.total.toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
