import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiFetch,
  apiFetchBlob,
  getStoredToken,
  hasPermission,
  monogramColors,
  refreshAuthSession,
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

  it("always returns true for owner role even when permissions are omitted or empty", () => {
    expect(hasPermission(makeStore({ role: "owner" }), "staff:manage")).toBe(true);
    expect(hasPermission(makeStore({ role: "owner", permissions: [] }), "staff:manage")).toBe(true);
  });

  it("checks permissions list when present", () => {
    const cashier = makeStore({ role: "cashier", permissions: ["product:read", "pos:checkout"] });
    expect(hasPermission(cashier, "pos:checkout")).toBe(true);
    expect(hasPermission(cashier, "accounting:write")).toBe(false);
  });

  it("fails closed when permissions array is omitted or empty for non-owner", () => {
    expect(hasPermission(makeStore({ role: "manager" }), "product:write")).toBe(false);
    expect(hasPermission(makeStore({ role: "manager", permissions: [] }), "product:write")).toBe(false);
    expect(hasPermission(makeStore({ role: "cashier" }), "product:read")).toBe(false);
    expect(hasPermission(makeStore({ role: "cashier", permissions: [] }), "product:read")).toBe(false);
  });
});

describe("monogramColors", () => {
  it("returns deterministic colors regardless of case or surrounding whitespace", () => {
    expect(monogramColors("Pasaley Kirana")).toEqual(monogramColors("  pasaley kirana "));
  });
});

function readBlobText(blob: Blob): Promise<string> {
  if (typeof blob.text === "function") {
    return blob.text();
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

describe("token storage helpers", () => {
  beforeEach(() => {
    localStorage.clear();
    setStoredToken(null);
  });

  it("stores access token in memory only and clears legacy localStorage keys", () => {
    expect(getStoredToken()).toBeNull();

    setStoredToken("access-123");
    expect(getStoredToken()).toBe("access-123");
    expect(localStorage.getItem("pasaley_token")).toBeNull();
    expect(localStorage.getItem("pasaley_refresh_token")).toBeNull();

    localStorage.setItem("pasaley_token", "legacy");
    localStorage.setItem("pasaley_refresh_token", "legacy-refresh");
    setStoredToken(null);
    expect(getStoredToken()).toBeNull();
    expect(localStorage.getItem("pasaley_token")).toBeNull();
    expect(localStorage.getItem("pasaley_refresh_token")).toBeNull();
  });
});

describe("apiFetch", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    setStoredToken(null);
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    setStoredToken(null);
    vi.restoreAllMocks();
  });

  it("attaches Authorization, Content-Type, and credentials: include", async () => {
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
    expect(init.credentials).toBe("include");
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

  it("refreshes expired token via HttpOnly cookie on 401 and retries once", async () => {
    setStoredToken("expired-access");

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Expired" }), { status: 401 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "fresh-access",
            refresh_token: null,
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
    expect(fetchMock.mock.calls[1][1].credentials).toBe("include");
    expect(getStoredToken()).toBe("fresh-access");
  });

  it("deduplicates concurrent refreshAuthSession calls into a single /auth/refresh request (BUG-18)", async () => {
    const authPayload = {
      access_token: "deduped-access",
      refresh_token: null,
      token_type: "bearer",
      user: { id: "u1", email: "a@b.com", full_name: "A", is_active: true, created_at: "" },
      stores: [],
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(authPayload), { status: 200 })
    );
    globalThis.fetch = fetchMock;

    const [first, second] = await Promise.all([refreshAuthSession(), refreshAuthSession()]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/auth/refresh");
    expect(first.access_token).toBe("deduped-access");
    expect(second.access_token).toBe("deduped-access");
    expect(getStoredToken()).toBe("deduped-access");
  });

  it("apiFetchBlob attaches credentials, retries on 401, and throws on error responses (BUG-19)", async () => {
    setStoredToken("expired-access");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Expired" }), { status: 401 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "fresh-access",
            refresh_token: null,
            token_type: "bearer",
            user: { id: "u1", email: "a@b.com", full_name: "A", is_active: true, created_at: "" },
            stores: [],
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(new Response("Invoice Number\n", { status: 200, headers: { "Content-Type": "text/csv" } }));
    globalThis.fetch = fetchMock;

    const blob = await apiFetchBlob("/stores/1/reports/export/csv");
    expect(await readBlobText(blob)).toBe("Invoice Number\n");
    expect(blob.type).toContain("text/csv");
    expect(fetchMock.mock.calls[0][1].credentials).toBe("include");
    expect(fetchMock).toHaveBeenCalledTimes(3);

    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid date format" }), { status: 422 })
    );
    await expect(apiFetchBlob("/stores/1/reports/export/csv?period=custom")).rejects.toThrow("Invalid date format");
  });
});
