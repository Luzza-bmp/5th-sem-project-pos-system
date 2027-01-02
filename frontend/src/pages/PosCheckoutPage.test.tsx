import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PosCheckoutPage } from "./PosCheckoutPage";

const mockApiFetch = vi.fn();
let mockActiveStore: {
  store_id: string;
  store_name: string;
  theme_color: string;
  currency_code: string;
  role: "owner" | "manager" | "cashier";
  permissions?: string[];
  tax_rate: string;
  is_tax_inclusive: boolean;
} = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  theme_color: "#D81B60",
  currency_code: "NPR",
  role: "owner",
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

  it("cancels unpaid draft invoice and preserves cart when closing QR modal", async () => {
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
          provider: "khalti_test",
          provider_ref: "KHALTI-123",
          amount: "100.00",
          status: "initiated",
          qr_payload: '{"provider":"khalti_test"}',
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/invoices/inv-qr-1/cancel-draft") && opts?.method === "POST") {
        return Promise.resolve({ id: "inv-qr-1", status: "cancelled" });
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    const paymentSelect = screen.getByDisplayValue("Cash") as HTMLSelectElement;
    expect(Array.from(paymentSelect.options).map((o) => o.value)).toEqual(["cash", "khalti_test"]);
    fireEvent.change(paymentSelect, { target: { value: "khalti_test" } });
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText("Pay with Khalti");
    fireEvent.click(screen.getByRole("button", { name: "Cancel payment" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/invoices/inv-qr-1/cancel-draft", {
        method: "POST",
      });
      expect(screen.queryByText("Pay with Khalti")).not.toBeInTheDocument();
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

  it("cancels draft invoice and preserves cart when cash auto-verify fails", async () => {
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
      if (path.endsWith("/invoices/inv-cash-fail/cancel-draft") && opts?.method === "POST") {
        return Promise.resolve({ id: "inv-cash-fail", status: "cancelled" });
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText(/Insufficient stock for 'Organic Tea'/i);
    expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/invoices/inv-cash-fail/cancel-draft", {
      method: "POST",
    });
    expect(screen.getByText(/Cart 1 \(1\)/)).toBeInTheDocument();
  });

  it("updates default unit prices on mode switch while preserving manual overrides and zero-cost fallback", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      tax_rate: "0.00",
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
          {
            id: "prod-2",
            store_id: "store-1",
            name: "Spiced Chai",
            sku: "CHAI-01",
            category: "Beverages",
            unit_type: "pcs",
            unit_price: "500.00",
            cost_price: "300.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
          {
            id: "prod-3",
            store_id: "store-1",
            name: "Zero Cost Item",
            sku: "ZERO-01",
            category: "General",
            unit_type: "pcs",
            unit_price: "200.00",
            cost_price: "0.00",
            stock_qty: 10,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/invoices") && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-mode-1",
          store_id: "store-1",
          invoice_number: "PUR-00001",
          customer_name: null,
          status: "draft",
          subtotal: "1250.00",
          discount: "0.00",
          tax_rate: "0.00",
          tax_amount: "0.00",
          is_tax_inclusive: false,
          total: "1250.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path.endsWith("/payments/initiate")) {
        return Promise.resolve({
          id: "pay-mode-1",
          store_id: "store-1",
          invoice_id: "inv-mode-1",
          provider: "cash",
          provider_ref: "CASH-MODE",
          amount: "1250.00",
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
            id: "pay-mode-1",
            store_id: "store-1",
            invoice_id: "inv-mode-1",
            provider: "cash",
            provider_ref: "CASH-MODE",
            amount: "1250.00",
            status: "verified",
            qr_payload: null,
            expires_at: "2026-12-01T00:15:00Z",
            verified_at: "2026-12-01T00:00:01Z",
            created_at: "2026-12-01T00:00:00Z",
          },
          invoice: {
            id: "inv-mode-1",
            store_id: "store-1",
            invoice_number: "PUR-00001",
            customer_name: null,
            status: "paid",
            subtotal: "1250.00",
            discount: "0.00",
            tax_rate: "0.00",
            tax_amount: "0.00",
            is_tax_inclusive: false,
            total: "1250.00",
            finalized_at: "2026-12-01T00:00:01Z",
            created_at: "2026-12-01T00:00:00Z",
            items: [],
            payments: [],
          },
        });
      }
      return Promise.resolve({});
    });

    renderPage();

    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByText("Spiced Chai"));
    fireEvent.click(screen.getByText("Zero Cost Item"));

    const teaPriceInput = screen.getByLabelText("Unit price for Organic Tea") as HTMLInputElement;
    const chaiPriceInput = screen.getByLabelText("Unit price for Spiced Chai") as HTMLInputElement;
    const zeroPriceInput = screen.getByLabelText("Unit price for Zero Cost Item") as HTMLInputElement;

    expect(teaPriceInput.value).toBe("1000");
    expect(chaiPriceInput.value).toBe("500");
    expect(zeroPriceInput.value).toBe("200");

    // Manually override Spiced Chai to 450
    fireEvent.change(chaiPriceInput, { target: { value: "450" } });
    expect(chaiPriceInput.value).toBe("450");

    // Switch to Purchase Mode: Organic Tea -> 600, Spiced Chai -> 450 (preserved), Zero Cost Item -> 200 (fallback)
    fireEvent.click(screen.getByRole("button", { name: "Purchase Mode" }));
    expect(teaPriceInput.value).toBe("600");
    expect(chaiPriceInput.value).toBe("450");
    expect(zeroPriceInput.value).toBe("200");
    expect(screen.getAllByText("NPR 1250.00").length).toBeGreaterThanOrEqual(2);

    // Switch back to Sales Mode: Organic Tea -> 1000, Spiced Chai -> 450 (preserved)
    fireEvent.click(screen.getByRole("button", { name: "Sales Mode" }));
    expect(teaPriceInput.value).toBe("1000");
    expect(chaiPriceInput.value).toBe("450");

    // Switch back to Purchase Mode and checkout
    fireEvent.click(screen.getByRole("button", { name: "Purchase Mode" }));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.order_type).toBe("purchase");
      const teaItem = body.items.find((i: { product_id: string }) => i.product_id === "prod-1");
      const chaiItem = body.items.find((i: { product_id: string }) => i.product_id === "prod-2");
      const zeroItem = body.items.find((i: { product_id: string }) => i.product_id === "prod-3");
      expect(teaItem.unit_price).toBeUndefined();
      expect(chaiItem.unit_price).toBe("450.00");
      expect(zeroItem.unit_price).toBeUndefined();
    });
  });

  it("guards cleared and invalid price override inputs so UI and payload never contain NaN", async () => {
    renderPage();

    fireEvent.click(await screen.findByText("Organic Tea"));
    const priceInput = screen.getByLabelText("Unit price for Organic Tea") as HTMLInputElement;

    // Override first, then clear input
    fireEvent.change(priceInput, { target: { value: "850" } });
    expect(priceInput.value).toBe("850");

    fireEvent.change(priceInput, { target: { value: "" } });
    expect(screen.queryByText(/NaN/i)).not.toBeInTheDocument();
    // Reverts live calculation to default 1000 + 13% tax = 1130.00
    expect(screen.getByText("NPR 1130.00")).toBeInTheDocument();

    // Negative price input is rejected without producing NaN
    fireEvent.change(priceInput, { target: { value: "-50" } });
    expect(screen.queryByText(/NaN/i)).not.toBeInTheDocument();
    expect(screen.getByText("NPR 1130.00")).toBeInTheDocument();

    // Blur restores clean effective default
    fireEvent.blur(priceInput);
    expect(priceInput.value).toBe("1000");

    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.items[0].unit_price).toBeUndefined();
    });
  });

  it("rejects and clamps negative discount input in UI and never submits negative values", async () => {
    renderPage();

    fireEvent.click(await screen.findByText("Organic Tea"));
    const discountInput = screen.getByLabelText(/Discount \(NPR\)/i) as HTMLInputElement;

    fireEvent.change(discountInput, { target: { value: "-50" } });

    expect(screen.getByText("Discount cannot be negative")).toBeInTheDocument();
    expect(discountInput.value).toBe("0");
    expect(screen.queryByText(/NaN/i)).not.toBeInTheDocument();
    expect(screen.getByText("NPR 1130.00")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.discount).toBe("0.00");
    });
  });

  it("displays cost price for cashiers granted product:write in purchase mode and ignores cached customPrice", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read", "product:write"],
      tax_rate: "0.00",
    };
    localStorage.setItem(
      "pasaley_draft_carts_store-1",
      JSON.stringify([
        {
          id: "cart-cashier",
          label: "Cart 1",
          orderType: "purchase",
          customerName: "",
          discount: "0",
          taxRateOverride: "",
          cart: [
            {
              product: {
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
              qty: 1,
              customPrice: 777,
            },
          ],
          customItems: [],
        },
      ])
    );

    renderPage();

    await screen.findByText("Organic Tea");
    expect(screen.queryByLabelText("Unit price for Organic Tea")).not.toBeInTheDocument();
    expect(screen.getAllByText("600.00").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("NPR 600.00").length).toBeGreaterThanOrEqual(2);

    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.items[0].unit_price).toBeUndefined();
    });
  });

  it("preserves explicit 0 price override across mode switch and submits 0.00", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      tax_rate: "0.00",
    };
    renderPage();

    fireEvent.click(await screen.findByText("Organic Tea"));
    const priceInput = screen.getByLabelText("Unit price for Organic Tea") as HTMLInputElement;

    fireEvent.change(priceInput, { target: { value: "0" } });
    expect(priceInput.value).toBe("0");
    expect(screen.getAllByText("NPR 0.00").length).toBeGreaterThanOrEqual(2);

    fireEvent.click(screen.getByRole("button", { name: "Purchase Mode" }));
    expect(priceInput.value).toBe("0");

    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.items[0].unit_price).toBe("0.00");
    });
  });

  it("normalizes legacy cached drafts and sanitizes invalid discount/price on load", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      tax_rate: "0.00",
    };
    localStorage.setItem(
      "pasaley_draft_carts_store-1",
      JSON.stringify([
        {
          id: "cart-legacy",
          label: "Cart 1",
          orderType: "sale",
          customerName: "",
          discount: "-25",
          taxRateOverride: "",
          cart: [
            {
              product: {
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
              qty: 1,
              customPrice: 1000,
              priceInput: "stale",
            },
          ],
          customItems: [],
        },
      ])
    );

    renderPage();

    const priceInput = (await screen.findByLabelText("Unit price for Organic Tea")) as HTMLInputElement;
    const discountInput = screen.getByLabelText(/Discount \(NPR\)/i) as HTMLInputElement;

    expect(priceInput.value).toBe("1000");
    expect(discountInput.value).toBe("0");

    // Because legacy customPrice === defaultPrice (1000) was normalized to undefined, switching mode updates to 600
    fireEvent.click(screen.getByRole("button", { name: "Purchase Mode" }));
    expect(priceInput.value).toBe("600");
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

  it("clears active Khalti payment modal and polling state when storeId changes", async () => {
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
          id: "inv-kh-sw",
          store_id: "store-1",
          invoice_number: "INV-KH-SW",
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
          id: "pay-kh-sw",
          store_id: "store-1",
          invoice_id: "inv-kh-sw",
          provider: "khalti_test",
          provider_ref: "PIDX_UI_SW",
          amount: "150.00",
          status: "initiated",
          qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_SW",
          checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_SW",
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path.endsWith("/payments/pay-kh-sw/check") && opts?.method === "POST") {
        return Promise.resolve({
          status: "pending",
          payment: {
            id: "pay-kh-sw",
            store_id: "store-1",
            invoice_id: "inv-kh-sw",
            provider: "khalti_test",
            provider_ref: "PIDX_UI_SW",
            amount: "150.00",
            status: "initiated",
            qr_payload: "https://test-pay.khalti.com/?pidx=PIDX_UI_SW",
            checkout_url: "https://test-pay.khalti.com/?pidx=PIDX_UI_SW",
            expires_at: "2026-12-01T00:15:00Z",
            verified_at: null,
            created_at: "2026-12-01T00:00:00Z",
          },
          invoice: null,
          detail: "Pending",
        });
      }
      return Promise.resolve({});
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.change(screen.getByDisplayValue("Cash"), { target: { value: "khalti_test" } });
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText("Pay with Khalti");

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store Two" };
    rerender(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.queryByText("Pay with Khalti")).not.toBeInTheDocument();
    });
  });

  it("hides purchase mode and locks discount/tax overrides for standard cashiers", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read"],
      tax_rate: "0.00",
    };
    localStorage.setItem(
      "pasaley_draft_carts_store-1",
      JSON.stringify([
        {
          id: "cart-std-cashier",
          label: "Cart 1",
          orderType: "purchase",
          customerName: "",
          discount: "50",
          taxRateOverride: "5",
          cart: [],
          customItems: [],
        },
      ])
    );

    renderPage();

    fireEvent.click(await screen.findByText("Organic Tea"));
    expect(screen.queryByRole("button", { name: "Purchase Mode" })).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Discount \(NPR\)/i)).toBeDisabled();
    expect(screen.getByLabelText(/Cart Tax Rate \(%\)/i)).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      const invoiceCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1/invoices");
      expect(invoiceCall).toBeDefined();
      const body = JSON.parse(invoiceCall![1].body as string);
      expect(body.order_type).toBe("sale");
      expect(body.discount).toBe("0.00");
      expect(body.tax_rate).toBeUndefined();
    });
  });

  it("plays checkout success chime when cached sound_enabled preference is true", async () => {
    const start = vi.fn();
    const stop = vi.fn();
    const origAudio = window.AudioContext;
    class MockAudio {
      state = "running";
      currentTime = 0;
      destination = {};
      createOscillator = () => ({
        type: "sine",
        frequency: { setValueAtTime: vi.fn() },
        connect: vi.fn(),
        start,
        stop,
      });
      createGain = () => ({
        gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() },
        connect: vi.fn(),
      });
    }
    window.AudioContext = MockAudio as unknown as typeof AudioContext;

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      qc.setQueryData(["notification-preferences", "store-1"], {
        transaction_alerts: true,
        stock_alerts: true,
        in_app_enabled: true,
        email_enabled: false,
        sound_enabled: true,
      });
      render(
        <QueryClientProvider client={qc}>
          <PosCheckoutPage />
        </QueryClientProvider>
      );

      fireEvent.click(await screen.findByText("Organic Tea"));
      fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

      await waitFor(() => {
        expect(start).toHaveBeenCalledTimes(2);
      });
    } finally {
      window.AudioContext = origAudio;
    }
  });

  it("resets custom modal and search on store switch without overwriting Store B localStorage drafts", async () => {
    localStorage.setItem(
      "pasaley_draft_carts_store-2",
      JSON.stringify([
        {
          id: "cart-store-2",
          label: "Store 2 Cart",
          orderType: "sale",
          customerName: "Sita",
          discount: "0",
          taxRateOverride: "",
          cart: [],
          customItems: [],
        },
      ])
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.change(screen.getByPlaceholderText("Search name, SKU, category..."), {
      target: { value: "Tea" },
    });
    fireEvent.click(screen.getByRole("button", { name: /\+ Custom Item/i }));
    expect(screen.getByText("Add Custom Item")).toBeInTheDocument();

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store Two" };
    rerender(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.queryByText("Add Custom Item")).not.toBeInTheDocument();
      expect((screen.getByPlaceholderText("Search name, SKU, category...") as HTMLInputElement).value).toBe("");
      expect(screen.getByText(/Store 2 Cart \(0\)/)).toBeInTheDocument();
    });

    const store2Saved = JSON.parse(localStorage.getItem("pasaley_draft_carts_store-2") || "[]");
    expect(store2Saved).toHaveLength(1);
    expect(store2Saved[0].id).toBe("cart-store-2");
    expect(store2Saved[0].cart).toHaveLength(0);
  });

  it("checks cart qty against live products stock_qty instead of stale localStorage snapshot", async () => {
    localStorage.setItem(
      "pasaley_draft_carts_store-1",
      JSON.stringify([
        {
          id: "cart-stale",
          label: "Cart 1",
          orderType: "sale",
          customerName: "",
          discount: "0",
          taxRateOverride: "",
          cart: [
            {
              product: {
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
              qty: 2,
            },
          ],
          customItems: [],
        },
      ])
    );

    mockApiFetch.mockImplementation((path: string) => {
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
            stock_qty: 2,
            low_stock_threshold: 2,
            is_active: true,
            created_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      return Promise.resolve({});
    });

    renderPage();
    await screen.findByText("2 pcs");

    const unitPriceRow = screen.getByLabelText("Unit price for Organic Tea").closest("div")?.parentElement;
    const buttons = unitPriceRow ? Array.from(unitPriceRow.querySelectorAll("button")) : [];
    const plusButton = buttons[1];
    expect(plusButton).toBeDefined();
    fireEvent.click(plusButton!);

    expect(await screen.findByText("Only 2 pcs available for Organic Tea")).toBeInTheDocument();
  });

  it("validates negative or >100 Cart Tax Rate overrides with inline error and disables checkout", async () => {
    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));

    const taxInput = screen.getByLabelText("Cart Tax Rate (%)");
    const checkoutBtn = screen.getByRole("button", { name: /Checkout & Pay/i });

    fireEvent.change(taxInput, { target: { value: "-5" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Tax rate must be between 0% and 100%");
    expect(checkoutBtn).toBeDisabled();

    fireEvent.change(taxInput, { target: { value: "150" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Tax rate must be between 0% and 100%");
    expect(checkoutBtn).toBeDisabled();

    fireEvent.change(taxInput, { target: { value: "5" } });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(checkoutBtn).not.toBeDisabled();
  });

  it("invalidates stock-movements query on payment finalization", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidateSpy = vi.spyOn(qc, "invalidateQueries");

    render(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText(/Receipt #INV-00001/i);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["stock-movements", "store-1"] });
  });

  it("ignores in-flight checkout failure from Store A after switching to Store B", async () => {
    let rejectInvoice!: (err: Error) => void;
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
      if (path === "/stores/store-1/invoices" && opts?.method === "POST") {
        return new Promise((_res, rej) => {
          rejectInvoice = rej;
        });
      }
      return Promise.resolve({});
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await waitFor(() => {
      expect(typeof rejectInvoice).toBe("function");
    });

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store Two" };
    rerender(
      <QueryClientProvider client={qc}>
        <PosCheckoutPage />
      </QueryClientProvider>
    );

    rejectInvoice(new Error("Store A checkout failed"));
    await waitFor(() => {
      expect(screen.queryByText("Store A checkout failed")).not.toBeInTheDocument();
    });
  });

  it("renders store name, timestamp, and itemized lines in ReceiptModal after cash checkout (BUG-17)", async () => {
    const baseImpl = mockApiFetch.getMockImplementation()!;
    mockApiFetch.mockImplementation(async (path: string, opts?: RequestInit) => {
      const res = await baseImpl(path, opts);
      if (path.endsWith("/payments/verify")) {
        const verified = res as { payment: unknown; invoice: Record<string, unknown> };
        return {
          ...verified,
          invoice: {
            ...verified.invoice,
            items: [
              {
                id: "it-1",
                product_id: "prod-1",
                product_name_snapshot: "Organic Tea",
                unit_type_snapshot: "pcs",
                qty: 1,
                unit_price: "1000.00",
                line_total: "1000.00",
              },
            ],
          },
        };
      }
      return res;
    });
    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText(/Receipt #INV-00001/i);
    expect(screen.getByText("Pasaley Mart")).toBeInTheDocument();
    expect(screen.getByText(/Organic Tea x 1/i)).toBeInTheDocument();
    expect(screen.getByText(/Payment Verified/i)).toBeInTheDocument();
  });

  it("blocks checkout when discount exceeds subtotal and rejects whitespace custom items (BUG-18)", async () => {
    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));

    const discountInput = screen.getByLabelText(/Discount \(NPR\)/i);
    const checkoutBtn = screen.getByRole("button", { name: /Checkout & Pay/i });

    fireEvent.change(discountInput, { target: { value: "1500" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Discount cannot exceed subtotal");
    expect(checkoutBtn).toBeDisabled();

    fireEvent.change(discountInput, { target: { value: "100" } });
    expect(screen.queryByText("Discount cannot exceed subtotal")).not.toBeInTheDocument();
    expect(checkoutBtn).not.toBeDisabled();

    // Whitespace-only custom item name is rejected inline
    fireEvent.click(screen.getByRole("button", { name: /\+ Custom Item/i }));
    fireEvent.change(screen.getByPlaceholderText("Item Name"), { target: { value: "   " } });
    fireEvent.change(screen.getByPlaceholderText("Unit Price"), { target: { value: "50" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to Cart" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Item name is required");
    expect(screen.getByText("Add Custom Item")).toBeInTheDocument();
  });

  it("cancels draft invoice if /payments/initiate fails and exposes Retry & Dismiss on terminal payment failure (BUG-18)", async () => {
    let initiateCalls = 0;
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
      if (path === "/stores/store-1/invoices" && opts?.method === "POST") {
        return Promise.resolve({
          id: "inv-draft-1",
          store_id: "store-1",
          invoice_number: "INV-DRAFT-1",
          customer_name: null,
          status: "draft",
          subtotal: "1000.00",
          discount: "0.00",
          total: "1000.00",
          finalized_at: null,
          created_at: "2026-12-01T00:00:00Z",
          items: [],
          payments: [],
        });
      }
      if (path === "/stores/store-1/payments/initiate" && opts?.method === "POST") {
        initiateCalls += 1;
        if (initiateCalls === 1) {
          return Promise.reject(new Error("Gateway unreachable"));
        }
        return Promise.resolve({
          id: "pay-kh-1",
          store_id: "store-1",
          invoice_id: "inv-draft-1",
          provider: "khalti_test",
          provider_ref: "PIDX-1",
          amount: "1000.00",
          status: "initiated",
          qr_payload: null,
          checkout_url: null,
          expires_at: "2026-12-01T00:15:00Z",
          verified_at: null,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      if (path === "/stores/store-1/payments/verify" && opts?.method === "POST") {
        return Promise.reject(new Error("Provider rejected payment"));
      }
      if (path === "/stores/store-1/invoices/inv-draft-1/cancel-draft" && opts?.method === "POST") {
        return Promise.reject(new Error("Cancel endpoint failed"));
      }
      return Promise.resolve({});
    });

    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    // First attempt: /payments/initiate fails -> cancel-draft is called so draft isn't orphaned
    await screen.findByText("Gateway unreachable");
    expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/invoices/inv-draft-1/cancel-draft", {
      method: "POST",
    });

    // Second attempt with Khalti QR -> sandbox verify fails -> modal exposes Retry Payment & Cancel & Dismiss
    const selects = screen.getAllByRole("combobox");
    fireEvent.change(selects[0], { target: { value: "khalti_test" } });
    fireEvent.click(screen.getByRole("button", { name: /Checkout & Pay/i }));

    await screen.findByText(/Pay with Khalti/i);
    fireEvent.click(screen.getByRole("button", { name: "Simulate Failure" }));

    expect(await screen.findByRole("button", { name: "Retry Payment" })).toBeInTheDocument();
    const dismissBtn = screen.getByRole("button", { name: "Cancel & Dismiss" });
    expect(dismissBtn).toBeInTheDocument();

    // Even if cancel-draft fails, Cancel & Dismiss still closes the modal instead of trapping the user
    fireEvent.click(dismissBtn);
    await waitFor(() => {
      expect(screen.queryByText(/Pay with Khalti/i)).not.toBeInTheDocument();
    });
  });

  it("renders descriptive aria-labels on icon-only cart quantity and remove buttons (Low #14)", async () => {
    renderPage();
    fireEvent.click(await screen.findByText("Organic Tea"));

    expect(screen.getByRole("button", { name: "Decrease quantity for Organic Tea" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Increase quantity for Organic Tea" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Organic Tea from cart" })).toBeInTheDocument();
  });
});
