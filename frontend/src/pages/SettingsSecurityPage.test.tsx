import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsSecurityPage } from "./SettingsSecurityPage";

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
}

function renderWithQueryClient(ui: React.ReactElement, queryClient = createTestQueryClient()) {
  const result = render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
  return {
    ...result,
    queryClient,
    rerender: (nextUi: React.ReactElement) =>
      result.rerender(<QueryClientProvider client={queryClient}>{nextUi}</QueryClientProvider>),
  };
}

const mockApiFetch = vi.fn();
const mockRefreshSession = vi.fn();
const mockLockApp = vi.fn();
const mockLogout = vi.fn();

let mockActiveStore: {
  store_id: string;
  store_name: string;
  theme_color: string;
  currency_code: string;
  role: "owner" | "manager" | "cashier";
  store_photo_url?: string;
  address?: string;
  phone?: string;
  business_category?: string;
  tax_rate?: string;
  is_tax_inclusive?: boolean;
} = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  theme_color: "#D81B60",
  currency_code: "NPR",
  role: "owner",
  store_photo_url: "https://example.com/logo.png",
  address: "Durbar Marg, Kathmandu",
  phone: "9801112222",
  business_category: "Retail & Grocery",
  tax_rate: "13.00",
  is_tax_inclusive: false,
};

const mockUser = {
  id: "user-1",
  email: "owner@pasaley.np",
  full_name: "Store Owner",
  phone: "9800000000",
  is_active: true,
  app_lock_enabled: false,
  created_at: "2026-12-01T00:00:00Z",
};

let currentUser = { ...mockUser };

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: currentUser,
    activeStore: mockActiveStore,
    refreshSession: mockRefreshSession,
    lockApp: mockLockApp,
    logout: mockLogout,
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

