import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

describe("PartiesPage permission gating (H-11)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/parties" && !opts?.method) {
        return Promise.resolve(sampleParties);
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

    render(<PartiesPage />);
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

    render(<PartiesPage />);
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

    render(<PartiesPage />);
    await screen.findByText("Himalayan Distributors");

    expect(screen.getByRole("button", { name: /Add Supplier/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Actions/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Mark Settled/i })).toBeInTheDocument();
  });
});
