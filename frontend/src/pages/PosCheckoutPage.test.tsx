import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PosCheckoutPage } from "./PosCheckoutPage";

const mockApiFetch = vi.fn();
let mockActiveStore = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  theme_color: "#D81B60",
  currency_code: "NPR",
  role: "owner" as const,
  tax_rate: "13.00",
  is_tax_inclusive: false,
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

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <PosCheckoutPage />
    </QueryClientProvider>
  );
}

describe("PosCheckoutPage tax calculation", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      theme_color: "#D81B60",
      currency_code: "NPR",
      role: "owner",
      tax_rate: "13.00",
      is_tax_inclusive: false,
    };
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.includes("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Organic Tea",
            sku: "TEA-01",
            category: "Beverages",
            unit_type: "pcs",
            unit_price: "1000.00",
            cost_price: "600.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/invoices") && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-1",
          store_id: "store-1",
          invoice_number: "INV-00001",
          customer_name: null,
          status: "draft",
          subtotal: "1000.00",
          discount: "0.00",
          tax_rate: "5.00",
          tax_amount: "50.00",
          is_tax_inclusive: false,
          total: "1050.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path.endsWith("/payments/initiate")) {
        return Promise.resolve({
          id: "pay-1",
          store_id: "store-1",
          invoice_id: "inv-1",
          provider: "cash",
          provider_ref: "CASH-123",
          amount: "1050.00",
          status: "initiated",
          qr_payload: null,
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/payments/verify")) {
        return Promise.resolve({
          payment: {
            id: "pay-1",
            store_id: "store-1",
            invoice_id: "inv-1",
            provider: "cash",
            provider_ref: "CASH-123",
            amount: "1050.00",
            status: "verified",
            qr_payload: null,
            expires_at: "2026-12-01T00:15:00Z",
            verified_at: "2026-12-01T00:00:01Z",
            created_at: "2026-12-01T00:00:00Z",
          },
          invoice: {
            id: "inv-1",
            store_id: "store-1",
            invoice_number: "INV-00001",
            customer_name: null,
            status: "paid",
            subtotal: "1000.00",
            discount: "0.00",
            tax_rate: "5.00",
            tax_amount: "50.00",
            is_tax_inclusive: false,
            total: "1050.00",
            finalized_at: "2026-12-01T00:00:01Z",
            created_at: "2026-12-01T00:00:00Z",
            items: [],
            payments: [],
          },
        });
      }
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("applies store exclusive tax rate after discount and allows per-cart override", async () => {
    renderPage();

    const tile = await screen.findByText("Organic Tea");
    fireEvent.click(tile);

    // 1000 * 13% = 130.00 -> Total 1130.00
    expect(screen.getByText("Tax (13%)")).toBeInTheDocument();
    expect(screen.getByText("NPR 130.00")).toBeInTheDocument();
    expect(screen.getByText("NPR 1130.00")).toBeInTheDocument();

    // Override per-cart tax rate to 5%
    fireEvent.change(screen.getByLabelText("Cart Tax Rate (%)"), {
      target: { value: "5" },
    });
    expect(screen.getByText("Tax (5%)")).toBeInTheDocument();
    expect(screen.getByText("NPR 50.00")).toBeInTheDocument();
    expect(screen.getByText("NPR 1050.00")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.tax_rate).toBe("5.00");
    });

    // Cash checkout auto-verifies and shows receipt without opening QR modal
    await waitFor(() => {
      expect(screen.getByText(/Receipt #INV-00001/i)).toBeInTheDocument();
    });
    expect(screen.queryByText("Verify Payment")).not.toBeInTheDocument();
  });

  it("voids unpaid invoice and preserves cart when closing QR modal", async () => {
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.includes("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Organic Tea",
            sku: "TEA-01",
            category: "Beverages",
            unit_type: "pcs",
            unit_price: "100.00",
            cost_price: "60.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/invoices") && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-qr-1",
          store_id: "store-1",
          invoice_number: "INV-00002",
          customer_name: null,
          status: "draft",
          subtotal: "100.00",
          discount: "0.00",
          tax_rate: "0.00",
          tax_amount: "0.00",
          is_tax_inclusive: false,
          total: "100.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path.endsWith("/payments/initiate")) {
        return Promise.resolve({
          id: "pay-qr-1",
          store_id: "store-1",
          invoice_id: "inv-qr-1",
          provider: "esewa_test",
          provider_ref: "ESEWA-123",
          amount: "100.00",
          status: "initiated",
          qr_payload: '{"provider":"esewa_test"}',
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/invoices/inv-qr-1/void") && opts?.method === "POST") {
        return Promise.resolve({ id: "inv-qr-1", status: "cancelled" });
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.change(screen.getByDisplayValue("Cash"), { target: { value: "esewa_test" } });
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText("Verify Payment");
    fireEvent.click(screen.getByRole("button", { name: "Cancel payment" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/invoices/inv-qr-1/void", {
        method: "POST",
      });
      expect(screen.queryByText("Verify Payment")).not.toBeInTheDocument();
    });
    // Cart still has Organic Tea
    expect(screen.getByText(/Cart 1 \(1\)/)).toBeInTheDocument();
  });

  it("calculates tax-inclusive pricing without adding tax on top of total", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      tax_rate: "13.00",
      is_tax_inclusive: true,
    };
    mockApiFetch.mockImplementation((path: string) => {
      if (path.includes("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Inclusive Item",
            sku: "INC-01",
            category: "General",
            unit_type: "pcs",
            unit_price: "1130.00",
            cost_price: "700.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      return Promise.resolve({});
    });

    renderPage();
    const tile = await screen.findByText("Inclusive Item");
    fireEvent.click(tile);

    // 1130 / 1.13 = 1000 -> Tax 130.00, Total remains 1130.00
    expect(screen.getByText("Tax (13%, incl.)")).toBeInTheDocument();
    expect(screen.getByText("NPR 130.00")).toBeInTheDocument();
    expect(screen.getAllByText("NPR 1130.00").length).toBeGreaterThanOrEqual(2);
  });

  it("voids invoice and preserves cart when cash auto-verify fails", async () => {
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.includes("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Organic Tea",
            sku: "TEA-01",
            category: "Beverages",
            unit_type: "pcs",
            unit_price: "100.00",
            cost_price: "60.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/invoices") && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-cash-fail",
          store_id: "store-1",
          invoice_number: "INV-00003",
          customer_name: null,
          status: "draft",
          subtotal: "100.00",
          discount: "0.00",
          tax_rate: "0.00",
          tax_amount: "0.00",
          is_tax_inclusive: false,
          total: "100.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path.endsWith("/payments/initiate")) {
        return Promise.resolve({
          id: "pay-cash-fail",
          store_id: "store-1",
          invoice_id: "inv-cash-fail",
          provider: "cash",
          provider_ref: "CASH-FAIL",
          amount: "100.00",
          status: "initiated",
          qr_payload: null,
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/payments/verify")) {
        return Promise.reject(new Error("Insufficient stock for 'Organic Tea' during checkout"));
      }
      if (path.endsWith("/invoices/inv-cash-fail/void") && opts?.method === "POST") {
        return Promise.resolve({ id: "inv-cash-fail", status: "cancelled" });
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText(/Insufficient stock for 'Organic Tea'/i);
    expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/invoices/inv-cash-fail/void", {
      method: "POST",
    });
    expect(screen.getByText(/Cart 1 \(1\)/)).toBeInTheDocument();
  });

  it("polls POST /payments/{id}/check for Khalti, recovers from transient error, and shows receipt only after finalized invoice", async () => {
    let checkAttempt = 0;
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.includes("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Organic Tea",
            sku: "TEA-01",
            category: "Beverages",
            unit_type: "pcs",
            unit_price: "150.00",
            cost_price: "90.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/invoices") && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-kh-1",
          store_id: "store-1",
          invoice_number: "INV-KH-01",
          customer_name: null,
          status: "draft",
          subtotal: "150.00",
          discount: "0.00",
          tax_rate: "0.00",
          tax_amount: "0.00",
          is_tax_inclusive: false,
          total: "150.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path.endsWith("/payments/initiate")) {
        return Promise.resolve({
          id: "pay-kh-1",
          store_id: "store-1",
          invoice_id: "inv-kh-1",
          provider: "khalti_test",
          provider_ref: "PIDX_UI_1",
          amount: "150.00",
          status: "initiated",
          qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_1",
          checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_1",
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/payments/pay-kh-1/check") && opts?.method === "POST") {
        checkAttempt += 1;
        if (checkAttempt === 1) {
          return Promise.resolve({
            status: "pending",
            payment: {
              id: "pay-kh-1",
              store_id: "store-1",
              invoice_id: "inv-kh-1",
              provider: "khalti_test",
              provider_ref: "PIDX_UI_1",
              amount: "150.00",
              status: "initiated",
              qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_1",
              checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_1",
              expires_at: "2026-12-01T00:15:00Z",
              verified_at: null,
              created_at: "2026-12-01T00:00:00Z",
            },
            invoice: null,
            detail: "Khalti payment is still pending",
          });
        }
        if (checkAttempt === 2) {
          return Promise.reject(new Error("Gateway timeout"));
        }
        return Promise.resolve({
          status: "verified",
          payment: {
            id: "pay-kh-1",
            store_id: "store-1",
            invoice_id: "inv-kh-1",
            provider: "khalti_test",
            provider_ref: "PIDX_UI_1",
            amount: "150.00",
            status: "verified",
            qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_1",
            checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_1",
            expires_at: "2026-12-01T00:15:00Z",
            verified_at: "2026-12-01T00:01:00Z",
            created_at: "2026-12-01T00:00:00Z",
          },
          invoice: {
            id: "inv-kh-1",
            store_id: "store-1",
            invoice_number: "INV-KH-01",
            customer_name: null,
            status: "paid",
            subtotal: "150.00",
            discount: "0.00",
            tax_rate: "0.00",
            tax_amount: "0.00",
            is_tax_inclusive: false,
            total: "150.00",
            finalized_at: "2026-12-01T00:01:00Z",
            created_at: "2026-12-01T00:00:00Z",
            items: [],
            payments: [],
          },
          detail: "Payment verified and invoice finalized",
        });
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.change(screen.getByDisplayValue("Cash"), { target: { value: "khalti_test" } });
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText("Pay with Khalti");
    expect(screen.getByRole("link", { name: /Open Khalti checkout/i })).toHaveAttribute(
      "href",
      "https://test-pay.khalti.com/?pidx=PIDX_UI_1"
    );
    expect(screen.queryByText(/Receipt #INV-KH-01/i)).not.toBeInTheDocument();

    // Attempt 1 returned pending -> receipt must NOT appear yet
    await waitFor(() => expect(checkAttempt).toBeGreaterThanOrEqual(1));
    expect(screen.queryByText(/Receipt #INV-KH-01/i)).not.toBeInTheDocument();

    // Trigger Attempt 2 (transient gateway error) -> modal stays open
    fireEvent.click(screen.getByRole("button", { name: /Check Payment Status/i }));
    await screen.findByText(/Temporary connection issue while checking Khalti/i);
    expect(screen.queryByText(/Receipt #INV-KH-01/i)).not.toBeInTheDocument();

    // Trigger Attempt 3 (verified + finalized invoice) -> receipt appears
    fireEvent.click(screen.getByRole("button", { name: /Check Payment Status/i }));
    await screen.findByText(/Receipt #INV-KH-01/i);
    expect(screen.queryByText("Pay with Khalti")).not.toBeInTheDocument();
  });

  it("stops Khalti polling and does not show receipt when check returns failed", async () => {
    let checkCalls = 0;
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.includes("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Organic Tea",
            sku: "TEA-01",
            category: "Beverages",
            unit_type: "pcs",
            unit_price: "150.00",
            cost_price: "90.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/invoices") && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-kh-fail",
          store_id: "store-1",
          invoice_number: "INV-KH-FAIL",
          customer_name: null,
          status: "draft",
          subtotal: "150.00",
          discount: "0.00",
          tax_rate: "0.00",
          tax_amount: "0.00",
          is_tax_inclusive: false,
          total: "150.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path.endsWith("/payments/initiate")) {
        return Promise.resolve({
          id: "pay-kh-fail",
          store_id: "store-1",
          invoice_id: "inv-kh-fail",
          provider: "khalti_test",
          provider_ref: "PIDX_UI_FAIL",
          amount: "150.00",
          status: "initiated",
          qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_FAIL",
          checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_FAIL",
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/payments/pay-kh-fail/check") && opts?.method === "POST") {
        checkCalls += 1;
        return Promise.resolve({
          status: "failed",
          payment: {
            id: "pay-kh-fail",
            store_id: "store-1",
            invoice_id: "inv-kh-fail",
            provider: "khalti_test",
            provider_ref: "PIDX_UI_FAIL",
            amount: "150.00",
            status: "failed",
            qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_FAIL",
            checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_FAIL",
            expires_at: "2026-12-01T00:15:00Z",
            verified_at: null,
            created_at: "2026-12-01T00:00:00Z",
          },
          invoice: null,
          detail: "Khalti payment was canceled by user",
        });
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.change(screen.getByDisplayValue("Cash"), { target: { value: "khalti_test" } });
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText("Payment failed");
    expect(screen.getByText("Khalti payment was canceled by user")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check Payment Status/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/Receipt #INV-KH-FAIL/i)).not.toBeInTheDocument();
    expect(checkCalls).toBe(1);
  });
});
