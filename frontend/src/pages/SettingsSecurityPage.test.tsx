import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsSecurityPage } from "./SettingsSecurityPage";

const mockApiFetch = vi.fn();
const mockRefreshSession = vi.fn();
const mockLockApp = vi.fn();
const mockLogout = vi.fn();

const mockActiveStore = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  theme_color: "#D81B60",
  currency_code: "NPR",
  role: "owner" as const,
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
    mockRefreshSession.mockResolvedValue(undefined);
    mockApiFetch.mockResolvedValue({});
  });

  afterEach(() => {
    cleanup();
  });

  it("populates address, store phone, business category, and tax rate from activeStore", () => {
    render(<SettingsSecurityPage />);

    expect((screen.getByPlaceholderText("Business Category (e.g., Retail & Grocery)") as HTMLInputElement).value).toBe(
      "Retail & Grocery"
    );
    expect((screen.getByPlaceholderText("Store Address") as HTMLInputElement).value).toBe("Durbar Marg, Kathmandu");
    expect((screen.getByPlaceholderText("Store Phone") as HTMLInputElement).value).toBe("9801112222");
    expect((screen.getByLabelText("Default Tax Rate (%)") as HTMLInputElement).value).toBe("13.00");
    expect((screen.getByLabelText("Tax Inclusive Pricing") as HTMLInputElement).checked).toBe(false);
  });

  it("submits updated store profile fields and normalizes empty optional values to null", async () => {
    render(<SettingsSecurityPage />);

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
    render(<SettingsSecurityPage />);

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
    render(<SettingsSecurityPage />);

    expect(screen.getByRole("heading", { name: "Settings & Security" })).toBeInTheDocument();
    expect(screen.queryByText(/Support & Issue Reporting/i)).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Support Email")).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Issue Subject")).not.toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalledWith(expect.stringContaining("/support/tickets"), expect.anything());
    expect(mockApiFetch).not.toHaveBeenCalledWith(expect.stringContaining("/support/tickets"));
  });

  it("syncs profile form fields when user updates after mount (BUG-26)", () => {
    const { rerender } = render(<SettingsSecurityPage />);
    expect((screen.getByPlaceholderText("Full Name") as HTMLInputElement).value).toBe("Store Owner");
    expect((screen.getByPlaceholderText("Phone Number") as HTMLInputElement).value).toBe("9800000000");

    currentUser = { ...mockUser, full_name: "Updated Owner", phone: "9811111111", app_lock_enabled: true };
    rerender(<SettingsSecurityPage />);

    expect((screen.getByPlaceholderText("Full Name") as HTMLInputElement).value).toBe("Updated Owner");
    expect((screen.getByPlaceholderText("Phone Number") as HTMLInputElement).value).toBe("9811111111");
  });

  it("submits current_password when saving PIN settings (BUG-09)", async () => {
    render(<SettingsSecurityPage />);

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
});