describe("SettingsSecurityPage store profile fields", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    currentUser = { ...mockUser };
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Pasaley Mart",
      theme_color: "#D81B60",
      currency_code: "NPR",
      role: "owner",
      store_photo_url: "https://example.com/logo.png",
      address: "Durbar Marg, Kathmandu",
      phone: "9801112222",
      business_category: "Retail & Grocery",
      tax_rate: "13.00",
      is_tax_inclusive: false,
    };
    mockRefreshSession.mockResolvedValue(undefined);
    mockApiFetch.mockResolvedValue({});
  });

  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("populates address, store phone, business category, and tax rate from activeStore", () => {
    renderWithQueryClient(<SettingsSecurityPage />);

    expect((screen.getByPlaceholderText("Business Category (e.g., Retail & Grocery)") as HTMLInputElement).value).toBe(
      "Retail & Grocery"
    );
    expect((screen.getByPlaceholderText("Store Address") as HTMLInputElement).value).toBe("Durbar Marg, Kathmandu");
    expect((screen.getByPlaceholderText("Store Phone") as HTMLInputElement).value).toBe("9801112222");
    expect((screen.getByLabelText("Default Tax Rate (%)") as HTMLInputElement).value).toBe("13.00");
    expect((screen.getByLabelText("Tax Inclusive Pricing") as HTMLInputElement).checked).toBe(false);
  });

  it("submits updated store profile fields and normalizes empty optional values to null", async () => {
    renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByPlaceholderText("Business Category (e.g., Retail & Grocery)"), {
      target: { value: "Pharmacy" },
    });
    fireEvent.change(screen.getByPlaceholderText("Store Address"), {
      target: { value: "   " },
    });
    fireEvent.change(screen.getByPlaceholderText("Store Phone"), {
      target: { value: "+977-9801234567" },
    });
    fireEvent.change(screen.getByLabelText("Default Tax Rate (%)"), {
      target: { value: "5.5" },
    });
    fireEvent.click(screen.getByLabelText("Tax Inclusive Pricing"));

    fireEvent.click(screen.getByRole("button", { name: /Save Store Settings/i }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1",
        expect.objectContaining({
          method: "PATCH",
        })
      );
    });

    const patchCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores/store-1");
    expect(patchCall).toBeDefined();
    const body = JSON.parse(patchCall![1].body as string);
    expect(body).toEqual({
      name: "Pasaley Mart",
      theme_color: "#D81B60",
      store_photo_url: "https://example.com/logo.png",
      currency_code: "NPR",
      address: null,
      phone: "+977-9801234567",
      business_category: "Pharmacy",
      tax_rate: 5.5,
      is_tax_inclusive: true,
    });
    expect(mockRefreshSession).toHaveBeenCalledTimes(1);
  });

  it("shows validation error and skips PATCH when tax rate is out of range", async () => {
    renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByLabelText("Default Tax Rate (%)"), {
      target: { value: "120" },
    });
    const saveBtn = screen.getByRole("button", { name: /Save Store Settings/i });
    fireEvent.submit(saveBtn.closest("form")!);

    expect(await screen.findByText("Tax rate must be a number between 0 and 100.")).toBeInTheDocument();
    const patchCalls = mockApiFetch.mock.calls.filter((c) => c[0] === "/stores/store-1");
    expect(patchCalls).toHaveLength(0);
  });

  it("does not render Support & Issue Reporting or Support Email and never calls /support/tickets", () => {
    renderWithQueryClient(<SettingsSecurityPage />);

    expect(screen.getByRole("heading", { name: "Settings & Security" })).toBeInTheDocument();
    expect(screen.queryByText(/Support & Issue Reporting/i)).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Support Email")).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Issue Subject")).not.toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalledWith(expect.stringContaining("/support/tickets"), expect.anything());
    expect(mockApiFetch).not.toHaveBeenCalledWith(expect.stringContaining("/support/tickets"));
  });

  it("syncs profile form fields when user updates after mount (BUG-26)", () => {
    const { rerender } = renderWithQueryClient(<SettingsSecurityPage />);
    expect((screen.getByPlaceholderText("Full Name") as HTMLInputElement).value).toBe("Store Owner");
    expect((screen.getByPlaceholderText("Phone Number") as HTMLInputElement).value).toBe("9800000000");

    currentUser = { ...mockUser, full_name: "Updated Owner", phone: "9811111111", app_lock_enabled: true };
    rerender(<SettingsSecurityPage />);

    expect((screen.getByPlaceholderText("Full Name") as HTMLInputElement).value).toBe("Updated Owner");
    expect((screen.getByPlaceholderText("Phone Number") as HTMLInputElement).value).toBe("9811111111");
  });

  it("submits current_password when saving PIN settings (BUG-09)", async () => {
    renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByLabelText("Current Password for PIN"), {
      target: { value: "StrongPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("Set new 4-6 digit PIN"), {
      target: { value: "4321" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save PIN Settings/i }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/auth/pin",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            pin: "4321",
            app_lock_enabled: false,
            current_password: "StrongPass123",
          }),
        })
      );
    });
  });

  it("blocks enabling Application Lock without a PIN and rejects non-4-to-6-digit PINs (M-13)", async () => {
    renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByLabelText("Current Password for PIN"), {
      target: { value: "StrongPass123" },
    });
    const checkbox = screen.getByLabelText("Enable Application Lock") as HTMLInputElement;
    fireEvent.click(checkbox);
    expect(checkbox.checked).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: /Save PIN Settings/i }));
    expect(await screen.findByText("Please enter a 4-6 digit PIN to enable Application Lock.")).toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalledWith("/auth/pin", expect.anything());

    fireEvent.change(screen.getByPlaceholderText("Set new 4-6 digit PIN"), {
      target: { value: "12ab" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save PIN Settings/i }));
    expect(await screen.findByText("PIN must be 4 to 6 digits.")).toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalledWith("/auth/pin", expect.anything());
  });

  it("syncs appLockEnabled checkbox to backend response and shows error if backend keeps it disabled (M-13)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path === "/auth/pin") {
        return Promise.resolve({ ...mockUser, app_lock_enabled: false });
      }
      return Promise.resolve({});
    });

    renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByLabelText("Current Password for PIN"), {
      target: { value: "StrongPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("Set new 4-6 digit PIN"), {
      target: { value: "4321" },
    });
    const checkbox = screen.getByLabelText("Enable Application Lock") as HTMLInputElement;
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole("button", { name: /Save PIN Settings/i }));

    expect(await screen.findByText("Application Lock could not be enabled without a PIN.")).toBeInTheDocument();
    expect(checkbox.checked).toBe(false);
  });

  it("keeps appLockEnabled checked and shows success when backend returns app_lock_enabled: true (M-13)", async () => {
    mockApiFetch.mockImplementation((path: string) => {
      if (path === "/auth/pin") {
        return Promise.resolve({ ...mockUser, app_lock_enabled: true });
      }
      return Promise.resolve({});
    });

    renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByLabelText("Current Password for PIN"), {
      target: { value: "StrongPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("Set new 4-6 digit PIN"), {
      target: { value: "4321" },
    });
    const checkbox = screen.getByLabelText("Enable Application Lock") as HTMLInputElement;
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole("button", { name: /Save PIN Settings/i }));

    expect(await screen.findByText("PIN & App Lock preferences updated.")).toBeInTheDocument();
    expect(checkbox.checked).toBe(true);
  });

  it("shows confirmation and delays logout after password change, with Sign Out Now and unmount guard (L-04)", async () => {
    vi.useFakeTimers();
    mockApiFetch.mockResolvedValue(undefined);
    mockLogout.mockResolvedValue(undefined);

    const { unmount } = renderWithQueryClient(<SettingsSecurityPage />);

    fireEvent.change(screen.getByPlaceholderText("Current Password"), {
      target: { value: "OldPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("New Password (8+ chars, upper, lower, digit)"), {
      target: { value: "NewPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("Confirm New Password"), {
      target: { value: "NewPass123" },
    });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Update Password/i }));
      await Promise.resolve();
    });

    expect(screen.getByText(/Password changed successfully/i)).toBeInTheDocument();
    expect(mockLogout).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Save Store Settings/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Update Profile/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Save PIN Settings/i })).toBeDisabled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(mockLogout).toHaveBeenCalledTimes(1);

    unmount();

    // Test Sign Out Now button and unmount guard
    mockLogout.mockClear();
    const { unmount: unmount2 } = renderWithQueryClient(<SettingsSecurityPage />);
    fireEvent.change(screen.getByPlaceholderText("Current Password"), {
      target: { value: "OldPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("New Password (8+ chars, upper, lower, digit)"), {
      target: { value: "NewPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("Confirm New Password"), {
      target: { value: "NewPass123" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Update Password/i }));
      await Promise.resolve();
    });

    fireEvent.click(screen.getByRole("button", { name: /Sign Out Now/i }));
    expect(mockLogout).toHaveBeenCalledTimes(1);

    // Unmounting after immediate sign-out should not double-call logout
    unmount2();
    expect(mockLogout).toHaveBeenCalledTimes(1);

    // Unmounting while timer is still pending should still execute logout
    mockLogout.mockClear();
    const { unmount: unmount3 } = renderWithQueryClient(<SettingsSecurityPage />);
    fireEvent.change(screen.getByPlaceholderText("Current Password"), {
      target: { value: "OldPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("New Password (8+ chars, upper, lower, digit)"), {
      target: { value: "NewPass123" },
    });
    fireEvent.change(screen.getByPlaceholderText("Confirm New Password"), {
      target: { value: "NewPass123" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Update Password/i }));
      await Promise.resolve();
    });
    expect(mockLogout).not.toHaveBeenCalled();
    unmount3();
    expect(mockLogout).toHaveBeenCalledTimes(1);
  });

  it("disables Store Settings inputs and theme pickers for non-owners without mutating theme", () => {
    mockActiveStore = { ...mockActiveStore, role: "manager", theme_color: "#D81B60" };
    renderWithQueryClient(<SettingsSecurityPage />);

    expect(screen.getByLabelText("Store Name")).toBeDisabled();
    expect(screen.getByLabelText("Business Category")).toBeDisabled();
    expect(screen.getByLabelText("Store Address")).toBeDisabled();
    expect(screen.getByLabelText("Store Phone")).toBeDisabled();
    expect(screen.getByLabelText("Default Tax Rate (%)")).toBeDisabled();
    expect(screen.getByLabelText("Tax Inclusive Pricing")).toBeDisabled();
    expect(screen.getByLabelText("Store Photo URL")).toBeDisabled();
    expect(screen.getByLabelText("Currency")).toBeDisabled();
    expect(screen.getByLabelText("Custom theme color")).toBeDisabled();

    const bluePresetBtn = screen.getByLabelText("Select theme color #1E88E5");
    expect(bluePresetBtn).toBeDisabled();
    fireEvent.click(bluePresetBtn);
    expect(document.documentElement.style.getPropertyValue("--primary")).toBe("#D81B60");
    expect(screen.getByRole("button", { name: /Owner Only/i })).toBeDisabled();
  });

  it("shows pending states on Store & Profile save buttons and clears banners on store switch", async () => {
    let resolveStorePatch!: () => void;
    let resolveProfilePatch!: () => void;
    mockApiFetch.mockImplementation((path: string) => {
      if (path === "/stores/store-1") {
        return new Promise<void>((res) => {
          resolveStorePatch = res;
        });
      }
      if (path === "/auth/profile") {
        return new Promise<void>((res) => {
          resolveProfilePatch = res;
        });
      }
      return Promise.resolve({});
    });

    const { rerender, queryClient } = renderWithQueryClient(<SettingsSecurityPage />);
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    fireEvent.click(screen.getByRole("button", { name: /Save Store Settings/i }));
    const savingStoreBtn = await screen.findByRole("button", { name: "Saving..." });
    expect(savingStoreBtn).toBeDisabled();
    resolveStorePatch();

    expect(await screen.findByText("Store settings & color preferences saved.")).toBeInTheDocument();
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["summary", "store-1"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["analytics", "store-1"] });

    // Same-store refreshSession update must preserve the banner
    mockActiveStore = { ...mockActiveStore };
    rerender(<SettingsSecurityPage />);
    expect(screen.getByText("Store settings & color preferences saved.")).toBeInTheDocument();

    // Profile pending state
    fireEvent.click(screen.getByRole("button", { name: /Update Profile/i }));
    const updatingProfileBtn = await screen.findByRole("button", { name: "Updating..." });
    expect(updatingProfileBtn).toBeDisabled();
    resolveProfilePatch();
    expect(await screen.findByText("Profile updated.")).toBeInTheDocument();

    // Switching store clears banners
    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Second Store" };
    rerender(<SettingsSecurityPage />);
    expect(screen.queryByText("Profile updated.")).not.toBeInTheDocument();
  });

  it("allows safe raster data:image/* store photo URLs, blocks SVG/XSS, and enforces Store Name bounds", async () => {
    mockApiFetch.mockResolvedValue({});
    renderWithQueryClient(<SettingsSecurityPage />);

    const storeNameInput = screen.getByLabelText("Store Name") as HTMLInputElement;
    expect(storeNameInput.minLength).toBe(2);
    expect(storeNameInput.maxLength).toBe(150);

    const photoInput = screen.getByLabelText("Store Photo URL") as HTMLInputElement;
    fireEvent.change(photoInput, { target: { value: "data:image/svg+xml;base64,PHN2Zz4=" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Store Settings/i }));
    expect(
      await screen.findByText("Store Photo URL must be a valid http(s):// URL or raster data:image/* URL.")
    ).toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalled();

    const validDataUrl = "data:image/png;base64,iVBORw0KGgo=";
    fireEvent.change(photoInput, { target: { value: validDataUrl } });
    fireEvent.click(screen.getByRole("button", { name: /Save Store Settings/i }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1",
        expect.objectContaining({ method: "PATCH" })
      );
    });
  });
});
