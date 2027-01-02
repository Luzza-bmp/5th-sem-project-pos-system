import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StockMovement, StoreSummary } from "../api/client";
import { StockOperationsPage } from "./StockOperationsPage";

const mockApiFetch = vi.fn();
let mockActiveStore: StoreSummary = {
  store_id: "store-1",
  store_name: "Test Store",
  role: "owner",
  currency_code: "NPR",
  theme_color: "#d97706",
  permissions: ["product:read", "product:write"],
  setup_completed: true,
  tax_rate: 0,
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

const sampleProducts = [
  {
    id: "prod-1",
    store_id: "store-1",
    name: "E2E Coffee",
    sku: "COF-001",
    category: "General",
    unit_type: "pcs",
    unit_price: "150.00",
    cost_price: "100.00",
    stock_qty: 20,
    low_stock_threshold: 5,
    is_active: true,
    created_at: "2026-12-13T00:00:00Z",
  },
  {
    id: "prod-2",
    store_id: "store-1",
    name: "Green Tea",
    sku: "TEA-001",
    category: "General",
    unit_type: "pcs",
    unit_price: "90.00",
    cost_price: "60.00",
    stock_qty: 12,
    low_stock_threshold: 5,
    is_active: true,
    created_at: "2026-12-13T00:00:00Z",
  },
];

const sampleMovements: StockMovement[] = [
  {
    id: "mov-1",
    store_id: "store-1",
    product_id: "prod-1",
    product_name: "E2E Coffee",
    actor_user_id: "user-1",
    actor_name: "Store Owner",
    movement_type: "restock",
    delta_qty: 10,
    balance_after: 22,
    reference_type: "initial_stock",
    reference_id: "prod-1",
    note: "Initial opening stock",
    created_at: "2026-12-15T10:00:00Z",
  },
  {
    id: "mov-2",
    store_id: "store-1",
    product_id: "prod-2",
    product_name: "Green Tea",
    actor_user_id: "user-2",
    actor_name: "Cashier One",
    movement_type: "sale",
    delta_qty: -2,
    balance_after: 10,
    reference_type: "invoice",
    reference_id: "inv-1",
    note: "Sale INV-001",
    created_at: "2026-12-15T11:00:00Z",
  },
];

function renderStockPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <StockOperationsPage />
    </QueryClientProvider>
  );
  return {
    ...utils,
    queryClient,
    rerenderPage: () =>
      utils.rerender(
        <QueryClientProvider client={queryClient}>
          <StockOperationsPage />
        </QueryClientProvider>
      ),
  };
}

describe("StockOperationsPage Movement History", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Test Store",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#d97706",
      permissions: ["product:read", "product:write"],
      setup_completed: true,
      tax_rate: 0,
    };
  });

  afterEach(() => {
    cleanup();
  });

  it("renders movement history rows with product name, delta, balance, actor, and note", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve(sampleMovements);
      return Promise.resolve([]);
    });

    renderStockPage();

    fireEvent.click(screen.getByRole("button", { name: /Movement History/i }));

    await screen.findByText("Initial opening stock");
    expect(screen.getByText("+10")).toBeInTheDocument();
    expect(screen.getByText("-2")).toBeInTheDocument();
    expect(screen.getByText("22")).toBeInTheDocument();
    expect(screen.getByText("10")).toBeInTheDocument();
    expect(screen.getByText("Store Owner")).toBeInTheDocument();
    expect(screen.getByText("Cashier One")).toBeInTheDocument();
    expect(screen.getByText("Sale INV-001")).toBeInTheDocument();
  });

  it("applies product and movement_type filters to the movements API request", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve(sampleMovements);
      return Promise.resolve([]);
    });

    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Movement History/i }));
    await screen.findByText("Initial opening stock");

    const picker = screen.getByRole("combobox", { name: "Filter by product" });
    fireEvent.focus(picker);
    fireEvent.click(await screen.findByRole("option", { name: /E2E Coffee/i }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/products/movements?limit=50&offset=0&product_id=prod-1"
      );
    });

    fireEvent.change(screen.getByLabelText("Filter by movement type"), { target: { value: "sale" } });
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/products/movements?limit=50&offset=0&product_id=prod-1&movement_type=sale"
      );
    });
  });

  it("loads more movements with offset=50 when 50 items are returned", async () => {
    const firstPage: StockMovement[] = Array.from({ length: 50 }, (_, i) => ({
      id: `mov-${i}`,
      store_id: "store-1",
      product_id: "prod-1",
      product_name: "E2E Coffee",
      actor_user_id: "user-1",
      actor_name: "Store Owner",
      movement_type: "adjustment",
      delta_qty: 1,
      balance_after: 50 + i,
      reference_type: "manual_adjustment",
      reference_id: "prod-1",
      note: `Note ${i}`,
      created_at: "2026-12-15T10:00:00Z",
    }));

    const secondPage: StockMovement[] = [
      {
        id: "mov-50",
        store_id: "store-1",
        product_id: "prod-1",
        product_name: "E2E Coffee",
        actor_user_id: "user-1",
        actor_name: "Store Owner",
        movement_type: "adjustment",
        delta_qty: -1,
        balance_after: 49,
        reference_type: "manual_adjustment",
        reference_id: "prod-1",
        note: "Note 50",
        created_at: "2026-12-15T09:00:00Z",
      },
    ];

    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path === "/stores/store-1/products/movements?limit=50&offset=0") return Promise.resolve(firstPage);
      if (path === "/stores/store-1/products/movements?limit=50&offset=50") return Promise.resolve(secondPage);
      return Promise.resolve([]);
    });

    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Movement History/i }));

    const loadMoreBtn = await screen.findByRole("button", { name: /Load More/i });
    expect(loadMoreBtn).toHaveClass("btn", "btn-secondary");
    expect(screen.getByRole("button", { name: /Refresh/i })).toHaveClass("btn", "btn-secondary");
    fireEvent.click(loadMoreBtn);

    await screen.findByText("Note 50");
    expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/products/movements?limit=50&offset=50");
    expect(screen.queryByRole("button", { name: /Load More/i })).not.toBeInTheDocument();
  });

  it("displays empty state when no movements are returned", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });

    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Movement History/i }));

    await screen.findByText("No stock movements found.");
  });
});

