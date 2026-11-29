import { useQuery } from "@tanstack/react-query";
import { apiFetch, Invoice, StoreReportSummary } from "../api/client";
import { useAuth } from "../context/AuthContext";

export function InvoicesReportsPage() {
  const { activeStore } = useAuth();
  const storeId = activeStore?.store_id ?? "";

  const { data: summary } = useQuery({
    queryKey: ["summary", storeId],
    queryFn: () => apiFetch<StoreReportSummary>(`/stores/${storeId}/reports/summary`),
    enabled: Boolean(storeId),
  });

  const { data: invoices = [] } = useQuery({
    queryKey: ["invoices", storeId],
    queryFn: () => apiFetch<Invoice[]>(`/stores/${storeId}/invoices?limit=50`),
    enabled: Boolean(storeId),
  });

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14 }}>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 600 }}>TOTAL REVENUE</div>
          <div style={{ fontSize: 24, fontWeight: 800, marginTop: 6, color: "var(--success)" }}>
            {activeStore?.currency_code} {summary?.total_revenue ?? "0.00"}
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 600 }}>PAID INVOICES</div>
          <div style={{ fontSize: 24, fontWeight: 800, marginTop: 6 }}>{summary?.paid_invoices_count ?? 0}</div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 600 }}>LOW STOCK ALERTS</div>
          <div style={{ fontSize: 24, fontWeight: 800, marginTop: 6, color: "var(--primary)" }}>
            {summary?.low_stock_count ?? 0}
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 600 }}>PENDING AI BATCHES</div>
          <div style={{ fontSize: 24, fontWeight: 800, marginTop: 6 }}>{summary?.pending_restock_batches ?? 0}</div>
        </div>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <h3 style={{ margin: "0 0 14px" }}>Recent Invoices</h3>
        {invoices.length === 0 ? (
          <p style={{ color: "var(--text-muted)" }}>No invoices created yet.</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Invoice #</th>
                <th>Customer</th>
                <th>Items</th>
                <th>Total</th>
                <th>Status</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {invoices.map((inv) => (
                <tr key={inv.id}>
                  <td style={{ fontWeight: 700 }}>{inv.invoice_number}</td>
                  <td>{inv.customer_name || "Walk-in Customer"}</td>
                  <td>{inv.items.map((i) => `${i.product_name_snapshot} (${i.qty})`).join(", ")}</td>
                  <td style={{ fontWeight: 700 }}>{activeStore?.currency_code} {inv.total}</td>
                  <td>
                    <span className={`badge ${inv.status === "paid" ? "badge-success" : inv.status === "pending_payment" ? "badge-warning" : "badge-info"}`}>
                      {inv.status}
                    </span>
                  </td>
                  <td style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {new Date(inv.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
