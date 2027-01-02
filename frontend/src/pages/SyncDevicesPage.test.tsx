import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SyncDevicesPage } from "./SyncDevicesPage";

const mockApiFetch = vi.fn();
let mockIsOnline = true;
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
    isOnline: mockIsOnline,
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

describe("SyncDevicesPage devices:manage gating and cloud copy", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIsOnline = true;
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#D81B60",
      permissions: ["devices:manage", "reports:read"],
    };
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

  it("hides register and check-in controls for managers without devices:manage", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "manager",
      permissions: ["product:read", "product:write", "reports:read", "audit:read"],
    };

    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    expect(screen.getByText(/Only store owners can register or check in devices/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Register Device/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check In/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save Channel Settings/i })).toBeInTheDocument();
  });

  it("shows register and check-in controls for store owners without misleading offline/LAN claims", async () => {
    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    expect(screen.getByText(/Cloud Devices & Notification Channels/i)).toBeInTheDocument();
    expect(screen.getByText(/Online \(Cloud Connected\)/i)).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByText(/Cloud-connected · Last check-in:/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Register Device/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Check In/i })).toBeInTheDocument();

    expect(screen.queryByText(/Offline-First/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/LAN Sync/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Local Cache Active/i)).not.toBeInTheDocument();
    const emailCheckbox = screen.getByLabelText(/Email Digest Notifications \(Coming soon\)/i) as HTMLInputElement;
    expect(emailCheckbox).toBeDisabled();
    const soundCheckbox = screen.getByLabelText(/POS Sound Alerts/i) as HTMLInputElement;
    expect(soundCheckbox).not.toBeDisabled();
  });

  it("displays offline connection-required status when disconnected", async () => {
    mockIsOnline = false;

    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    expect(screen.getByText(/Offline \(Connection Required\)/i)).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });

  it("registers devices with sync_mode cloud and checks in via cloud sync", async () => {
    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    fireEvent.change(screen.getByPlaceholderText(/Device Name/i), {
      target: { value: "Front Counter" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Register Device/i }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/devices",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            device_name: "Front Counter",
            device_type: "pos_terminal",
            sync_mode: "cloud",
          }),
        })
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /Check In/i }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/devices/dev-1/sync?sync_mode=cloud",
        { method: "POST" }
      );
    });
    expect(await screen.findByText("Device check-in recorded.")).toBeInTheDocument();
  });

  it("saves updated notification channel preferences", async () => {
    const refreshListener = vi.fn();
    window.addEventListener("pasaley:notifications-refresh", refreshListener);

    try {
      render(<SyncDevicesPage />);
      await screen.findByText("Counter 1");

      const txCheckbox = screen.getByLabelText(/Transaction Notifications/i) as HTMLInputElement;
      expect(txCheckbox.checked).toBe(true);
      fireEvent.click(txCheckbox);
      expect(txCheckbox.checked).toBe(false);

      fireEvent.click(screen.getByRole("button", { name: /Save Channel Settings/i }));

      await waitFor(() => {
        expect(mockApiFetch).toHaveBeenCalledWith(
          "/stores/store-1/notifications/preferences",
          expect.objectContaining({
            method: "PUT",
            body: JSON.stringify({
              transaction_alerts: false,
              stock_alerts: true,
              in_app_enabled: true,
              email_enabled: false,
              sound_enabled: true,
            }),
          })
        );
      });
      expect(await screen.findByText("Notification channel settings saved.")).toBeInTheDocument();
      expect(refreshListener).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener("pasaley:notifications-refresh", refreshListener);
    }
  });

  it("renders an error banner when saving notification preferences fails", async () => {
    render(<SyncDevicesPage />);
    await screen.findByText("Counter 1");

    mockApiFetch.mockRejectedValueOnce(new Error("Network error"));
    fireEvent.click(screen.getByRole("button", { name: /Save Channel Settings/i }));

    expect(await screen.findByText("Network error")).toBeInTheDocument();
  });

  it("rejects whitespace-only device names and prevents duplicate registration while pending", async () => {
    let resolvePost!: () => void;
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.endsWith("/devices") && opts?.method === "POST") {
        return new Promise((resolve) => {
          resolvePost = () => resolve({ id: "dev-2" });
        });
      }
      if (path.endsWith("/devices")) {
        return Promise.resolve([]);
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

    render(<SyncDevicesPage />);
    await screen.findByText(/No devices registered yet/i);

    const input = screen.getByPlaceholderText(/Device Name/i);
    fireEvent.change(input, { target: { value: " A " } });
    fireEvent.submit(input.closest("form")!);
    expect(await screen.findByText(/Device name must be at least 2 characters/i)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "  POS 2  " } });
    fireEvent.submit(input.closest("form")!);

    expect(screen.getByRole("button", { name: /Registering\.\.\./i })).toBeDisabled();
    resolvePost?.();
    expect(await screen.findByText("Device registered.")).toBeInTheDocument();
  });

  it("resets form and ignores stale responses on store switch", async () => {
    let resolveStore1Devices!: (v: unknown) => void;
    mockApiFetch.mockImplementation((path: string) => {
      if (path === "/stores/store-1/devices") {
        return new Promise((resolve) => {
          resolveStore1Devices = resolve;
        });
      }
      if (path === "/stores/store-2/devices") {
        return Promise.resolve([
          {
            id: "dev-s2",
            device_name: "Store 2 Terminal",
            device_type: "pos_terminal",
            sync_mode: "cloud",
            is_online: true,
            last_synced_at: "2026-12-15T10:00:00Z",
          },
        ]);
      }
      return Promise.resolve({
        transaction_alerts: true,
        stock_alerts: true,
        in_app_enabled: true,
        email_enabled: false,
        sound_enabled: true,
      });
    });

    const { rerender } = render(<SyncDevicesPage />);
    fireEvent.change(screen.getByPlaceholderText(/Device Name/i), {
      target: { value: "Store 1 Draft" },
    });

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerender(<SyncDevicesPage />);

    await screen.findByText("Store 2 Terminal");
    expect((screen.getByPlaceholderText(/Device Name/i) as HTMLInputElement).value).toBe("");

    resolveStore1Devices?.([
      {
        id: "dev-s1",
        device_name: "Stale Store 1 Terminal",
        device_type: "pos_terminal",
        sync_mode: "cloud",
        is_online: true,
        last_synced_at: "2026-12-15T10:00:00Z",
      },
    ]);
    await waitFor(() => {
      expect(screen.queryByText("Stale Store 1 Terminal")).not.toBeInTheDocument();
    });
    expect((screen.getByPlaceholderText(/Device Name/i) as HTMLInputElement).maxLength).toBe(120);
  });

  it("disables notification checkboxes and Save button until initial preferences load", async () => {
    let resolvePrefs!: (val: unknown) => void;
    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/devices")) return Promise.resolve([]);
      if (path.endsWith("/notifications/preferences")) {
        return new Promise((res) => {
          resolvePrefs = res;
        });
      }
      return Promise.resolve({});
    });

    render(<SyncDevicesPage />);

    const saveBtn = screen.getByRole("button", { name: /Save Channel Settings/i });
    const txCheckbox = screen.getByLabelText(/Transaction Notifications/i) as HTMLInputElement;
    expect(saveBtn).toBeDisabled();
    expect(txCheckbox).toBeDisabled();
    expect(screen.getByText(/Loading notification preferences/i)).toBeInTheDocument();

    resolvePrefs({
      transaction_alerts: false,
      stock_alerts: true,
      in_app_enabled: true,
      email_enabled: false,
      sound_enabled: true,
    });

    await waitFor(() => {
      expect(saveBtn).not.toBeDisabled();
      expect(txCheckbox).not.toBeDisabled();
      expect(txCheckbox.checked).toBe(false);
    });
  });

  it("clears sticky error banner when loadAll retries on store switch or action (BUG-36)", async () => {
    let deviceCalls = 0;
    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/devices")) {
        deviceCalls += 1;
        if (deviceCalls === 1) return Promise.reject(new Error("Devices fetch failed"));
        return Promise.resolve([]);
      }
      return Promise.resolve({
        transaction_alerts: true,
        stock_alerts: true,
        in_app_enabled: true,
        email_enabled: false,
        sound_enabled: true,
      });
    });

    const { rerender } = render(<SyncDevicesPage />);
    expect(await screen.findByText("Devices fetch failed")).toBeInTheDocument();

    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerender(<SyncDevicesPage />);

    await waitFor(() => {
      expect(screen.queryByText("Devices fetch failed")).not.toBeInTheDocument();
    });
  });
});
