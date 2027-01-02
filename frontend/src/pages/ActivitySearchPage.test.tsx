import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ActivitySearchPage } from "./ActivitySearchPage";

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

describe("ActivitySearchPage filter & pagination (BUG-22)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#D81B60",
    };
    vi.useFakeTimers();
    mockApiFetch.mockImplementation((path: string) => {
      const url = new URL(`http://localhost${path}`);
      const page = Number(url.searchParams.get("page") || "1");
      return Promise.resolve({
        page,
        limit: 15,
        total: 30,
        items: [
          {
            id: `ev-${page}`,
            actor_name: "Owner",
            device_name: "FrontPOS",
            action: "sale",
            summary: `Event page ${page}`,
            created_at: "2026-12-15T10:00:00Z",
          },
        ],
      });
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("debounces typing, resets to page 1, and does not double-fetch on Filter submit", async () => {
    render(<ActivitySearchPage />);

    await act(async () => {
      await Promise.resolve();
    });
    expect(mockApiFetch).toHaveBeenCalledTimes(1);
    expect(mockApiFetch).toHaveBeenLastCalledWith("/stores/store-1/audit?page=1&limit=15");

    // Advance to page 2
    fireEvent.click(screen.getByRole("button", { name: /Next/i }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(mockApiFetch).toHaveBeenLastCalledWith("/stores/store-1/audit?page=2&limit=15");

    // Typing should not fire per keystroke
    const callsBeforeTyping = mockApiFetch.mock.calls.length;
    const input = screen.getByPlaceholderText("Filter by device name...");
    fireEvent.change(input, { target: { value: "F" } });
    fireEvent.change(input, { target: { value: "Fr" } });
    fireEvent.change(input, { target: { value: "Front" } });
    expect(mockApiFetch).toHaveBeenCalledTimes(callsBeforeTyping);

    // Submitting Filter resets page to 1 and fires exactly one request
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(mockApiFetch).toHaveBeenCalledTimes(callsBeforeTyping + 1);
    expect(mockApiFetch).toHaveBeenLastCalledWith("/stores/store-1/audit?page=1&limit=15&device=Front");

    // Advancing timers after immediate submit should not trigger a duplicate fetch
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });
    expect(mockApiFetch).toHaveBeenCalledTimes(callsBeforeTyping + 1);
  });

  it("blocks audit fetch and shows permission notice for cashiers without audit:read", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read"],
    };
    render(<ActivitySearchPage />);
    await act(async () => {
      await Promise.resolve();
    });

    expect(mockApiFetch).not.toHaveBeenCalled();
    expect(screen.getByText(/You do not have permission to view the store audit log/i)).toBeInTheDocument();
  });

  it("fetches audit log for cashiers granted custom audit:read", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout", "reports:read", "audit:read"],
    };
    render(<ActivitySearchPage />);
    await act(async () => {
      await Promise.resolve();
    });

    expect(mockApiFetch).toHaveBeenCalledWith("/stores/store-1/audit?page=1&limit=15");
    expect(screen.getByText("Event page 1")).toBeInTheDocument();
  });

  it("shows loading state, resets on store switch, and ignores stale responses", async () => {
    let resolveStore1!: (v: unknown) => void;
    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/audit")) {
        return new Promise((resolve) => {
          resolveStore1 = resolve;
        });
      }
      return Promise.resolve({
        page: 1,
        limit: 15,
        total: 1,
        items: [
          {
            id: "ev-s2",
            actor_name: "Owner",
            device_name: "Store2POS",
            action: "sale",
            summary: "Store 2 event",
            created_at: "2026-12-15T10:00:00Z",
          },
        ],
      });
    });

    const { rerender } = render(<ActivitySearchPage />);
    expect(screen.getByText("Loading activity...")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Filter by device name..."), {
      target: { value: "Front" },
    });

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerender(<ActivitySearchPage />);

    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByText("Store 2 event")).toBeInTheDocument();
    expect((screen.getByPlaceholderText("Filter by device name...") as HTMLInputElement).value).toBe("");

    resolveStore1?.({
      page: 1,
      limit: 15,
      total: 1,
      items: [
        {
          id: "ev-stale",
          actor_name: "Owner",
          device_name: "OldPOS",
          action: "sale",
          summary: "Stale Store 1 event",
          created_at: "2026-12-15T10:00:00Z",
        },
      ],
    });
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.queryByText("Stale Store 1 event")).not.toBeInTheDocument();
  });

  it("shows distinct empty state when device filter has no matches vs no events recorded", async () => {
    mockApiFetch.mockImplementation(() => {
      return Promise.resolve({ page: 1, limit: 15, total: 0, items: [] });
    });

    render(<ActivitySearchPage />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText(/No audit events recorded yet\./i)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Filter by device name..."), {
      target: { value: "MissingTerminal" },
    });
    fireEvent.submit(screen.getByPlaceholderText("Filter by device name...").closest("form")!);
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByText('No audit events match device "MissingTerminal".')).toBeInTheDocument();
  });

  it("wraps table in .table-wrap and enables flexWrap on pagination controls", async () => {
    const { container } = render(<ActivitySearchPage />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(container.querySelector(".table-wrap table.table")).not.toBeNull();
    const paginationContainer = screen.getByText(/Showing page/i).parentElement;
    expect(paginationContainer?.style.flexWrap).toBe("wrap");
  });
});
