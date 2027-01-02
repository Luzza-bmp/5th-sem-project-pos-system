import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DashboardPage } from "./DashboardPage";

const mockApiFetch = vi.fn();

let mockActiveStore = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  theme_color: "#D81B60",
  currency_code: "NPR",
  role: "owner" as "owner" | "manager" | "cashier",
  permissions: undefined as string[] | undefined,
};

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeStore: mockActiveStore,
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

function renderDashboard() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Routes>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/" element={<div>POS Route</div>} />
          <Route path="/stock" element={<div>Stock Route</div>} />
          <Route path="/accounting" element={<div>Accounting Route</div>} />
          <Route path="/reports" element={<div>Reports Route</div>} />
          <Route path="/ai-restock" element={<div>AI Restock Route</div>} />
          <Route path="/orders" element={<div>Orders Route</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("DashboardPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      theme_color: "#D81B60",
      currency_code: "NPR",
      role: "owner",
      permissions: undefined,
    };

    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/reports/summary")) {
        return Promise.resolve({
          store_name: "Pasaley Mart",
          currency_code: "NPR",
          total_products: 42,
          low_stock_count: 2,
          paid_invoices_count: 15,
          total_revenue: "12500.50",
          pending_restock_batches: 1,
        });
      }
      if (path.includes("/reports/analytics")) {
        return Promise.resolve({
          period: "daily",
          currency_code: "NPR",
          kpis: {
            total_sales: 1850,
            total_tax: 212.83,
            paid_orders: 3,
            average_order_value: 616.67,
            inventory_value: 50000,
            low_stock_count: 2,
            out_of_stock_count: 1,
          },
          profit_breakdown: {
            gross_profit: 540,
            net_profit: 440,
          },
          payment_breakdown: [
            { method: "cash", amount: 1200 },
            { method: "khalti", amount: 650 },
          ],
          low_stock_items: [
            { id: "p-1", name: "Mustard Oil", stock_qty: 0, low_stock_threshold: 5 },
            { id: "p-2", name: "Basmati Rice", stock_qty: 3, low_stock_threshold: 5 },
          ],
          recent_orders: [
            {
              id: "inv-1",
              invoice_number: "INV-00015",
              order_type: "sale",
              customer_name: "Sita",
              status: "paid",
              payment_method: "khalti",
              total: 650,
              created_at: "2026-12-15T10:00:00Z",
            },
          ],
        });
      }
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("renders summary and daily analytics KPIs, low stock alerts, payments, and recent orders", async () => {
    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("NPR 1850.00")).toBeInTheDocument();
    });

    expect(screen.getByText("NPR 440.00")).toBeInTheDocument();
    expect(screen.getByText("NPR 12500.50")).toBeInTheDocument();
    expect(screen.getByText("2 Low Stock")).toBeInTheDocument();
    expect(screen.getByText("Mustard Oil")).toBeInTheDocument();
    expect(screen.getByText("Out of stock")).toBeInTheDocument();
    expect(screen.getByText("Basmati Rice")).toBeInTheDocument();
    expect(screen.getByText("CASH")).toBeInTheDocument();
    expect(screen.getByText("INV-00015")).toBeInTheDocument();
    expect(screen.getByText("Sita")).toBeInTheDocument();
  });

  it("shows owner actions and hides restricted actions for cashier", async () => {
    const { unmount } = renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("NPR 1850.00")).toBeInTheDocument();
    });

    expect(screen.getByRole("button", { name: /Receive Stock/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Record Expense/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /AI Restock/i })).toBeInTheDocument();

    unmount();

    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      theme_color: "#D81B60",
      currency_code: "NPR",
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read"],
    };

    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("NPR 1850.00")).toBeInTheDocument();
    });

    expect(screen.getByRole("button", { name: /New Sale \(POS\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Full Reports/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Receive Stock/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Record Expense/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /AI Restock/i })).not.toBeInTheDocument();

    cleanup();

    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      theme_color: "#D81B60",
      currency_code: "NPR",
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "ai:propose"],
    };

    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("NPR 1850.00")).toBeInTheDocument();
    });

    expect(screen.getByRole("button", { name: /AI Restock/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Receive Stock/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Record Expense/i })).not.toBeInTheDocument();
  });

  it("navigates to expected routes when clicking quick actions", async () => {
    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("NPR 1850.00")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /New Sale \(POS\)/i }));
    expect(screen.getByText("POS Route")).toBeInTheDocument();
  });

  it("shows Showing 8 of N when >8 recent orders exist and uses distinct danger badges for cancelled/refunded/voided orders", async () => {
    const manyOrders = Array.from({ length: 10 }, (_, idx) => ({
      id: `inv-${idx + 1}`,
      invoice_number: `INV-000${idx + 1}`,
      order_type: "sale",
      customer_name: `Customer ${idx + 1}`,
      status: idx === 0 ? "cancelled" : idx === 1 ? "refunded" : idx === 2 ? "voided" : "paid",
      payment_method: "cash",
      total: 100,
      created_at: "2026-12-15T10:00:00Z",
    }));

    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/reports/summary")) {
        return Promise.resolve({
          store_name: "Pasaley Mart",
          currency_code: "NPR",
          total_products: 42,
          low_stock_count: 2,
          paid_invoices_count: 15,
          total_revenue: "12500.50",
          pending_restock_batches: 0,
        });
      }
      if (path.includes("/reports/analytics")) {
        return Promise.resolve({
          period: "daily",
          currency_code: "NPR",
          kpis: {
            total_sales: 1850,
            total_tax: 0,
            paid_orders: 7,
            average_order_value: 264,
            inventory_value: 50000,
            low_stock_count: 0,
            out_of_stock_count: 0,
          },
          profit_breakdown: { gross_profit: 540, net_profit: 440 },
          payment_breakdown: [],
          low_stock_items: [],
          recent_orders: manyOrders,
        });
      }
      return Promise.resolve({});
    });

    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText(/Today's Recent Orders \(Showing 8 of 10\)/)).toBeInTheDocument();
    });
    expect(screen.getByText("cancelled")).toHaveClass("badge-danger");
    expect(screen.getByText("refunded")).toHaveClass("badge-danger");
    expect(screen.getByText("voided")).toHaveClass("badge-danger");
  });
});
