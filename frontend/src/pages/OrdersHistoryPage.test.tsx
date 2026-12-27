import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
    render(<OrdersHistoryPage />);

    const billCell = await screen.findByText("INV-00001");
    expect(billCell).toHaveStyle({ whiteSpace: "nowrap" });
    expect(screen.getByText("KHALTI_TEST")).toHaveStyle({ whiteSpace: "nowrap" });

    fireEvent.click(screen.getByTitle("View / Print Receipt"));
    expect(await screen.findByText(/Receipt #INV-00001/)).toBeInTheDocument();
    expect(screen.getByText("Tea x 1")).toBeInTheDocument();
  });

  it("renders edit and return errors inside their modals (BUG-26)", async () => {
    render(<OrdersHistoryPage />);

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

  it("filters orders by pending_payment status (BUG-17)", async () => {
    mockApiFetch.mockResolvedValueOnce([
      ...sampleInvoices,
      {
        ...sampleInvoices[0],
        id: "inv-2",
        invoice_number: "INV-00002",
        status: "pending_payment",
      },
    ]);

    render(<OrdersHistoryPage />);
    await screen.findByText("INV-00001");
    expect(screen.getByText("INV-00002")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Filter by status"), {
      target: { value: "pending_payment" },
    });
    expect(screen.queryByText("INV-00001")).not.toBeInTheDocument();
    expect(screen.getByText("INV-00002")).toBeInTheDocument();
  });

  it("hides edit, void, and return actions for cashiers without orders:manage", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read"],
    };
    render(<OrdersHistoryPage />);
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
    render(<OrdersHistoryPage />);
    await screen.findByText("INV-00001");

    expect(screen.getByTitle("Edit Order")).toBeInTheDocument();
    expect(screen.getByTitle("Void / Cancel Order")).toBeInTheDocument();
    expect(screen.getByTitle("Process Return")).toBeInTheDocument();
  });
});
