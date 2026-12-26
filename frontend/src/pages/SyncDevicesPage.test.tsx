import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SyncDevicesPage } from "./SyncDevicesPage";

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
    isOnline: true,
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

describe("SyncDevicesPage devices:manage gating", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/devices")) {
        return Promise.resolve([
          {
            id: "dev-1",
            device_name: "Counter 1",
            device_type: "pos_terminal",
            sync_mode: "cloud",
            is_online: true,
            last_synced_at: "2026-12-15T10:00:00Z",
          },
        ]);
      }
      if (path.endsWith("/notifications/preferences")) {
        return Promise.resolve({
          transaction_alerts: true,
          stock_alerts: true,
          in_app_enabled: true,
          email_enabled: false,
          sound_enabled: true,
        });
      }
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("hides register and sync controls for managers without devices:manage", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "manager",
      permissions: ["product:read", "product:write", "reports:read", "audit:read"],
    };

    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    expect(screen.getByText(/Only store owners can register or sync devices/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Register Device/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sync Now/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save Channel Settings/i })).toBeInTheDocument();
  });

  it("shows register and sync controls for store owners", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "owner",
      permissions: ["devices:manage", "reports:read"],
    };

    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    expect(screen.getByRole("button", { name: /Register Device/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sync Now/i })).toBeInTheDocument();
  });
});
