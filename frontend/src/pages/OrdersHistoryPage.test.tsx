import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OrdersHistoryPage } from "./OrdersHistoryPage";

const mockApiFetch = vi.fn();
let mockActiveStore: {
  store_id: string;
  store_name: string;
  role: "owner" | "manager" | "cashier";
  currency_code: string;
  theme_color: string;
  permissions?: string[];
} = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  role: "owner",
  currency_code: "NPR",
  theme_color: "#D81B60",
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

const sampleInvoices = [
  {
    id: "inv-1",
    store_id: "store-1",
    invoice_number: "INV-00001",
    customer_name: "Walk-in",
    status: "paid",
    order_type: "sale",
    payment_method: "khalti_test",
    discount: "0.00",
    subtotal: "120.00",
    tax_rate: "0.00",
    tax_amount: "0.00",
    is_tax_inclusive: false,
    total: "120.00",
    notes: "",
    custom_items_json: "{corrupt-json",
    created_at: "2026-12-15T10:00:00Z",
    items: [
      {
        id: "item-1",
        product_id: "prod-1",
        product_name_snapshot: "Tea",
        qty: 1,
        unit_price: "120.00",
        line_total: "120.00",
      },
    ],
  },
];

function renderOrdersPage(initialEntries: string[] = ["/orders"]) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const utils = render(
    <MemoryRouter initialEntries={initialEntries}>
      <QueryClientProvider client={queryClient}>
        <OrdersHistoryPage />
      </QueryClientProvider>
    </MemoryRouter>
  );
  return {
    ...utils,
    queryClient,
    rerenderPage: () =>
      utils.rerender(
        <MemoryRouter initialEntries={initialEntries}>
          <QueryClientProvider client={queryClient}>
            <OrdersHistoryPage />
          </QueryClientProvider>
        </MemoryRouter>
      ),
  };
}

