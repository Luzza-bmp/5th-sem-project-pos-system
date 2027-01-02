import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Party, StoreSummary } from "../api/client";
import { PartiesPage } from "./PartiesPage";

const mockApiFetch = vi.fn();
let mockActiveStore: StoreSummary = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  currency_code: "NPR",
  role: "owner",
  theme_color: "#D81B60",
  permissions: ["parties:read", "parties:write"],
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

const sampleParties: Party[] = [
  {
    id: "party-1",
    store_id: "store-1",
    party_type: "supplier",
    name: "Himalayan Distributors",
    phone: "9800000000",
    email: "supply@himalayan.np",
    address: null,
    opening_balance: "0.00",
    receivable_balance: "0.00",
    payable_balance: "450.00",
    notes: null,
    created_at: "2026-12-15T10:00:00Z",
  },
  {
    id: "party-2",
    store_id: "store-1",
    party_type: "customer",
    name: "Asha Kirana",
    phone: "9811111111",
    email: null,
    address: null,
    opening_balance: "0.00",
    receivable_balance: "200.00",
    payable_balance: "0.00",
    notes: null,
    created_at: "2026-12-15T10:00:00Z",
  },
];

function renderPartiesPage(initialEntries: string[] = ["/parties"]) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const utils = render(
    <MemoryRouter initialEntries={initialEntries}>
      <QueryClientProvider client={queryClient}>
        <PartiesPage />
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
            <PartiesPage />
          </QueryClientProvider>
        </MemoryRouter>
      ),
  };
}