describe("StockOperationsPage permission gating (H-11)", () => {
  const sampleCounts = [
    {
      id: "count-1",
      store_id: "store-1",
      title: "Monthly Audit",
      status: "open" as const,
      items_json: "[]",
      notes: null,
      reconciled_at: null,
      created_at: "2026-12-15T10:00:00Z",
    },
  ];

  beforeEach(() => {
    mockApiFetch.mockReset();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Test Store",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#d97706",
      permissions: ["product:read", "product:write"],
      setup_completed: true,
      tax_rate: 0,
    };
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve(sampleCounts);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve(sampleMovements);
      return Promise.resolve([]);
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("hides Stock Adjustments tab and count write actions for cashier without product:write", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Test Store",
      role: "cashier",
      currency_code: "NPR",
      theme_color: "#d97706",
      permissions: ["product:read", "pos:checkout"],
    };

    renderStockPage();
    await screen.findByRole("button", { name: /Stock Indicators/i });

    expect(screen.queryByRole("button", { name: /Stock Adjustments/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));
    await screen.findByText("Monthly Audit");
    expect(screen.getByText(/Read-only access: product:write permission is required/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save Physical Count/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Reconcile Stock/i })).not.toBeInTheDocument();
    expect(screen.getByText("Open")).toBeInTheDocument();
  });

  it("shows Stock Adjustments tab and count write actions for cashier with custom product:write", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Test Store",
      role: "cashier",
      currency_code: "NPR",
      theme_color: "#d97706",
      permissions: ["product:read", "product:write"],
    };

    renderStockPage();
    await screen.findByRole("button", { name: /Stock Indicators/i });

    expect(screen.getByRole("button", { name: /Stock Adjustments/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));
    await screen.findByText("Monthly Audit");
    expect(screen.getByRole("button", { name: /Save Physical Count/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reconcile Stock/i })).toBeInTheDocument();
  });

  it("shows Stock Adjustments tab and count write actions for owner even when permissions is empty", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Test Store",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#d97706",
      permissions: [],
    };

    renderStockPage();
    await screen.findByRole("button", { name: /Stock Indicators/i });

    expect(screen.getByRole("button", { name: /Stock Adjustments/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));
    await screen.findByText("Monthly Audit");
    expect(screen.getByRole("button", { name: /Save Physical Count/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reconcile Stock/i })).toBeInTheDocument();
  });

  it("resets store-scoped state on store switch, invalidates caches, and disables submit buttons while pending (H-13, H-14, H-15)", async () => {
    const store2Products = [
      {
        ...sampleProducts[0],
        id: "prod-s2-1",
        store_id: "store-2",
        name: "Store 2 Sugar",
      },
    ];
    let resolveAdjust!: (val: unknown) => void;
    const adjustPromise = new Promise((res) => {
      resolveAdjust = res;
    });

    let resolveReconcile!: (val: unknown) => void;
    const reconcilePromise = new Promise((res) => {
      resolveReconcile = res;
    });
    const openCount = { id: "cnt-s2-1", store_id: "store-2", title: "S2 Count", status: "open", created_at: "2026-12-15T10:00:00Z" };

    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve(sampleMovements);
      if (path.startsWith("/stores/store-2/products?")) return Promise.resolve(store2Products);
      if (path === "/stores/store-2/products/stock-counts") return Promise.resolve([openCount]);
      if (path.startsWith("/stores/store-2/products/movements")) return Promise.resolve([]);
      if (path === "/stores/store-2/products/prod-s2-1/adjust-stock" && opts?.method === "POST") {
        return adjustPromise;
      }
      if (path === "/stores/store-2/products/stock-counts/cnt-s2-1/reconcile" && opts?.method === "POST") {
        return reconcilePromise;
      }
      return Promise.resolve([]);
    });

    const { queryClient, rerenderPage } = renderStockPage();
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    fireEvent.click(screen.getByRole("button", { name: /Stock Adjustments/i }));
    const picker = screen.getByRole("combobox", { name: "Product to adjust" }) as HTMLInputElement;
    fireEvent.focus(picker);
    fireEvent.click(await screen.findByRole("option", { name: /E2E Coffee/i }));
    expect(picker.value).toContain("E2E Coffee");

    // Switch to store-2: adjustProductId must reset and allow picking store-2's product
    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Second Store" };
    rerenderPage();

    await waitFor(() => {
      expect((screen.getByRole("combobox", { name: "Product to adjust" }) as HTMLInputElement).value).toBe("");
    });
    fireEvent.focus(screen.getByRole("combobox", { name: "Product to adjust" }));
    fireEvent.click(await screen.findByRole("option", { name: /Store 2 Sugar/i }));
    expect((screen.getByRole("combobox", { name: "Product to adjust" }) as HTMLInputElement).value).toContain("Store 2 Sugar");

    // Submit adjustment and verify button is disabled while pending and double-click is ignored
    fireEvent.change(screen.getByPlaceholderText(/Delta quantity/i), { target: { value: "5" } });
    fireEvent.change(screen.getByPlaceholderText(/Reason \/ Note/i), { target: { value: "Restock" } });

    const submitBtn = screen.getByRole("button", { name: /Apply Adjustment/i });
    fireEvent.click(submitBtn);
    expect(submitBtn).toBeDisabled();
    fireEvent.click(submitBtn);

    const adjustCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-2/products/prod-s2-1/adjust-stock" && (o as RequestInit | undefined)?.method === "POST"
    );
    expect(adjustCalls).toHaveLength(1);

    resolveAdjust({ status: "ok" });

    await waitFor(() => {
      expect(screen.getByText("Stock adjusted successfully.")).toBeInTheDocument();
    });
    expect((screen.getByPlaceholderText(/Delta quantity/i) as HTMLInputElement).value).toBe("0");

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["summary", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["analytics", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["products", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["stock-movements", "store-2"] });

    // Verify Reconcile Stock disables while pending and ignores double-click
    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));
    const reconcileBtn = await screen.findByRole("button", { name: /Reconcile Stock/i });
    fireEvent.click(reconcileBtn);
    expect(reconcileBtn).toBeDisabled();
    fireEvent.click(reconcileBtn);

    const reconcileCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) =>
        p === "/stores/store-2/products/stock-counts/cnt-s2-1/reconcile" && (o as RequestInit | undefined)?.method === "POST"
    );
    expect(reconcileCalls).toHaveLength(1);

    resolveReconcile({ status: "reconciled" });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Reconcile Stock/i })).not.toBeDisabled();
    });
  });

  it("blocks stock adjustment when delta is 0, non-integer, note is blank, or no product is selected (M-13)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });

    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Stock Adjustments/i }));
    const picker = screen.getByRole("combobox", { name: "Product to adjust" });
    fireEvent.focus(picker);
    fireEvent.click(await screen.findByRole("option", { name: /E2E Coffee/i }));

    const submitBtn = screen.getByRole("button", { name: /Apply Adjustment/i });
    expect(submitBtn).toBeDisabled();

    fireEvent.change(screen.getByPlaceholderText(/Reason \/ Note/i), { target: { value: "Valid note" } });
    fireEvent.submit(submitBtn.closest("form")!);
    expect(await screen.findByText("Adjustment quantity must be a non-zero whole number.")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/Delta quantity/i), { target: { value: "1.5" } });
    expect(submitBtn).toBeDisabled();
    fireEvent.submit(submitBtn.closest("form")!);
    expect(await screen.findByText("Adjustment quantity must be a non-zero whole number.")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/Delta quantity/i), { target: { value: "5" } });
    expect(submitBtn).not.toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText(/Reason \/ Note/i), { target: { value: "   " } });
    fireEvent.submit(submitBtn.closest("form")!);
    expect(await screen.findByText("Please enter a reason/note (at least 2 characters).")).toBeInTheDocument();

    const adjustCalls = mockApiFetch.mock.calls.filter(([p]) => String(p).includes("/adjust-stock"));
    expect(adjustCalls).toHaveLength(0);
  });

  it("shows empty state in picker and disables submit when products list is empty (M-13)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve([]);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });

    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Stock Adjustments/i }));

    const picker = screen.getByRole("combobox", { name: "Product to adjust" });
    fireEvent.focus(picker);
    expect(await screen.findByText("No matching products found.")).toBeInTheDocument();
    const submitBtn = screen.getByRole("button", { name: /Apply Adjustment/i });
    expect(submitBtn).toBeDisabled();

    fireEvent.submit(submitBtn.closest("form")!);
    expect(await screen.findByText("Please select a product to adjust.")).toBeInTheDocument();
    expect(mockApiFetch.mock.calls.filter(([p]) => String(p).includes("/adjust-stock"))).toHaveLength(0);
  });

  it("wraps Physical Stock Count table inside .table-wrap for mobile horizontal scroll (M-12)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    const { container } = renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));

    await screen.findByText("E2E Coffee");
    const tableWrap = container.querySelector(".table-wrap");
    expect(tableWrap).not.toBeNull();
    expect(tableWrap!.querySelector("table.table")).not.toBeNull();
  });

  it("rejects decimal counted quantities and blank stock count title client-side (BUG-37)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));
    await screen.findByText("E2E Coffee");

    const titleInput = screen.getByPlaceholderText("Stock count session title");
    fireEvent.change(titleInput, { target: { value: " " } });
    fireEvent.click(screen.getByRole("button", { name: /Save Physical Count/i }));
    expect(await screen.findByText("Stock count title must be at least 2 characters.")).toBeInTheDocument();

    fireEvent.change(titleInput, { target: { value: "Valid Count" } });
    const qtyInput = screen.getByLabelText("Counted quantity for E2E Coffee");
    fireEvent.change(qtyInput, { target: { value: "2.5" } });
    expect(await screen.findByText("Invalid")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save Physical Count/i }));
    expect(await screen.findByText("Counted quantities must be non-negative whole numbers.")).toBeInTheDocument();

    const postCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-1/products/stock-counts" && (o as RequestInit | undefined)?.method === "POST"
    );
    expect(postCalls).toHaveLength(0);
  });

  it("displays per-item variances on saved stock count sessions before reconciling (F-39)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?")) return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") {
        return Promise.resolve([
          {
            id: "sc-open-1",
            store_id: "store-1",
            title: "April Audit",
            status: "open",
            items_json: JSON.stringify([
              { product_id: "prod-1", product_name: "E2E Coffee", system_qty: 10, counted_qty: 7, variance: -3 },
            ]),
            notes: null,
            reconciled_at: null,
            created_at: "2026-12-15T10:00:00Z",
          },
          {
            id: "sc-rec-1",
            store_id: "store-1",
            title: "March Audit",
            status: "reconciled",
            items_json: JSON.stringify([
              { product_id: "prod-2", product_name: "Milk Pack", system_qty: 5, counted_qty: 5, variance: 0 },
            ]),
            notes: null,
            reconciled_at: "2026-12-01T10:00:00Z",
            created_at: "2026-12-01T09:00:00Z",
          },
        ]);
      }
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });

    renderStockPage();
    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));

    expect(await screen.findByText("April Audit")).toBeInTheDocument();
    // Open session is auto-expanded showing per-item variance (-3) before Reconcile is clicked
    expect(screen.getByText("-3")).toBeInTheDocument();
    expect(screen.getByText(/1 items · 1 with variance/i)).toBeInTheDocument();

    // Reconciled session is collapsed by default, can be expanded via Preview Variances
    expect(screen.getByText("March Audit")).toBeInTheDocument();
    expect(screen.getByText(/1 items · All matched/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Preview Variances" }));
    expect(await screen.findByText("Milk Pack")).toBeInTheDocument();
  });

  it("clears sticky error banner on movement history refresh and wraps movements table in .table-wrap (BUG-36)", async () => {
    let movCalls = 0;
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products/movements")) {
        movCalls += 1;
        if (movCalls === 1) return Promise.reject(new Error("Movements failed"));
        return Promise.resolve([
          {
            id: "mov-1",
            product_id: "prod-1",
            product_name: "E2E Coffee",
            movement_type: "sale",
            delta_qty: -1,
            balance_after: 9,
            actor_name: "Owner",
            note: "POS sale",
            reference_type: "invoice",
            created_at: "2026-12-15T10:00:00Z",
          },
        ]);
      }
      return Promise.resolve([]);
    });

    const { container } = renderStockPage();
    expect(await screen.findByText("Movements failed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Movement History/i }));
    fireEvent.click(screen.getByRole("button", { name: /Refresh/i }));

    await waitFor(() => {
      expect(screen.queryByText("Movements failed")).not.toBeInTheDocument();
    });
    expect(container.querySelector(".table-wrap")).not.toBeNull();
  });
});