describe("OrdersHistoryPage safety, wrapping, and modal errors", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#D81B60",
    };
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.startsWith("/stores/store-1/invoices?") && !opts?.method) {
        return Promise.resolve(sampleInvoices);
      }
      if (path === "/stores/store-1/invoices/inv-1" && opts?.method === "PATCH") {
        return Promise.reject(new Error("Discount cannot exceed subtotal"));
      }
      if (path === "/stores/store-1/invoices/inv-1/return" && opts?.method === "POST") {
        return Promise.reject(new Error("Return window expired"));
      }
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("renders table cells with nowrap and opens receipt safely when custom_items_json is corrupt (BUG-24, BUG-25)", async () => {
    renderOrdersPage();

    const billCell = await screen.findByText("INV-00001");
    expect(billCell).toHaveStyle({ whiteSpace: "nowrap" });
    expect(screen.getByText("KHALTI_TEST")).toHaveStyle({ whiteSpace: "nowrap" });

    fireEvent.click(screen.getByTitle("View / Print Receipt"));
    expect(await screen.findByText(/Receipt #INV-00001/)).toBeInTheDocument();
    expect(screen.getByText("Tea x 1")).toBeInTheDocument();
  });

  it("renders edit and return errors inside their modals (BUG-26)", async () => {
    renderOrdersPage();

    await screen.findByText("INV-00001");

    fireEvent.click(screen.getByTitle("Edit Order"));
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    const editErr = await screen.findByText("Discount cannot exceed subtotal");
    expect(editErr.closest(".modal-card")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    fireEvent.click(screen.getByTitle("Process Return"));
    fireEvent.change(screen.getByPlaceholderText("Reason for product return..."), {
      target: { value: "Damaged" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Return" }));
    await waitFor(() => {
      const returnErr = screen.getByText("Return window expired");
      expect(returnErr.closest(".modal-card")).not.toBeNull();
    });
  });

  it("filters orders by pending_payment status via server query params (BUG-17)", async () => {
    const pendingInvoice = {
      ...sampleInvoices[0],
      id: "inv-2",
      invoice_number: "INV-00002",
      status: "pending_payment",
    };
    mockApiFetch.mockImplementation((path: string) => {
      if (path.includes("status=pending_payment")) {
        return Promise.resolve([pendingInvoice]);
      }
      if (path.startsWith("/stores/store-1/invoices?")) {
        return Promise.resolve([sampleInvoices[0], pendingInvoice]);
      }
      return Promise.resolve([]);
    });

    renderOrdersPage();
    await screen.findByText("INV-00001");
    expect(screen.getByText("INV-00002")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Filter by status"), {
      target: { value: "pending_payment" },
    });
    await waitFor(() => {
      expect(screen.queryByText("INV-00001")).not.toBeInTheDocument();
    });
    expect(screen.getByText("INV-00002")).toBeInTheDocument();
    expect(mockApiFetch).toHaveBeenCalledWith(
      expect.stringContaining("/stores/store-1/invoices?limit=50&offset=0&status=pending_payment")
    );
  });

  it("hides edit, void, and return actions for cashiers without orders:manage", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read"],
    };
    renderOrdersPage();
    await screen.findByText("INV-00001");

    expect(screen.getByTitle("View / Print Receipt")).toBeInTheDocument();
    expect(screen.queryByTitle("Edit Order")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Void / Cancel Order")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Process Return")).not.toBeInTheDocument();
  });

  it("shows edit, void, and return actions for cashiers granted custom orders:manage", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "reports:read", "orders:manage"],
    };
    renderOrdersPage();
    await screen.findByText("INV-00001");

    expect(screen.getByTitle("Edit Order")).toBeInTheDocument();
    expect(screen.getByTitle("Void / Cancel Order")).toBeInTheDocument();
    expect(screen.getByTitle("Process Return")).toBeInTheDocument();
  });

  it("resets modals/filters on store switch, invalidates caches, and disables Save Changes while pending (H-13, H-14, H-15)", async () => {
    const store2Invoice = {
      ...sampleInvoices[0],
      id: "inv-s2-1",
      store_id: "store-2",
      invoice_number: "INV-S2-001",
    };
    let resolvePatch!: (val: unknown) => void;
    const patchPromise = new Promise((res) => {
      resolvePatch = res;
    });

    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.startsWith("/stores/store-1/invoices?") && !opts?.method) {
        return Promise.resolve(sampleInvoices);
      }
      if (path.startsWith("/stores/store-2/invoices?") && !opts?.method) {
        return Promise.resolve([store2Invoice]);
      }
      if (path === "/stores/store-2/invoices/inv-s2-1" && opts?.method === "PATCH") {
        return patchPromise;
      }
      return Promise.resolve({});
    });

    const { queryClient, rerenderPage } = renderOrdersPage();
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    await screen.findByText("INV-00001");
    fireEvent.click(screen.getByTitle("Edit Order"));
    expect(screen.getByText(/Edit Order INV-00001/)).toBeInTheDocument();

    // Switch to store-2: modal closes and store-2 invoices load
    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerenderPage();

    await screen.findByText("INV-S2-001");
    expect(screen.queryByText(/Edit Order INV-00001/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByTitle("Edit Order"));
    const saveBtn = screen.getByRole("button", { name: "Save Changes" });
    fireEvent.click(saveBtn);
    expect(saveBtn).toBeDisabled();
    fireEvent.click(saveBtn);

    const patchCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-2/invoices/inv-s2-1" && (o as RequestInit | undefined)?.method === "PATCH"
    );
    expect(patchCalls).toHaveLength(1);

    resolvePatch({ ...store2Invoice });

    await waitFor(() => {
      expect(screen.queryByText(/Edit Order INV-S2-001/)).not.toBeInTheDocument();
    });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["summary", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["analytics", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["products", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["stock-movements", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["invoices", "store-2"] });

    // Verify Confirm Return disables while pending and ignores double-click
    let resolveReturn!: (val: unknown) => void;
    const returnPromise = new Promise((res) => {
      resolveReturn = res;
    });
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-2/invoices/inv-s2-1/return" && opts?.method === "POST") return returnPromise;
      if (path.startsWith("/stores/store-2/invoices?") && !opts?.method) return Promise.resolve([store2Invoice]);
      return Promise.resolve({});
    });

    fireEvent.click(screen.getByTitle("Process Return"));
    fireEvent.change(screen.getByPlaceholderText("Reason for product return..."), { target: { value: "Damaged" } });
    const confirmReturnBtn = screen.getByRole("button", { name: "Confirm Return" });
    fireEvent.click(confirmReturnBtn);
    expect(confirmReturnBtn).toBeDisabled();
    fireEvent.click(confirmReturnBtn);

    const returnCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-2/invoices/inv-s2-1/return" && (o as RequestInit | undefined)?.method === "POST"
    );
    expect(returnCalls).toHaveLength(1);

    resolveReturn({ ...store2Invoice, status: "refunded" });
    await waitFor(() => {
      expect(screen.queryByText(/Return Order INV-S2-001/)).not.toBeInTheDocument();
    });
  });

  it("prefills search from ?q= URL parameter, queries server, and resets searchQuery on store switch (L-04, Low #12)", async () => {
    const secondInvoice = {
      ...sampleInvoices[0],
      id: "inv-2",
      invoice_number: "INV-00099",
      customer_name: "Sita Devi",
    };
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/invoices?") && path.includes("q=INV-00099")) {
        return Promise.resolve([secondInvoice]);
      }
      if (path.startsWith("/stores/store-1/invoices?") && path.includes("q=Walk-in")) {
        return Promise.resolve([sampleInvoices[0]]);
      }
      if (path.startsWith("/stores/store-2/invoices?")) {
        return Promise.resolve([]);
      }
      if (path.startsWith("/stores/store-1/invoices")) {
        return Promise.resolve([sampleInvoices[0], secondInvoice]);
      }
      return Promise.resolve([]);
    });

    const { rerenderPage } = renderOrdersPage(["/orders?q=INV-00099"]);

    await screen.findByText("INV-00099");
    expect(screen.queryByText("INV-00001")).not.toBeInTheDocument();
    expect((screen.getByLabelText("Search orders") as HTMLInputElement).value).toBe("INV-00099");

    fireEvent.change(screen.getByLabelText("Search orders"), { target: { value: "Walk-in" } });
    await screen.findByText("INV-00001");
    expect(screen.queryByText("INV-00099")).not.toBeInTheDocument();

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerenderPage();
    await waitFor(() => {
      expect((screen.getByLabelText("Search orders") as HTMLInputElement).value).toBe("");
    });
    expect(await screen.findByText("No orders recorded yet.")).toBeInTheDocument();
  });

  it("disables discount and omits it from PATCH when editing a paid invoice", async () => {
    renderOrdersPage();

    await screen.findByText("INV-00001");
    fireEvent.click(screen.getByTitle("Edit Order"));

    const discountInput = screen.getByPlaceholderText("Discount") as HTMLInputElement;
    expect(discountInput).toBeDisabled();
    expect(screen.getByText(/Discount is locked once payment is initiated or completed/i)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Customer / Supplier name"), {
      target: { value: "Updated Walk-in" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    await waitFor(() => {
      const patchCall = mockApiFetch.mock.calls.find(
        ([p, o]) => p === "/stores/store-1/invoices/inv-1" && (o as RequestInit | undefined)?.method === "PATCH"
      );
      expect(patchCall).toBeDefined();
      const body = JSON.parse(patchCall![1].body as string);
      expect(body).toEqual({
        customer_name: "Updated Walk-in",
        notes: null,
      });
    });
  });

  it("shows loading state while orders are fetching and does not flash No orders found", async () => {
    let resolveFetch!: (val: unknown) => void;
    mockApiFetch.mockImplementation(
      () =>
        new Promise((res) => {
          resolveFetch = res;
        })
    );

    renderOrdersPage();
    expect(screen.getByText("Loading orders...")).toBeInTheDocument();
    expect(screen.queryByText("No orders recorded yet.")).not.toBeInTheDocument();

    resolveFetch([]);
    expect(await screen.findByText("No orders recorded yet.")).toBeInTheDocument();
  });

  it("validates returnReason length and editDiscount/customer_name null normalization", async () => {
    const draftInvoice = {
      ...sampleInvoices[0],
      id: "inv-draft",
      invoice_number: "INV-DRAFT",
      status: "draft",
      subtotal: "120.00",
    };
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.startsWith("/stores/store-1/invoices?") && !opts?.method) {
        return Promise.resolve([sampleInvoices[0], draftInvoice]);
      }
      return Promise.resolve({});
    });

    renderOrdersPage();
    await screen.findByText("INV-DRAFT");

    // 1. Return reason < 2 trimmed chars is rejected client-side
    fireEvent.click(screen.getByTitle("Process Return"));
    fireEvent.change(screen.getByPlaceholderText("Reason for product return..."), {
      target: { value: " a " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Return" }));
    expect(await screen.findByText("Return reason must be at least 2 characters.")).toBeInTheDocument();
    expect(
      mockApiFetch.mock.calls.filter(([p]) => String(p).includes("/return"))
    ).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    // 2. Draft edit: negative discount is rejected client-side; empty customer_name sends null
    const editButtons = screen.getAllByTitle("Edit Order");
    fireEvent.click(editButtons[1]);
    fireEvent.change(screen.getByPlaceholderText("Discount"), { target: { value: "-5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    expect(await screen.findByText("Discount must be a valid non-negative number.")).toBeInTheDocument();
    expect(
      mockApiFetch.mock.calls.filter(([, o]) => (o as RequestInit | undefined)?.method === "PATCH")
    ).toHaveLength(0);

    fireEvent.change(screen.getByPlaceholderText("Discount"), { target: { value: "10" } });
    fireEvent.change(screen.getByPlaceholderText("Customer / Supplier name"), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    await waitFor(() => {
      const patchCall = mockApiFetch.mock.calls.find(
        ([p, o]) => p === "/stores/store-1/invoices/inv-draft" && (o as RequestInit | undefined)?.method === "PATCH"
      );
      expect(patchCall).toBeDefined();
      expect(JSON.parse(patchCall![1].body as string)).toEqual({
        customer_name: null,
        notes: null,
        discount: 10,
      });
    });
  });

  it("uses in-app confirmation modal for voiding orders and supports Load More pagination", async () => {
    const confirmSpy = vi.spyOn(window, "confirm");
    const pageOne = Array.from({ length: 50 }, (_, idx) => ({
      ...sampleInvoices[0],
      id: `inv-${idx + 1}`,
      invoice_number: `INV-${String(idx + 1).padStart(5, "0")}`,
    }));
    const pageTwo = [
      {
        ...sampleInvoices[0],
        id: "inv-51",
        invoice_number: "INV-00051",
      },
    ];

    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.startsWith("/stores/store-1/invoices?") && path.includes("offset=0") && !opts?.method) {
        return Promise.resolve(pageOne);
      }
      if (path.startsWith("/stores/store-1/invoices?") && path.includes("offset=50") && !opts?.method) {
        return Promise.resolve(pageTwo);
      }
      if (path === "/stores/store-1/invoices/inv-1/void" && opts?.method === "POST") {
        return Promise.resolve({ ...pageOne[0], status: "cancelled" });
      }
      return Promise.resolve({});
    });

    renderOrdersPage();
    await screen.findByText("INV-00001");

    const loadMoreBtn = screen.getByRole("button", { name: "Load More Orders" });
    fireEvent.click(loadMoreBtn);
    await screen.findByText("INV-00051");
    expect(screen.queryByRole("button", { name: "Load More Orders" })).not.toBeInTheDocument();

    const voidButtons = screen.getAllByTitle("Void / Cancel Order");
    fireEvent.click(voidButtons[0]);
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(screen.getByText("Void Order INV-00001")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Confirm Void" }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/invoices/inv-1/void", { method: "POST" });
    });
    confirmSpy.mockRestore();
  });

  it("renders ReceiptModal with store name, timestamp, itemized lines, and locks discount for pending orders", async () => {
    mockApiFetch.mockResolvedValueOnce([
      {
        ...sampleInvoices[0],
        id: "inv-pending-1",
        invoice_number: "INV-PEND-1",
        status: "pending",
        custom_items_json: JSON.stringify([{ name: "Gift Wrap", qty: 2, line_total: 100 }]),
        items: [
          {
            id: "it-1",
            product_id: "prod-1",
            product_name_snapshot: "Organic Tea",
            unit_type_snapshot: "pcs",
            qty: 2,
            unit_price: "500.00",
            line_total: "1000.00",
          },
        ],
      },
    ]);

    renderOrdersPage();
    await screen.findByText("INV-PEND-1");

    fireEvent.click(screen.getByTitle("View / Print Receipt"));
    expect(await screen.findByText(/Receipt #INV-PEND-1/)).toBeInTheDocument();
    expect(screen.getByText("Pasaley Mart")).toBeInTheDocument();
    expect(screen.getByText(/Organic Tea x 2/)).toBeInTheDocument();
    expect(screen.getByText(/Gift Wrap \(Custom\) x 2/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    fireEvent.click(screen.getByTitle("Edit Order"));
    expect(screen.getByPlaceholderText("Discount")).toBeDisabled();
  });

  it("renders descriptive aria-labels on icon-only action buttons and clears error banner on retry (BUG-36, Low #14)", async () => {
    mockApiFetch
      .mockRejectedValueOnce(new Error("Orders fetch failed"))
      .mockResolvedValueOnce([
        {
          id: "inv-1",
          invoice_number: "INV-00001",
          order_type: "sale",
          customer_name: "Sita",
          subtotal: "100.00",
          discount: "0.00",
          tax_amount: "0.00",
          total: "100.00",
          status: "paid",
          payment_method: "cash",
          notes: null,
          created_at: "2026-12-15T10:00:00Z",
          items: [],
        },
      ]);

    renderOrdersPage();
    expect(await screen.findByText("Orders fetch failed")).toBeInTheDocument();

    // Trigger reload via status filter change -> error clears before fetch
    fireEvent.change(screen.getByLabelText("Filter by status"), { target: { value: "paid" } });
    await screen.findByText("INV-00001");
    expect(screen.queryByText("Orders fetch failed")).not.toBeInTheDocument();

    expect(screen.getByRole("button", { name: "View or print receipt for INV-00001" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit order INV-00001" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Void or cancel order INV-00001" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Process return for INV-00001" })).toBeInTheDocument();
  });
});