describe("PartiesPage permission gating (H-11)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "owner",
      theme_color: "#D81B60",
      permissions: ["parties:read", "parties:write"],
    };
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/parties/summary" && !opts?.method) {
        return Promise.resolve({
          total_receivable: "200.00",
          total_payable: "450.00",
          customer_count: 1,
          supplier_count: 1,
        });
      }
      if (path.startsWith("/stores/store-1/parties?") && !opts?.method) {
        const isCustomer = path.includes("party_type=customer");
        return Promise.resolve(sampleParties.filter((p) => p.party_type === (isCustomer ? "customer" : "supplier")));
      }
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("hides create form, Actions column, and Mark Settled button for cashier without parties:write", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "cashier",
      theme_color: "#D81B60",
      permissions: ["parties:read"],
    };

    renderPartiesPage();
    await screen.findByText("Himalayan Distributors");

    expect(screen.queryByRole("button", { name: /Add Supplier/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Actions/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Mark Settled/i })).not.toBeInTheDocument();
  });

  it("shows create form and Mark Settled button for cashier with custom parties:write", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "cashier",
      theme_color: "#D81B60",
      permissions: ["parties:read", "parties:write"],
    };

    renderPartiesPage();
    await screen.findByText("Himalayan Distributors");

    expect(screen.getByRole("button", { name: /Add Supplier/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Actions/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Mark Settled/i })).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Supplier Name"), { target: { value: "Everest Foods" } });
    fireEvent.click(screen.getByRole("button", { name: /Add Supplier/i }));

    await waitFor(() => {
      const postCall = mockApiFetch.mock.calls.find(
        (c) => c[0] === "/stores/store-1/parties" && (c[1] as RequestInit | undefined)?.method === "POST"
      );
      expect(postCall).toBeDefined();
      const body = JSON.parse(postCall![1].body as string);
      expect(body.name).toBe("Everest Foods");
      expect(body.party_type).toBe("supplier");
    });
  });

  it("shows create form and Mark Settled button for owner even when permissions is empty", async () => {
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "owner",
      theme_color: "#D81B60",
      permissions: [],
    };

    renderPartiesPage();
    await screen.findByText("Himalayan Distributors");

    expect(screen.getByRole("button", { name: /Add Supplier/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Actions/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Mark Settled/i })).toBeInTheDocument();
  });

  it("resets form/list on store switch, invalidates summary, and disables create/settle buttons while pending (H-13, H-14, H-15)", async () => {
    const store2Parties: Party[] = [
      { ...sampleParties[0], id: "party-s2-1", store_id: "store-2", name: "Store 2 Supplier" },
    ];
    let resolveCreate!: (val: unknown) => void;
    const createPromise = new Promise((res) => {
      resolveCreate = res;
    });

    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/parties/summary" && !opts?.method) {
        return Promise.resolve({ total_receivable: "200.00", total_payable: "450.00", customer_count: 1, supplier_count: 1 });
      }
      if (path === "/stores/store-2/parties/summary" && !opts?.method) {
        return Promise.resolve({ total_receivable: "0.00", total_payable: "450.00", customer_count: 0, supplier_count: 1 });
      }
      if (path.startsWith("/stores/store-1/parties?") && !opts?.method) return Promise.resolve(sampleParties.filter((p) => p.party_type === "supplier"));
      if (path.startsWith("/stores/store-2/parties?") && !opts?.method) return Promise.resolve(store2Parties);
      if (path === "/stores/store-2/parties" && opts?.method === "POST") return createPromise;
      return Promise.resolve({});
    });

    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      currency_code: "NPR",
      role: "owner",
      theme_color: "#D81B60",
      permissions: ["parties:read", "parties:write"],
    };

    const { queryClient, rerenderPage } = renderPartiesPage();
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    await screen.findByText("Himalayan Distributors");
    fireEvent.change(screen.getByPlaceholderText("Supplier Name"), { target: { value: "Draft Supplier" } });

    // Switch to store-2
    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerenderPage();

    await screen.findByText("Store 2 Supplier");
    expect((screen.getByPlaceholderText("Supplier Name") as HTMLInputElement).value).toBe("");

    fireEvent.change(screen.getByPlaceholderText("Supplier Name"), { target: { value: "New S2 Supplier" } });
    const addBtn = screen.getByRole("button", { name: /Add Supplier/i });
    fireEvent.click(addBtn);
    expect(addBtn).toBeDisabled();
    fireEvent.click(addBtn);

    const postCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-2/parties" && (o as RequestInit | undefined)?.method === "POST"
    );
    expect(postCalls).toHaveLength(1);

    resolveCreate({ id: "party-s2-2" });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Add Supplier/i })).not.toBeDisabled();
    });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["summary", "store-2"] });

    // Verify Mark Settled disables while pending and ignores double-click
    let resolveSettle!: (val: unknown) => void;
    const settlePromise = new Promise((res) => {
      resolveSettle = res;
    });
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-2/parties/summary" && !opts?.method) {
        return Promise.resolve({ total_receivable: "0.00", total_payable: "0.00", customer_count: 0, supplier_count: 1 });
      }
      if (path === "/stores/store-2/parties/party-s2-1" && opts?.method === "PATCH") return settlePromise;
      if (path.startsWith("/stores/store-2/parties?") && !opts?.method) return Promise.resolve(store2Parties);
      return Promise.resolve({});
    });

    const settleBtn = screen.getByRole("button", { name: /Mark Settled/i });
    fireEvent.click(settleBtn);
    const confirmBtn = screen.getByRole("button", { name: /Confirm Settle/i });
    fireEvent.click(confirmBtn);
    expect(confirmBtn).toBeDisabled();
    fireEvent.click(confirmBtn);

    const patchCalls = mockApiFetch.mock.calls.filter(
      ([p, o]) => p === "/stores/store-2/parties/party-s2-1" && (o as RequestInit | undefined)?.method === "PATCH"
    );
    expect(patchCalls).toHaveLength(1);

    resolveSettle({ ...store2Parties[0], payable_balance: "0.00" });
    await waitFor(() => {
      expect(screen.queryByText("Confirm Settlement")).not.toBeInTheDocument();
    });
  });

  it("resets receivable/payable on tab switch and sends only the active balance field (M-13)", async () => {
    renderPartiesPage();
    await screen.findByText("Himalayan Distributors");

    fireEvent.change(screen.getByPlaceholderText("Payable"), { target: { value: "500" } });
    fireEvent.click(screen.getByRole("button", { name: /Customers/i }));

    expect((screen.getByPlaceholderText("Receivable") as HTMLInputElement).value).toBe("0");
    fireEvent.change(screen.getByPlaceholderText("Customer Name"), { target: { value: "New Customer" } });
    fireEvent.change(screen.getByPlaceholderText("Receivable"), { target: { value: "250" } });
    fireEvent.click(screen.getByRole("button", { name: /Add Customer/i }));

    await waitFor(() => {
      const postCall = mockApiFetch.mock.calls.find(
        ([p, o]) => p === "/stores/store-1/parties" && (o as RequestInit | undefined)?.method === "POST"
      );
      expect(postCall).toBeDefined();
      const body = JSON.parse((postCall![1] as RequestInit).body as string);
      expect(body.party_type).toBe("customer");
      expect(body.receivable_balance).toBe(250);
      expect(body).not.toHaveProperty("payable_balance");
    });

    fireEvent.click(screen.getByRole("button", { name: /Suppliers/i }));
    expect((screen.getByPlaceholderText("Payable") as HTMLInputElement).value).toBe("0");
  });

  it("hides Mark Settled on 0.00 balance and cancels settlement confirmation without PATCH (M-13)", async () => {
    const partiesWithZero: Party[] = [
      { ...sampleParties[0], id: "party-zero", name: "Settled Supplier", payable_balance: "0.00" },
      sampleParties[0],
    ];
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/parties/summary" && !opts?.method) {
        return Promise.resolve({ total_receivable: "0.00", total_payable: "450.00", customer_count: 0, supplier_count: 2 });
      }
      if (path.startsWith("/stores/store-1/parties?") && !opts?.method) return Promise.resolve(partiesWithZero);
      return Promise.resolve({});
    });

    renderPartiesPage();
    await screen.findByText("Settled Supplier");

    expect(screen.getByText("Settled")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Mark Settled/i })).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: /Mark Settled/i }));
    expect(screen.getByText("Confirm Settlement")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Confirm Settlement")).not.toBeInTheDocument();

    const patchCalls = mockApiFetch.mock.calls.filter(
      ([, o]) => (o as RequestInit | undefined)?.method === "PATCH"
    );
    expect(patchCalls).toHaveLength(0);
  });

  it("syncs tab and search filter from ?tab=customer&q= URL params, shows search empty state, and resets on store switch (L-04, Low #12)", async () => {
    const extraCustomer: Party = {
      ...sampleParties[1],
      id: "party-3",
      name: "Bina Store",
      phone: "9822222222",
    };
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/parties/summary" && !opts?.method) {
        return Promise.resolve({ total_receivable: "200.00", total_payable: "450.00", customer_count: 2, supplier_count: 1 });
      }
      if (path.startsWith("/stores/store-1/parties?") && path.includes("q=Asha") && !opts?.method) {
        return Promise.resolve([sampleParties[1]]);
      }
      if (path.startsWith("/stores/store-1/parties?") && path.includes("q=9822") && !opts?.method) {
        return Promise.resolve([extraCustomer]);
      }
      if (path.startsWith("/stores/store-1/parties?") && path.includes("q=NoMatch") && !opts?.method) {
        return Promise.resolve([]);
      }
      if (path.startsWith("/stores/store-2/parties?") && !opts?.method) {
        return Promise.resolve([]);
      }
      if (path.startsWith("/stores/store-1/parties?") && !opts?.method) {
        return Promise.resolve([sampleParties[1], extraCustomer]);
      }
      return Promise.resolve({});
    });

    const { rerenderPage } = renderPartiesPage(["/parties?tab=customer&q=Asha"]);

    await screen.findByText("Asha Kirana");
    expect(screen.queryByText("Bina Store")).not.toBeInTheDocument();
    expect(screen.queryByText("Himalayan Distributors")).not.toBeInTheDocument();
    expect((screen.getByLabelText("Search parties") as HTMLInputElement).value).toBe("Asha");

    fireEvent.change(screen.getByLabelText("Search parties"), { target: { value: "9822" } });
    await screen.findByText("Bina Store");
    expect(screen.queryByText("Asha Kirana")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search parties"), { target: { value: "NoMatch" } });
    await screen.findByText("No matching customers found.");

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerenderPage();
    await waitFor(() => {
      expect((screen.getByLabelText("Search parties") as HTMLInputElement).value).toBe("");
    });
    expect(await screen.findByText("No customers added yet.")).toBeInTheDocument();
  });

  it("shows loading state while fetching, enforces maxLength, and renders KPI totals from /parties/summary", async () => {
    let resolveParties!: (v: Party[]) => void;
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/parties/summary" && !opts?.method) {
        return Promise.resolve({
          total_receivable: "9999.50",
          total_payable: "1234.25",
          customer_count: 250,
          supplier_count: 100,
        });
      }
      if (path.startsWith("/stores/store-1/parties?") && !opts?.method) {
        return new Promise((resolve) => {
          resolveParties = resolve;
        });
      }
      return Promise.resolve({});
    });

    renderPartiesPage();
    expect(screen.getByText("Loading...")).toBeInTheDocument();
    expect((screen.getByPlaceholderText("Email") as HTMLInputElement).type).toBe("email");
    expect((screen.getByPlaceholderText("Supplier Name") as HTMLInputElement).maxLength).toBe(255);
    expect((screen.getByPlaceholderText("Phone") as HTMLInputElement).maxLength).toBe(40);
    expect((screen.getByPlaceholderText("Email") as HTMLInputElement).maxLength).toBe(255);

    resolveParties?.(sampleParties.filter((p) => p.party_type === "supplier"));
    await screen.findByText("Himalayan Distributors");
    expect(await screen.findByText("NPR 9999.50")).toBeInTheDocument();
    expect(screen.getByText("NPR 1234.25")).toBeInTheDocument();
  });

  it("clears sticky error banner when switching tabs or reloading (BUG-36)", async () => {
    let calls = 0;
    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/parties/summary")) {
        return Promise.resolve({ total_receivable: "0.00", total_payable: "0.00" });
      }
      if (path.startsWith("/stores/store-1/parties?")) {
        calls += 1;
        if (calls === 1) return Promise.reject(new Error("Parties load failed"));
        return Promise.resolve([]);
      }
      return Promise.resolve({});
    });

    renderPartiesPage();
    expect(await screen.findByText("Parties load failed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Customers" }));
    await waitFor(() => {
      expect(screen.queryByText("Parties load failed")).not.toBeInTheDocument();
    });
  });
});
