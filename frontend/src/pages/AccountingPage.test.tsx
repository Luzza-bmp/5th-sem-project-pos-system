import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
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

function renderAccountingPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <AccountingPage />
    </QueryClientProvider>
  );
  return {
    ...utils,
    queryClient,
    rerenderPage: () =>
      utils.rerender(
        <QueryClientProvider client={queryClient}>
          <AccountingPage />
        </QueryClientProvider>
      ),
  };
}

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
      if (path.includes("/accounting/entries") && !opts?.method) {
        return Promise.resolve([]);
      }
      if (path.includes("/accounting/entries") && opts?.method === "POST") {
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
    renderAccountingPage();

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

    renderAccountingPage();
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

    renderAccountingPage();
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

    const { unmount } = renderAccountingPage();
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

    renderAccountingPage();
    await screen.findByText("Rent & Utilities");
    expect(screen.getByRole("button", { name: /^Record$/i })).toBeInTheDocument();
  });

  it("resets accountId/categoryId on store switch, invalidates caches, and disables Record while pending (H-13, H-14, H-15)", async () => {
    let resolveEntry!: (val: unknown) => void;
    const entryPromise = new Promise((res) => {
      resolveEntry = res;
    });

    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/accounting/categories") {
        return Promise.resolve([{ id: "cat-1", store_id: "store-1", name: "Rent", kind: "expense", description: null }]);
      }
      if (path === "/stores/store-1/accounting/accounts") {
        return Promise.resolve([{ id: "acc-1", store_id: "store-1", name: "Drawer 1", account_type: "cash", balance: "100.00", is_default: true }]);
      }
      if (path === "/stores/store-2/accounting/categories") {
        return Promise.resolve([{ id: "cat-2", store_id: "store-2", name: "Utilities S2", kind: "expense", description: null }]);
      }
      if (path === "/stores/store-2/accounting/accounts") {
        return Promise.resolve([{ id: "acc-2", store_id: "store-2", name: "Bank S2", account_type: "bank", balance: "500.00", is_default: true }]);
      }
      if (path === "/stores/store-2/accounting/entries" && opts?.method === "POST") {
        return entryPromise;
      }
      if (path.includes("/accounting/entries")) return Promise.resolve([]);
      if (path.endsWith("/accounting/statement")) {
        return Promise.resolve({
          currency_code: "NPR",
          income: { pos_sales: 0, other_income: 0, total_income: 0 },
          expenses: { pos_purchases: 0, operating_expenses: 0, total_expenses: 0 },
          net_profit: 0,
          balance_sheet: { cash_and_bank: 0, accounts_receivable: 0, accounts_payable: 0, net_position: 0 },
        });
      }
      return Promise.resolve([]);
    });

    const { queryClient, rerenderPage } = renderAccountingPage();
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    await screen.findByText("Rent");
    const [, catSelect1, accSelect1] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    fireEvent.change(catSelect1, { target: { value: "cat-1" } });
    expect(catSelect1.value).toBe("cat-1");
    expect(accSelect1.value).toBe("acc-1");

    // Switch to store-2
    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerenderPage();

    await screen.findByText("Utilities S2");
    const [, catSelect2, accSelect2] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    expect(catSelect2.value).toBe("");
    expect(accSelect2.value).toBe("acc-2");

    fireEvent.change(screen.getByPlaceholderText("Amount"), { target: { value: "50" } });
    fireEvent.change(screen.getByPlaceholderText("Description"), { target: { value: "Power bill" } });
    const recordBtn = screen.getByRole("button", { name: /^Record$/i });
    fireEvent.click(recordBtn);
    expect(recordBtn).toBeDisabled();
    fireEvent.click(recordBtn);

    const postCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-2/accounting/entries" && (o as RequestInit | undefined)?.method === "POST"
    );
    expect(postCalls).toHaveLength(1);

    resolveEntry({ id: "ent-2" });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^Record$/i })).not.toBeDisabled();
    });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["summary", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["analytics", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["products", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["stock-movements", "store-2"] });
  });

  it("renders loading states, empty category/account states, is_default selection, and tax-excluded P&L", async () => {
    let resolveLoad!: () => void;
    const gate = new Promise<void>((res) => {
      resolveLoad = res;
    });

    mockApiFetch.mockImplementation(async (path: string) => {
      await gate;
      if (path.endsWith("/accounting/categories")) return [];
      if (path.endsWith("/accounting/accounts")) {
        return [
          { id: "acc-1", store_id: "store-1", name: "Petty Cash", account_type: "cash", balance: "100.00", is_default: false },
          { id: "acc-2", store_id: "store-1", name: "Main Bank", account_type: "bank", balance: "500.00", is_default: true },
        ];
      }
      if (path.includes("/accounting/entries")) return [];
      if (path.endsWith("/accounting/statement")) {
        return {
          currency_code: "NPR",
          income: { gross_pos_sales: 1130, tax_collected: 130, pos_sales: 1000, other_income: 0, total_income: 1000 },
          expenses: { pos_purchases: 0, operating_expenses: 0, total_expenses: 0 },
          net_profit: 1000,
          balance_sheet: { cash_and_bank: 600, accounts_receivable: 0, accounts_payable: 0, net_position: 600 },
        };
      }
      return [];
    });

    renderAccountingPage();

    // Loading state on Entries tab
    expect(screen.getByText("Loading entries...")).toBeInTheDocument();

    resolveLoad();
    await screen.findByText("No income or expense entries recorded yet.");

    // Default account (is_default: true) is pre-selected over acc-1
    const [, , accSelect] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    expect(accSelect.value).toBe("acc-2");

    // Empty categories state
    fireEvent.click(screen.getByRole("button", { name: /Categories/i }));
    expect(screen.getByText("No income categories yet.")).toBeInTheDocument();
    expect(screen.getByText("No expense categories yet.")).toBeInTheDocument();

    // Tax-excluded P&L statement
    fireEvent.click(screen.getByRole("button", { name: /Financial Statement/i }));
    expect(screen.getByText("Gross POS Sales")).toBeInTheDocument();
    expect(screen.getByText("Less: Tax Collected")).toBeInTheDocument();
    expect(screen.getByText("POS Sales Income (ex-tax)")).toBeInTheDocument();
  });

  it("displays Category and Cash Account columns and supports Load More pagination", async () => {
    const firstPage = Array.from({ length: 50 }, (_, idx) => ({
      id: `ent-${idx + 1}`,
      store_id: "store-1",
      entry_type: "expense" as const,
      category_id: "cat-exp-1",
      category_name: "Rent & Utilities",
      cash_account_id: "acc-1",
      cash_account_name: "Main Cash Drawer",
      amount: "10.00",
      description: `Entry ${idx + 1}`,
      entry_date: "2027-01-01T10:00:00Z",
    }));

    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/accounting/categories")) return Promise.resolve([]);
      if (path.endsWith("/accounting/accounts")) return Promise.resolve([]);
      if (path.includes("/accounting/entries?limit=50&offset=0")) return Promise.resolve(firstPage);
      if (path.includes("/accounting/entries?limit=50&offset=50")) {
        return Promise.resolve([
          {
            id: "ent-51",
            store_id: "store-1",
            entry_type: "income",
            category_id: "cat-inc-1",
            category_name: "Delivery Income",
            cash_account_id: "acc-2",
            cash_account_name: "Nabil Bank",
            amount: "25.00",
            description: "Entry 51",
            entry_date: "2027-01-01T09:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/accounting/statement")) {
        return Promise.resolve({
          currency_code: "NPR",
          income: { pos_sales: 0, other_income: 0, total_income: 0 },
          cogs: 0,
          gross_profit: 0,
          expenses: { cogs: 0, pos_purchases: 0, operating_expenses: 0, total_expenses: 0 },
          net_profit: 0,
          balance_sheet: { cash_and_bank: 0, accounts_receivable: 0, accounts_payable: 0, net_position: 0 },
        });
      }
      return Promise.resolve([]);
    });

    renderAccountingPage();
    await screen.findByText("Entry 1");
    expect(screen.getAllByText("Rent & Utilities").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Main Cash Drawer").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Load More" }));
    await screen.findByText("Entry 51");
    expect(screen.getByText("Delivery Income")).toBeInTheDocument();
    expect(screen.getByText("Nabil Bank")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load More" })).not.toBeInTheDocument();
  });

  it("clears sticky error banner when Load More retries and succeeds (BUG-36)", async () => {
    const firstPage = Array.from({ length: 50 }, (_, idx) => ({
      id: `ent-${idx + 1}`,
      entry_type: "expense",
      category_id: "cat-1",
      category_name: "Rent",
      cash_account_id: "acc-1",
      cash_account_name: "Cash",
      amount: "10.00",
      description: `Entry ${idx + 1}`,
      entry_date: "2027-01-01T08:00:00Z",
    }));

    let entriesCall = 0;
    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/accounting/categories")) return Promise.resolve([]);
      if (path.endsWith("/accounting/accounts")) return Promise.resolve([]);
      if (path.includes("/accounting/entries?")) {
        entriesCall += 1;
        if (entriesCall === 1) return Promise.resolve(firstPage);
        if (entriesCall === 2) return Promise.reject(new Error("Page 2 failed"));
        return Promise.resolve([]);
      }
      if (path.endsWith("/accounting/statement")) {
        return Promise.resolve({
          currency_code: "NPR",
          income: { pos_sales: 0, other_income: 0, total_income: 0 },
          cogs: 0,
          gross_profit: 0,
          expenses: { cogs: 0, pos_purchases: 0, operating_expenses: 0, total_expenses: 0 },
          net_profit: 0,
          balance_sheet: { cash_and_bank: 0, accounts_receivable: 0, accounts_payable: 0, net_position: 0 },
        });
      }
      return Promise.resolve([]);
    });

    renderAccountingPage();
    await screen.findByText("Entry 1");

    fireEvent.click(screen.getByRole("button", { name: "Load More" }));
    expect(await screen.findByText("Page 2 failed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Load More" }));
    await waitFor(() => {
      expect(screen.queryByText("Page 2 failed")).not.toBeInTheDocument();
    });
  });
});
