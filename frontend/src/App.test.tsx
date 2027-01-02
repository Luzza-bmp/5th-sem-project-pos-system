import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { __resetSoundStateForTests } from "./utils/sound";

const mockApiFetch = vi.fn();

const mockAuthState = {
  user: {
    id: "user-1",
    email: "owner@pasaley.np",
    full_name: "Store Owner",
    app_lock_enabled: false,
  },
  stores: [
    {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      role: "owner" as "owner" | "manager" | "cashier",
      currency_code: "NPR",
      theme_color: "#D81B60",
      permissions: ["product:read", "reports:read"],
    },
  ],
  activeStore: {
    store_id: "store-1",
    store_name: "Pasaley Mart",
    role: "owner" as "owner" | "manager" | "cashier",
    currency_code: "NPR",
    theme_color: "#D81B60",
    permissions: ["product:read", "reports:read"],
  },
  loading: false,
  isLocked: false,
  isOnline: true,
  setActiveStoreId: vi.fn(),
  lockApp: vi.fn(),
  unlockApp: vi.fn(),
  logout: vi.fn(),
};

vi.mock("./context/AuthContext", () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useAuth: () => mockAuthState,
}));

vi.mock("./api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

vi.mock("./pages/PosCheckoutPage", () => ({
  PosCheckoutPage: () => <div>POS Page</div>,
}));

vi.mock("./pages/InventoryPage", () => ({
  InventoryPage: () => <div>Inventory Page</div>,
}));

vi.mock("./pages/AiRestockPage", () => ({
  AiRestockPage: () => <div>AI Restock Page</div>,
}));

vi.mock("./pages/SyncDevicesPage", () => ({
  SyncDevicesPage: () => {
    throw new Error("Chunk load failed");
  },
}));

describe("AppShell popovers (BUG-20)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAuthState.isLocked = false;
    mockAuthState.unlockApp = vi.fn();
    mockAuthState.activeStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#D81B60",
      permissions: ["product:read", "reports:read"],
    };
    vi.useFakeTimers();
    mockApiFetch.mockImplementation((path: string) => {
      if (path.includes("/notifications/preferences")) {
        return Promise.resolve({
          transaction_alerts: true,
          stock_alerts: true,
          in_app_enabled: true,
          email_enabled: false,
          sound_enabled: true,
        });
      }
      if (path.includes("/notifications")) {
        return Promise.resolve([
          {
            id: "notif-1",
            title: "Low Stock",
            message: "Tea is low",
            is_read: false,
          },
        ]);
      }
      if (path.includes("/search")) {
        return Promise.resolve({
          products: [{ id: "prod-1", name: "Organic Tea", sku: "TEA-1", unit_price: 100, stock_qty: 5 }],
          invoices: [],
          parties: [],
        });
      }
      return Promise.resolve([]);
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    window.history.pushState({}, "", "/");
    cleanup();
  });

  it("closes notifications when search opens, closes search when notifications open, and closes on Escape & click-outside", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    // Open notifications drawer
    const notifBtn = screen.getByTitle("Notifications");
    fireEvent.click(notifBtn);
    expect(screen.getByText("Notifications")).toBeInTheDocument();

    // Typing in search closes notifications drawer and opens search dropdown
    const searchInput = screen.getByPlaceholderText("Search products, invoices, suppliers...");
    fireEvent.change(searchInput, { target: { value: "Tea" } });
    expect(screen.queryByText("Notifications")).not.toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getByText(/Organic Tea/)).toBeInTheDocument();

    // Opening notifications closes search dropdown
    fireEvent.click(notifBtn);
    expect(screen.getByText("Notifications")).toBeInTheDocument();
    expect(screen.queryByText(/Organic Tea/)).not.toBeInTheDocument();

    // Escape closes notifications
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("Notifications")).not.toBeInTheDocument();

    // Click outside closes open popover
    fireEvent.click(notifBtn);
    expect(screen.getByText("Notifications")).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByText("Notifications")).not.toBeInTheDocument();
  });

  it("awaits logout and resets the URL path to / on Sign Out (BUG-18)", async () => {
    window.history.pushState({}, "", "/inventory");
    mockAuthState.logout.mockResolvedValueOnce(undefined);

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );
    fireEvent.click(screen.getByRole("button", { name: /Sign Out/i }));

    await act(async () => {
      await Promise.resolve();
    });
    expect(mockAuthState.logout).toHaveBeenCalledTimes(1);
    expect(window.location.pathname).toBe("/");
  });

  it("toggles mobile navigation drawer open and closed (BUG-10)", () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    const sidebar = container.querySelector("aside.sidebar")!;
    expect(sidebar).not.toHaveClass("open");

    fireEvent.click(screen.getByLabelText("Open navigation menu"));
    expect(sidebar).toHaveClass("open");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(sidebar).not.toHaveClass("open");

    fireEvent.click(screen.getByLabelText("Open navigation menu"));
    expect(sidebar).toHaveClass("open");
    fireEvent.click(screen.getByLabelText("Close navigation menu"));
    expect(sidebar).not.toHaveClass("open");

    fireEvent.click(screen.getByLabelText("Open navigation menu"));
    expect(sidebar).toHaveClass("open");
    fireEvent.click(container.querySelector(".sidebar-backdrop")!);
    expect(sidebar).not.toHaveClass("open");
  });

  it("hides Activity & Audit nav link without audit:read and shows it when granted", () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    mockAuthState.activeStore = {
      ...mockAuthState.activeStore,
      role: "cashier",
      permissions: ["product:read", "reports:read"],
    };
    const { rerender } = render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );
    expect(screen.queryByRole("link", { name: /Activity & Audit/i })).not.toBeInTheDocument();

    mockAuthState.activeStore = {
      ...mockAuthState.activeStore,
      role: "cashier",
      permissions: ["product:read", "reports:read", "audit:read"],
    };
    rerender(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );
    expect(screen.getByRole("link", { name: /Activity & Audit/i })).toBeInTheDocument();
  });

  it("refreshes notifications and clears badge when pasaley:notifications-refresh is dispatched", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    const notifBtn = screen.getByTitle("Notifications");
    expect(notifBtn).toHaveTextContent("1");

    mockApiFetch.mockImplementation((path: string) => {
      if (path.includes("/notifications")) {
        return Promise.resolve([]);
      }
      return Promise.resolve([]);
    });

    await act(async () => {
      window.dispatchEvent(new CustomEvent("pasaley:notifications-refresh"));
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(notifBtn).not.toHaveTextContent("1");
  });

  it("gates AI Assistant nav link and /ai-restock route by ai:propose permission", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    window.history.pushState({}, "", "/ai-restock");

    // Default cashier without ai:propose: nav link hidden & route redirects to /
    mockAuthState.activeStore = {
      ...mockAuthState.activeStore,
      role: "cashier",
      permissions: ["product:read", "pos:checkout"],
    };
    const { unmount } = render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.queryByRole("link", { name: /AI Assistant/i })).not.toBeInTheDocument();
    expect(screen.queryByText("AI Restock Page")).not.toBeInTheDocument();
    expect(screen.getByText("POS Page")).toBeInTheDocument();
    unmount();

    // Cashier with custom ai:propose: nav link shown & /ai-restock accessible
    window.history.pushState({}, "", "/ai-restock");
    mockAuthState.activeStore = {
      ...mockAuthState.activeStore,
      role: "cashier",
      permissions: ["product:read", "ai:propose"],
    };
    const { unmount: unmount2 } = render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByRole("link", { name: /AI Assistant/i })).toBeInTheDocument();
    expect(screen.getByText("AI Restock Page")).toBeInTheDocument();
    unmount2();

    // Owner (even with permissions: []): nav link shown & /ai-restock accessible
    window.history.pushState({}, "", "/ai-restock");
    mockAuthState.activeStore = {
      ...mockAuthState.activeStore,
      role: "owner",
      permissions: [],
    };
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByRole("link", { name: /AI Assistant/i })).toBeInTheDocument();
    expect(screen.getByText("AI Restock Page")).toBeInTheDocument();
  });

  it("renders RouteErrorBoundary fallback when a lazy route fails to render", async () => {
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      window.history.pushState({}, "", "/sync");
      render(
        <QueryClientProvider client={queryClient}>
          <App />
        </QueryClientProvider>
      );
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(screen.getByText("Failed to load this page.")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Reload page/i })).toBeInTheDocument();
    } finally {
      errSpy.mockRestore();
    }
  });

  it("disables App Lock Unlock button while PIN verification is pending and prevents double-submit (H-15)", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let rejectUnlock!: (err: Error) => void;
    mockAuthState.isLocked = true;
    mockAuthState.unlockApp = vi.fn(
      () =>
        new Promise<void>((_res, rej) => {
          rejectUnlock = rej;
        })
    );

    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    fireEvent.change(screen.getByPlaceholderText("Enter PIN"), { target: { value: "1234" } });
    const unlockBtn = screen.getByRole("button", { name: /^Unlock$/i });
    fireEvent.click(unlockBtn);

    expect(unlockBtn).toBeDisabled();
    fireEvent.click(unlockBtn);
    expect(mockAuthState.unlockApp).toHaveBeenCalledTimes(1);

    await act(async () => {
      rejectUnlock(new Error("Invalid PIN"));
      await Promise.resolve();
    });

    expect(screen.getByText("Invalid PIN")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Unlock$/i })).not.toBeDisabled();
  });

  it("refreshes notifications periodically every 60s and shows an inline error when markAllRead fails (L-03)", async () => {
    let notifFetchCount = 0;
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/notifications" && !opts?.method) {
        notifFetchCount += 1;
        return Promise.resolve([
          {
            id: "notif-1",
            title: "Low Stock",
            message: `Fetch #${notifFetchCount}`,
            is_read: false,
          },
        ]);
      }
      if (path === "/stores/store-1/notifications/read-all" && opts?.method === "POST") {
        return Promise.reject(new Error("Network error marking read"));
      }
      return Promise.resolve([]);
    });

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(notifFetchCount).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(notifFetchCount).toBeGreaterThanOrEqual(2);

    fireEvent.click(screen.getByTitle("Notifications"));
    await act(async () => {
      await Promise.resolve();
    });

    fireEvent.click(screen.getByRole("button", { name: /Mark all read/i }));
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByRole("alert")).toHaveTextContent("Network error marking read");
  });

  it("navigates to filtered /orders and /parties URLs when clicking global search results (L-04)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path.includes("/notifications")) return Promise.resolve([]);
      if (path.includes("/search")) {
        return Promise.resolve({
          products: [],
          invoices: [{ id: "inv-1", invoice_number: "INV-00042", customer_name: "Asha", total: 500, status: "paid" }],
          parties: [{ id: "pt-1", name: "Asha Kirana", party_type: "customer", phone: "9811111111" }],
        });
      }
      return Promise.resolve([]);
    });

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    const searchInput = screen.getByPlaceholderText("Search products, invoices, suppliers...");
    fireEvent.change(searchInput, { target: { value: "Asha" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(screen.getByText(/INV-00042 · NPR 500\.00 \(paid\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/INV-00042/));
    expect(window.location.pathname).toBe("/orders");
    expect(window.location.search).toBe("?q=INV-00042");

    fireEvent.change(searchInput, { target: { value: "Asha" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    fireEvent.click(screen.getByText(/Asha Kirana/));
    expect(window.location.pathname).toBe("/parties");
    expect(window.location.search).toBe("?tab=customer&q=Asha%20Kirana");
  });

  it("renders accessible aria-labels on topbar notification bell, lock button, and store selector", () => {
    mockAuthState.user = { ...mockAuthState.user, app_lock_enabled: true };
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    expect(screen.getByRole("button", { name: /Notifications/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lock app" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Select active store" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Global search" })).toBeInTheDocument();
    mockAuthState.user = { ...mockAuthState.user, app_lock_enabled: false };
  });

  it("renders global search dropdown results as semantic button elements", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockApiFetch.mockImplementation((path: string) => {
      if (path.includes("/search?")) {
        return Promise.resolve({
          products: [{ id: "p1", name: "Wai Wai", stock_qty: 12 }],
          invoices: [{ id: "i1", invoice_number: "INV-100", total: 250, status: "paid" }],
          parties: [{ id: "pt1", name: "Sita Store", party_type: "customer" }],
        });
      }
      return Promise.resolve([]);
    });

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    );

    fireEvent.change(screen.getByRole("textbox", { name: "Global search" }), { target: { value: "Wai" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(screen.getByRole("button", { name: /Wai Wai/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /INV-100/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sita Store/i })).toBeInTheDocument();
  });

  it("plays notification beep only on newly arriving unread alerts when sound_enabled is true", async () => {
    __resetSoundStateForTests();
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
      let poll = 0;
      mockApiFetch.mockImplementation((path: string) => {
        if (path.includes("/notifications/preferences")) {
          return Promise.resolve({
            transaction_alerts: true,
            stock_alerts: true,
            in_app_enabled: true,
            email_enabled: false,
            sound_enabled: true,
          });
        }
        if (path.includes("/notifications")) {
          poll += 1;
          if (poll === 1) {
            return Promise.resolve([
              { id: "n-1", title: "Initial", message: "Initial", is_read: false },
            ]);
          }
          return Promise.resolve([
            { id: "n-2", title: "New Sale", message: "Sale", is_read: false },
            { id: "n-1", title: "Initial", message: "Initial", is_read: false },
          ]);
        }
        return Promise.resolve([]);
      });

      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={queryClient}>
          <App />
        </QueryClientProvider>
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(100);
      });
      expect(poll).toBe(1);
      expect(start).toHaveBeenCalledTimes(0);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_000);
      });
      expect(poll).toBeGreaterThanOrEqual(2);
      expect(start).toHaveBeenCalledTimes(1);
    } finally {
      window.AudioContext = origAudio;
    }
  });
});
