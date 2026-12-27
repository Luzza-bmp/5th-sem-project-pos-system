import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StoreSummary } from "../api/client";
import { AccountingPage } from "./AccountingPage";

const mockApiFetch = vi.fn();
let mockActiveStore: StoreSummary = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  currency_code: "NPR",
  role: "owner",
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

describe("AccountingPage (BUG-16)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "owner",
      theme_color: "#D81B60",
    };
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.endsWith("/accounting/categories") && !opts?.method) {
        return Promise.resolve([
          { id: "cat-exp-1", store_id: "store-1", name: "Rent & Utilities", kind: "expense", description: null },
          { id: "cat-inc-1", store_id: "store-1", name: "Other Income", kind: "income", description: null },
        ]);
      }
      if (path.endsWith("/accounting/accounts")) {
        return Promise.resolve([
          { id: "acc-1", store_id: "store-1", name: "Main Cash Drawer", account_type: "cash", balance: "1000.00", is_default: true },
        ]);
      }
      if (path.endsWith("/accounting/entries") && !opts?.method) {
        return Promise.resolve([]);
      }
      if (path.endsWith("/accounting/entries") && opts?.method === "POST") {
        return Promise.resolve({ id: "ent-1" });
      }
      if (path.endsWith("/accounting/statement")) {
        return Promise.resolve({
          currency_code: "NPR",
          income: { pos_sales: 0, other_income: 0, total_income: 0 },
          expenses: { pos_purchases: 0, operating_expenses: 0, total_expenses: 0 },
          net_profit: 0,
          balance_sheet: { cash_and_bank: 1000, accounts_receivable: 0, accounts_payable: 0, net_position: 1000 },
        });
      }
      return Promise.resolve([]);
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("resets categoryId when switching entryType between Expense and Income", async () => {
    render(<AccountingPage />);

    await screen.findByText("Rent & Utilities");

    const [typeSelect, categorySelect] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    fireEvent.change(categorySelect, { target: { value: "cat-exp-1" } });
    expect(categorySelect.value).toBe("cat-exp-1");

    // Switching entryType to income must clear stale expense categoryId
    fireEvent.change(typeSelect, { target: { value: "income" } });
    expect(categorySelect.value).toBe("");

    fireEvent.change(screen.getByPlaceholderText("Amount"), { target: { value: "250" } });
    fireEvent.change(screen.getByPlaceholderText("Description"), { target: { value: "Service fee" } });
    fireEvent.click(screen.getByRole("button", { name: /Record/i }));

    await waitFor(() => {
      const postCall = mockApiFetch.mock.calls.find(
        (c) => c[0] === "/stores/store-1/accounting/entries" && (c[1] as RequestInit | undefined)?.method === "POST"
      );
      expect(postCall).toBeDefined();
      const body = JSON.parse(postCall![1].body as string);
      expect(body.entry_type).toBe("income");
      expect(body.category_id).toBeNull();
    });
  });

  it("blocks access without accounting:read and does not fetch accounting endpoints", () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "cashier",
      theme_color: "#D81B60",
      permissions: ["product:read", "pos:checkout"],
    };

    render(<AccountingPage />);
    expect(screen.getByText(/You do not have permission to view store accounting records/i)).toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalled();
  });

  it("hides write forms across entries, accounts, and categories for cashier with accounting:read only", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "cashier",
      theme_color: "#D81B60",
      permissions: ["accounting:read"],
    };

    render(<AccountingPage />);
    await screen.findByText(/No income or expense entries recorded yet/i);
    expect(screen.queryByRole("button", { name: /^Record$/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Cash Accounts/i }));
    await screen.findByText("Main Cash Drawer");
    expect(screen.queryByRole("button", { name: /Add Account/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Categories/i }));
    await screen.findByText("Rent & Utilities");
    expect(screen.queryByRole("button", { name: /Add Category/i })).not.toBeInTheDocument();
  });

  it("shows write forms for cashier with custom accounting:write and for owner", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "cashier",
      theme_color: "#D81B60",
      permissions: ["accounting:read", "accounting:write"],
    };

    const { unmount } = render(<AccountingPage />);
    await screen.findByText("Rent & Utilities");
    expect(screen.getByRole("button", { name: /^Record$/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Cash Accounts/i }));
    expect(screen.getByRole("button", { name: /Add Account/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Categories/i }));
    expect(screen.getByRole("button", { name: /Add Category/i })).toBeInTheDocument();

    unmount();

    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "owner",
      theme_color: "#D81B60",
      permissions: [],
    };

    render(<AccountingPage />);
    await screen.findByText("Rent & Utilities");
    expect(screen.getByRole("button", { name: /^Record$/i })).toBeInTheDocument();
  });
});
