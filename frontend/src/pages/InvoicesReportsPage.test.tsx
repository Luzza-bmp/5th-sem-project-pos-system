import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvoicesReportsPage } from "./InvoicesReportsPage";

const mockApiFetch = vi.fn();
const mockApiFetchBlob = vi.fn();

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeStore: {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "owner" as const,
      theme_color: "#D81B60",
    },
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
    apiFetchBlob: (...args: unknown[]) => mockApiFetchBlob(...args),
  };
});

function renderReports() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <InvoicesReportsPage />
    </QueryClientProvider>
  );
}

describe("InvoicesReportsPage (BUG-19)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("renders error state with Retry button instead of hanging on Loading analytics", async () => {
    mockApiFetch.mockRejectedValueOnce(new Error("Invalid date format"));

    renderReports();

    await screen.findByText("Invalid date format");
    expect(screen.queryByText("Loading analytics...")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("displays CSV export error banner when apiFetchBlob fails", async () => {
    mockApiFetch.mockResolvedValueOnce({
      period: "monthly",
      currency_code: "NPR",
      kpis: {
        total_sales: 0,
        total_purchases: 0,
        total_orders: 0,
        paid_orders: 0,
        cancelled_orders: 0,
        returned_orders: 0,
        total_discounts: 0,
        average_order_value: 0,
        inventory_value: 0,
        low_stock_count: 0,
        out_of_stock_count: 0,
      },
      profit_breakdown: {
        gross_sales: 0,
        cogs: 0,
        gross_profit: 0,
        other_income: 0,
        operating_expenses: 0,
        net_profit: 0,
      },
      trends: [],
      payment_breakdown: [],
      recent_orders: [],
    });
    mockApiFetchBlob.mockRejectedValueOnce(new Error("Session expired"));

    renderReports();
    await screen.findByText("Total Sales");

    fireEvent.click(screen.getByRole("button", { name: /Export CSV/i }));

    await waitFor(() => {
      expect(screen.getByText("Session expired")).toBeInTheDocument();
    });
  });

  it("renders Sales Trend bars inside a horizontally scrollable container (M-12)", async () => {
    const trends = Array.from({ length: 14 }, (_, idx) => ({
      date: `2026-12-${String(idx + 1).padStart(2, "0")}`,
      sales: (idx + 1) * 100,
      orders: idx + 1,
    }));
    mockApiFetch.mockResolvedValueOnce({
      period: "monthly",
      currency_code: "NPR",
      kpis: {
        total_sales: 10500,
        total_purchases: 0,
        total_orders: 14,
        paid_orders: 14,
        cancelled_orders: 0,
        returned_orders: 0,
        total_discounts: 0,
        average_order_value: 750,
        inventory_value: 0,
        low_stock_count: 0,
        out_of_stock_count: 0,
      },
      profit_breakdown: {
        gross_sales: 10500,
        cogs: 0,
        gross_profit: 10500,
        other_income: 0,
        operating_expenses: 0,
        net_profit: 10500,
      },
      trends,
      payment_breakdown: [],
      recent_orders: [],
    });

    renderReports();
    const scrollContainer = await screen.findByTestId("sales-trend-scroll");
    expect(scrollContainer).toHaveStyle({ overflowX: "auto" });
    expect(screen.getByText("12-14")).toBeInTheDocument();
  });

  it("requires both custom dates, disables Export CSV/PDF, clamps future dates, and clears csvError on change", async () => {
    mockApiFetch.mockResolvedValue({
      period: "monthly",
      currency_code: "NPR",
      kpis: {
        total_sales: 0,
        total_purchases: 0,
        total_orders: 0,
        paid_orders: 0,
        cancelled_orders: 0,
        returned_orders: 0,
        total_discounts: 0,
        average_order_value: 0,
        inventory_value: 0,
        low_stock_count: 0,
        out_of_stock_count: 0,
      },
      profit_breakdown: {
        gross_sales: 0,
        cogs: 0,
        gross_profit: 0,
        other_income: 0,
        operating_expenses: 0,
        net_profit: 0,
      },
      trends: [],
      payment_breakdown: [],
      recent_orders: [],
    });
    mockApiFetchBlob.mockRejectedValueOnce(new Error("CSV failed"));

    renderReports();
    await screen.findByText("Total Sales");

    // Trigger csvError in monthly mode
    fireEvent.click(screen.getByRole("button", { name: /Export CSV/i }));
    await screen.findByText("CSV failed");

    // Switching to custom clears csvError, shows inline hint, disables Export CSV & PDF, and avoids firing custom fetch
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "custom" } });
    expect(screen.queryByText("CSV failed")).not.toBeInTheDocument();
    expect(screen.getAllByText(/Select both start and end dates/i).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Export CSV/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Export PDF/i })).toBeDisabled();

    // Future date is clamped to today
    const startInput = screen.getByLabelText("Start date") as HTMLInputElement;
    const endInput = screen.getByLabelText("End date") as HTMLInputElement;
    fireEvent.change(startInput, { target: { value: "2026-01-01" } });
    fireEvent.change(endInput, { target: { value: "2099-12-31" } });
    expect(endInput.value).not.toBe("2099-12-31");

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Export CSV/i })).not.toBeDisabled();
    });
  });

  it("renders a single custom hint, empty orders message, and defers URL.revokeObjectURL on CSV export", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    const createObjectUrlMock = vi.fn().mockReturnValue("blob:test-csv");
    const revokeObjectUrlMock = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { configurable: true, writable: true, value: createObjectUrlMock });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, writable: true, value: revokeObjectUrlMock });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    mockApiFetch.mockResolvedValue({
      period: "monthly",
      currency_code: "NPR",
      kpis: {
        total_sales: 0,
        total_purchases: 0,
        total_orders: 0,
        paid_orders: 0,
        cancelled_orders: 0,
        returned_orders: 0,
        total_discounts: 0,
        average_order_value: 0,
        inventory_value: 0,
        low_stock_count: 0,
        out_of_stock_count: 0,
      },
      profit_breakdown: {
        gross_sales: 0,
        cogs: 0,
        gross_profit: 0,
        other_income: 0,
        operating_expenses: 0,
        net_profit: 0,
      },
      trends: [],
      payment_breakdown: [],
      recent_orders: [],
    });
    mockApiFetchBlob.mockResolvedValueOnce(new Blob(["a,b\n1,2\n"], { type: "text/csv" }));

    renderReports();
    await screen.findByText("No transactions found for this period.");

    fireEvent.click(screen.getByRole("button", { name: /Export CSV/i }));
    await waitFor(() => {
      expect(clickSpy).toHaveBeenCalledTimes(1);
    });
    expect(revokeObjectUrlMock).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1000);
    expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:test-csv");

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "custom" } });
    expect(screen.getAllByText(/Select both start and end dates/i)).toHaveLength(1);

    Object.defineProperty(URL, "createObjectURL", { configurable: true, writable: true, value: origCreateObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, writable: true, value: origRevokeObjectURL });
    clickSpy.mockRestore();
    vi.useRealTimers();
  });
});
