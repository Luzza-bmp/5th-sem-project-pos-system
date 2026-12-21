import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { THEME_STORAGE_KEY } from "../utils/theme";
import { AuthPage } from "./AuthPage";

const mockApiFetch = vi.fn();
const mockRefreshSession = vi.fn();

const mockAuthState: {
  user: { id: string; email: string; full_name: string } | null;
} = {
  user: null,
};

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: mockAuthState.user,
    stores: [],
    activeStore: null,
    loading: false,
    isLocked: false,
    isOnline: true,
    setActiveStoreId: vi.fn(),
    applyAuth: vi.fn(),
    refreshSession: mockRefreshSession,
    lockApp: vi.fn(),
    unlockApp: vi.fn(),
    logout: vi.fn(),
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

describe("AuthPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAuthState.user = null;
    localStorage.clear();
    mockApiFetch.mockResolvedValue({});
    mockRefreshSession.mockResolvedValue(undefined);
  });

  afterEach(() => {
    cleanup();
    localStorage.clear();
    document.documentElement.style.removeProperty("--primary");
    document.documentElement.style.removeProperty("--primary-hover");
    document.documentElement.style.removeProperty("--primary-soft");
    document.documentElement.style.removeProperty("--primary-focus");
  });

  it("renders sign-in form by default and switches to create account tab", () => {
    render(<AuthPage />);

    expect(screen.getByText("Pasaley POS")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("you@gmail.com")).toBeInTheDocument();
    expect(screen.queryByText("Full Name")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    expect(screen.getByText("Full Name")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("")).toHaveAttribute("name", "full_name");
    expect(screen.getByPlaceholderText("you@gmail.com")).toBeInTheDocument();
  });

  it("updates CSS theme variables and persists choice when picking a theme swatch on Sign In", () => {
    render(<AuthPage />);

    const blueSwatch = screen.getByRole("button", { name: "Theme Blue" });
    fireEvent.click(blueSwatch);

    const style = document.documentElement.style;
    expect(style.getPropertyValue("--primary")).toBe("#1E88E5");
    expect(style.getPropertyValue("--primary-hover")).toBe("#1A74C3");
    expect(style.getPropertyValue("--primary-soft")).toBe("rgba(30, 136, 229, 0.12)");
    expect(style.getPropertyValue("--primary-focus")).toBe("rgba(30, 136, 229, 0.18)");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("#1E88E5");
    expect(blueSwatch).toHaveAttribute("aria-pressed", "true");
  });

  it("previews theme live and submits selected theme_color in Store Workspace Setup", async () => {
    mockAuthState.user = {
      id: "user-1",
      email: "owner@pasaley.np",
      full_name: "Store Owner",
    };

    render(<AuthPage />);

    fireEvent.change(screen.getByPlaceholderText("Store name (e.g., Pasaley Kirana)"), {
      target: { value: "Green Mart" },
    });

    const themeSelect = screen.getByLabelText("Store theme color");
    fireEvent.change(themeSelect, { target: { value: "#2E7D32" } });

    expect(document.documentElement.style.getPropertyValue("--primary")).toBe("#2E7D32");
    expect(document.documentElement.style.getPropertyValue("--primary-soft")).toBe("rgba(46, 125, 50, 0.12)");

    fireEvent.click(screen.getByRole("button", { name: "Create Store & Start POS" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores",
        expect.objectContaining({
          method: "POST",
        })
      );
    });

    const postCall = mockApiFetch.mock.calls.find((c) => c[0] === "/stores");
    expect(postCall).toBeDefined();
    const body = JSON.parse(postCall![1].body as string);
    expect(body.theme_color).toBe("#2E7D32");
    expect(body.name).toBe("Green Mart");
    expect(mockRefreshSession).toHaveBeenCalledTimes(1);
  });

  it("shows email verification screen after registration and verifies via token", async () => {
    const mockApplyAuth = vi.fn();
    mockApiFetch
      .mockResolvedValueOnce({
        access_token: "tok-1",
        token_type: "bearer",
        message: "Account created. Please verify your email before logging in.",
        dev_verification_token: "verify-token-1234567890",
        user: {
          id: "user-2",
          email: "newuser@pasaley.np",
          full_name: "New User",
          is_active: true,
          is_verified: false,
          created_at: "2026-12-21T00:00:00Z",
        },
        stores: [],
      })
      .mockResolvedValueOnce({ message: "Email verified successfully." });

    render(<AuthPage />);

    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));
    fireEvent.change(screen.getByPlaceholderText(""), { target: { value: "New User" } });
    fireEvent.change(screen.getByPlaceholderText("you@gmail.com"), {
      target: { value: "newuser@pasaley.np" },
    });
    fireEvent.change(screen.getByPlaceholderText("••••••••"), {
      target: { value: "Password123" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "Create Account" })[1]);

    await waitFor(() => {
      expect(screen.getByText("Verify Your Email")).toBeInTheDocument();
    });

    expect(screen.getByText("verify-token-1234567890")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use Token" }));
    fireEvent.click(screen.getByRole("button", { name: "Verify Email" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/auth/verify-email",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ token: "verify-token-1234567890" }),
        })
      );
    });
    expect(mockApplyAuth).not.toHaveBeenCalled();
  });
});
