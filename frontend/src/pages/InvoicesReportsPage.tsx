import { useQuery } from "@tanstack/react-query";
import { BarChart3, Download, FileText, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";
import { apiFetch, apiFetchBlob } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { getOrderStatusBadgeClass } from "../utils/orderStatus";

interface AnalyticsReport {
  period: string;
  currency_code: string;
  kpis: {
    total_sales: number;
    total_tax?: number;
    total_purchases: number;
    total_orders: number;
    paid_orders: number;
    cancelled_orders: number;
    returned_orders: number;
    total_discounts: number;
    average_order_value: number;
    inventory_value: number;
    low_stock_count: number;
    out_of_stock_count: number;
  };
  profit_breakdown: {
    gross_sales: number;
    total_tax?: number;
    net_sales_ex_tax?: number;
    cogs: number;
    gross_profit: number;
    other_income: number;
    operating_expenses: number;
    net_profit: number;
  };
  trends: Array<{ date: string; sales: number; orders: number }>;
  payment_breakdown: Array<{ method: string; amount: number }>;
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

function formatLocalDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function InvoicesReportsPage() {
  const { activeStore } = useAuth();
  const storeId = activeStore?.store_id ?? "";

  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly" | "yearly" | "custom">("monthly");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [csvError, setCsvError] = useState<string | null>(null);
  const [downloadingCsv, setDownloadingCsv] = useState(false);

  const todayStr = formatLocalDate(new Date());

  useEffect(() => {
    setCsvError(null);
  }, [storeId, period, startDate, endDate]);

  const isCustomIncomplete = period === "custom" && (!startDate || !endDate);
  const isCustomInvalidOrder = period === "custom" && Boolean(startDate && endDate && startDate > endDate);
  const isCustomFuture =
    period === "custom" && Boolean((startDate && startDate > todayStr) || (endDate && endDate > todayStr));
  const isCustomInvalid = isCustomIncomplete || isCustomInvalidOrder || isCustomFuture;

  const customHint = isCustomIncomplete
    ? "Select both start and end dates to load the custom report."
    : isCustomInvalidOrder
      ? "Start date must be on or before end date."
      : isCustomFuture
        ? "Custom dates cannot be in the future."
        : null;

  const queryParams = new URLSearchParams({ period });
  if (period === "custom" && startDate && endDate) {
    queryParams.set("start_date", startDate);
    queryParams.set("end_date", endDate);
  }

  const { data: report, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["analytics", storeId, period, startDate, endDate],
    queryFn: () => apiFetch<AnalyticsReport>(`/stores/${storeId}/reports/analytics?${queryParams.toString()}`),
    enabled: Boolean(storeId) && !isCustomInvalid,
  });

  const handleDownloadCsv = async () => {
    if (isCustomInvalid || downloadingCsv) return;
    setCsvError(null);
    setDownloadingCsv(true);
    try {
      const blob = await apiFetchBlob(`/stores/${storeId}/reports/export/csv?${queryParams.toString()}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `pasaley-report-${period}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setCsvError((err as Error).message || "Failed to export CSV report.");
    } finally {
      setDownloadingCsv(false);
    }
  };

  if (!activeStore) return null;
  const currency = activeStore.currency_code;
  const maxTrendSale = report?.trends.reduce((m, t) => Math.max(m, t.sales), 1) ?? 1;

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0 }}>Reports & Analytics</h2>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Dashboard KPIs, sales & profit breakdown, trends, and CSV / PDF business reports.
          </div>
        </div>
        <div className="no-print" style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <select className="select" value={period} onChange={(e) => setPeriod(e.target.value as typeof period)}>
            <option value="daily">Daily</option>
            <option value="weekly">Weekly</option>
            <option value="monthly">Monthly</option>
            <option value="yearly">Yearly</option>
            <option value="custom">Custom Date Range</option>
          </select>
          {period === "custom" && (
            <>
              <input
                className="input"
                type="date"
                aria-label="Start date"
                max={endDate && endDate < todayStr ? endDate : todayStr}
                value={startDate}
                onChange={(e) => {
                  const val = e.target.value;
                  setStartDate(val && val > todayStr ? todayStr : val);
                }}
              />
              <input
                className="input"
                type="date"
                aria-label="End date"
                min={startDate || undefined}
                max={todayStr}
                value={endDate}
                onChange={(e) => {
                  const val = e.target.value;
                  setEndDate(val && val > todayStr ? todayStr : val);
                }}
              />
            </>
          )}
          <button className="btn btn-secondary" onClick={handleDownloadCsv} disabled={downloadingCsv || isCustomInvalid}>
            <Download size={14} /> {downloadingCsv ? "Exporting..." : "Export CSV"}
          </button>
          <button className="btn btn-primary" onClick={() => window.print()} disabled={isCustomInvalid || isLoading || !report}>
            <FileText size={14} /> Export PDF / Print
          </button>
        </div>
      </div>

      {csvError && (
        <div className="badge badge-danger" style={{ borderRadius: 10, padding: "8px 12px" }}>
          {csvError}
        </div>
      )}

      {isCustomInvalid ? (
        <div role="status" className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
          {customHint}
        </div>
      ) : isError ? (
        <div className="card" style={{ padding: 24, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
          <div style={{ color: "var(--danger)", fontSize: 14 }}>
            {(error as Error)?.message || "Failed to load analytics report."}
          </div>
          <button type="button" className="btn btn-secondary" onClick={() => void refetch()}>
            Retry
          </button>
        </div>
      ) : isLoading || !report ? (
        <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>Loading analytics...</div>
      ) : (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))", gap: 12 }}>
            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Total Sales</div>
              <div style={{ fontSize: 22, fontWeight: 800, color: "var(--primary)" }}>
                {currency} {report.kpis.total_sales.toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                {report.kpis.paid_orders} paid orders · Tax: {currency} {(report.kpis.total_tax ?? 0).toFixed(2)}
              </div>
            </div>
            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Net Profit</div>
              <div style={{ fontSize: 22, fontWeight: 800, color: report.profit_breakdown.net_profit >= 0 ? "var(--success)" : "var(--danger)" }}>
                {currency} {report.profit_breakdown.net_profit.toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>Gross: {currency} {report.profit_breakdown.gross_profit.toFixed(2)}</div>
            </div>
            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Avg Order Value</div>
              <div style={{ fontSize: 22, fontWeight: 800 }}>
                {currency} {report.kpis.average_order_value.toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>Discounts: {currency} {report.kpis.total_discounts.toFixed(2)}</div>
            </div>
            <div className="card" style={{ padding: 16 }}>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Inventory Value</div>
              <div style={{ fontSize: 22, fontWeight: 800 }}>
                {currency} {report.kpis.inventory_value.toFixed(2)}
              </div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                {report.kpis.low_stock_count} low · {report.kpis.out_of_stock_count} out
              </div>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(300px, 100%), 1fr))", gap: 16 }}>
            <div className="card" style={{ padding: 18, minWidth: 0 }}>
              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                <TrendingUp size={17} /> Sales Trend
              </div>
              {report.trends.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-muted)" }}>No paid sales in this period.</div>
              ) : (
                <div
                  data-testid="sales-trend-scroll"
                  style={{ overflowX: "auto", paddingBottom: 6, WebkitOverflowScrolling: "touch" }}
                >
                  <div style={{ display: "flex", alignItems: "flex-end", gap: 8, height: 160, paddingTop: 12, minWidth: "100%" }}>
                    {report.trends.map((t) => (
                      <div
                        key={t.date}
                        style={{
                          flex: "1 0 36px",
                          minWidth: 36,
                          display: "flex",
                          flexDirection: "column",
                          alignItems: "center",
                          gap: 4,
                        }}
                      >
                        <div
                          title={`${t.date}: ${currency} ${t.sales.toFixed(2)}`}
                          style={{
                            width: "100%",
                            maxWidth: 34,
                            height: `${Math.max(10, (t.sales / maxTrendSale) * 120)}px`,
                            background: "var(--primary)",
                            borderRadius: "6px 6px 0 0",
                          }}
                        />
                        <div style={{ fontSize: 10, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                          {t.date.slice(5)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="card" style={{ padding: 18 }}>
              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                <BarChart3 size={17} /> Profit Breakdown
              </div>
              <div style={{ display: "grid", gap: 8, fontSize: 13 }}>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Gross Sales</span>
                  <strong>{currency} {report.profit_breakdown.gross_sales.toFixed(2)}</strong>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Less: Tax Collected</span>
                  <span>-{currency} {(report.profit_breakdown.total_tax ?? 0).toFixed(2)}</span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Net Sales (ex-tax)</span>
                  <strong>{currency} {(report.profit_breakdown.net_sales_ex_tax ?? report.profit_breakdown.gross_sales).toFixed(2)}</strong>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Cost of Goods Sold (COGS)</span>
                  <span>-{currency} {report.profit_breakdown.cogs.toFixed(2)}</span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", borderTop: "1px solid var(--border)", paddingTop: 6 }}>
                  <span>Gross Profit</span>
                  <strong>{currency} {report.profit_breakdown.gross_profit.toFixed(2)}</strong>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Other Income</span>
                  <span>+{currency} {report.profit_breakdown.other_income.toFixed(2)}</span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Operating Expenses</span>
                  <span>-{currency} {report.profit_breakdown.operating_expenses.toFixed(2)}</span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", borderTop: "2px solid var(--border)", paddingTop: 8, fontSize: 15 }}>
                  <strong>Net Profit</strong>
                  <strong style={{ color: report.profit_breakdown.net_profit >= 0 ? "var(--success)" : "var(--danger)" }}>
                    {currency} {report.profit_breakdown.net_profit.toFixed(2)}
                  </strong>
                </div>
              </div>
            </div>
          </div>

          <div className="card" style={{ padding: 0 }}>
            <div style={{ padding: "14px 18px", fontWeight: 700, borderBottom: "1px solid var(--border)" }}>
              Transaction & Order Report ({report.recent_orders.length})
            </div>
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
                  {report.recent_orders.length === 0 ? (
                    <tr>
                      <td colSpan={6} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                        No transactions found for this period.
                      </td>
                    </tr>
                  ) : (
                    report.recent_orders.map((o) => (
                      <tr key={o.id}>
                        <td style={{ fontWeight: 700 }}>{o.invoice_number}</td>
                        <td>{o.order_type.toUpperCase()}</td>
                        <td>{o.customer_name}</td>
                        <td>{o.payment_method.toUpperCase()}</td>
                        <td>
                          <span className={`badge ${getOrderStatusBadgeClass(o.status)}`}>{o.status}</span>
                        </td>
                        <td style={{ fontWeight: 700 }}>
                          {currency} {o.total.toFixed(2)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
