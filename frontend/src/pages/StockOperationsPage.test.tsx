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
      if (path === "/stores/store-1/products") return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve(sampleMovements);
      return Promise.resolve([]);
    });

    render(<StockOperationsPage />);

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
      if (path === "/stores/store-1/products") return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve(sampleMovements);
      return Promise.resolve([]);
    });

    render(<StockOperationsPage />);
    fireEvent.click(screen.getByRole("button", { name: /Movement History/i }));
    await screen.findByText("Initial opening stock");

    fireEvent.change(screen.getByLabelText("Filter by product"), { target: { value: "prod-1" } });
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
      if (path === "/stores/store-1/products") return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path === "/stores/store-1/products/movements?limit=50&offset=0") return Promise.resolve(firstPage);
      if (path === "/stores/store-1/products/movements?limit=50&offset=50") return Promise.resolve(secondPage);
      return Promise.resolve([]);
    });

    render(<StockOperationsPage />);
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
      if (path === "/stores/store-1/products") return Promise.resolve(sampleProducts);
      if (path === "/stores/store-1/products/stock-counts") return Promise.resolve([]);
      if (path.startsWith("/stores/store-1/products/movements")) return Promise.resolve([]);
      return Promise.resolve([]);
    });

    render(<StockOperationsPage />);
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
    mockApiFetch.mockImplementation((path: string) => {
      if (path === "/stores/store-1/products") return Promise.resolve(sampleProducts);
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

    render(<StockOperationsPage />);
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

    render(<StockOperationsPage />);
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

    render(<StockOperationsPage />);
    await screen.findByRole("button", { name: /Stock Indicators/i });

    expect(screen.getByRole("button", { name: /Stock Adjustments/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Physical Stock Count/i }));
    await screen.findByText("Monthly Audit");
    expect(screen.getByRole("button", { name: /Save Physical Count/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reconcile Stock/i })).toBeInTheDocument();
  });
});
