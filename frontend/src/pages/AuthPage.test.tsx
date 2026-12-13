import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthPage } from "./AuthPage";

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: null,
    stores: [],
    activeStore: null,
    loading: false,
    isLocked: false,
    isOnline: true,
    setActiveStoreId: vi.fn(),
    applyAuth: vi.fn(),
    refreshSession: vi.fn(),
    lockApp: vi.fn(),
    unlockApp: vi.fn(),
    logout: vi.fn(),
  }),
}));

describe("AuthPage", () => {
  afterEach(() => {
    cleanup();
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
});
