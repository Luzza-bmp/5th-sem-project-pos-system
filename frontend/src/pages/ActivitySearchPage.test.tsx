import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ActivitySearchPage } from "./ActivitySearchPage";

const mockApiFetch = vi.fn();
const mockActiveStore = {
  store_id: "store-1",
  store_name: "Pasaley Mart",
  role: "owner" as const,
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
});
