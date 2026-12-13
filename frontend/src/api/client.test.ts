import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiFetch,
  getStoredRefreshToken,
  getStoredToken,
  hasPermission,
  monogramColors,
  setStoredRefreshToken,
  setStoredToken,
  StoreSummary,
} from "./client";

function makeStore(overrides: Partial<StoreSummary> = {}): StoreSummary {
  return {
    store_id: "store-1",
    store_name: "Pasaley Store",
    theme_color: "#FF8E00",
    currency_code: "NPR",
    role: "cashier",
    ...overrides,
  };
}

describe("hasPermission", () => {
  it("returns false when no active store is selected", () => {
    expect(hasPermission(null, "pos:checkout")).toBe(false);
  });

  it("always returns true for owner role", () => {
    expect(hasPermission(makeStore({ role: "owner", permissions: [] }), "staff:manage")).toBe(true);
  });

  it("checks permissions list when present", () => {
    const cashier = makeStore({ role: "cashier", permissions: ["product:read", "pos:checkout"] });
    expect(hasPermission(cashier, "pos:checkout")).toBe(true);
    expect(hasPermission(cashier, "accounting:write")).toBe(false);
  });

  it("defaults to true when permissions array is omitted or empty for non-owner", () => {
    expect(hasPermission(makeStore({ role: "manager" }), "product:write")).toBe(true);
    expect(hasPermission(makeStore({ role: "manager", permissions: [] }), "product:write")).toBe(true);
  });
});

describe("monogramColors", () => {
  it("returns deterministic colors regardless of case or surrounding whitespace", () => {
    expect(monogramColors("Pasaley Kirana")).toEqual(monogramColors("  pasaley kirana "));
  });
});

describe("token storage helpers", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("stores and clears access and refresh tokens", () => {
    expect(getStoredToken()).toBeNull();
    expect(getStoredRefreshToken()).toBeNull();

    setStoredToken("access-123");
    setStoredRefreshToken("refresh-456");
    expect(getStoredToken()).toBe("access-123");
    expect(getStoredRefreshToken()).toBe("refresh-456");

    setStoredToken(null);
    setStoredRefreshToken(null);
    expect(getStoredToken()).toBeNull();
    expect(getStoredRefreshToken()).toBeNull();
  });
});

describe("apiFetch", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("attaches Authorization and Content-Type headers when token and body are present", async () => {
    setStoredToken("jwt-token");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    globalThis.fetch = fetchMock;

    const data = await apiFetch<{ ok: boolean }>("/stores", {
      method: "POST",
      body: JSON.stringify({ name: "My Store" }),
    });

    expect(data).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/stores");
    const headers = init.headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer jwt-token");
    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("returns undefined for 204 No Content", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    const result = await apiFetch<void>("/auth/logout", { method: "POST" });
    expect(result).toBeUndefined();
  });

  it("extracts string detail and Pydantic validation detail[0].msg on errors", async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid email or password" }), { status: 401 })
    );
    await expect(apiFetch("/auth/login", { method: "POST" })).rejects.toThrow("Invalid email or password");

    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      new Response(
        JSON.stringify({ detail: [{ msg: "Value error, Password must contain a digit" }] }),
        { status: 422 }
      )
    );
    await expect(apiFetch("/auth/register", { method: "POST" })).rejects.toThrow(
      "Password must contain a digit"
    );
  });

  it("refreshes expired token on 401 and retries once", async () => {
    setStoredToken("expired-access");
    setStoredRefreshToken("valid-refresh");

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Expired" }), { status: 401 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "fresh-access",
            refresh_token: "fresh-refresh",
            token_type: "bearer",
            user: { id: "u1", email: "a@b.com", full_name: "A", is_active: true, created_at: "" },
            stores: [],
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(new Response(JSON.stringify({ items: [1, 2] }), { status: 200 }));

    globalThis.fetch = fetchMock;

    const result = await apiFetch<{ items: number[] }>("/stores/1/products");
    expect(result).toEqual({ items: [1, 2] });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/v1/auth/refresh");
    expect(getStoredToken()).toBe("fresh-access");
    expect(getStoredRefreshToken()).toBe("fresh-refresh");
  });
});
