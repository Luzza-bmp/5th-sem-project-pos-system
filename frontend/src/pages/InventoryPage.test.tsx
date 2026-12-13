import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InventoryPage } from "./InventoryPage";

const mockApiFetch = vi.fn();
let mockActiveStore = {
  store_id: "store-1",
  store_name: "Test Store",
  role: "owner" as const,
  currency_code: "NPR",
  theme_color: "#d97706",
  permissions: ["product:read", "product:write"],
  setup_completed: true,
  tax_rate: 0,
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

function renderInventory() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <InventoryPage />
    </QueryClientProvider>
  );
}

const sampleProducts = [
  {
    id: "prod-1",
    store_id: "store-1",
    name: "E2E Coffee",
    sku: "COF-001",
    category: "General",
    unit_type: "pcs",
    unit_price: "150.00",
    cost_price: "100.00",
    stock_qty: 20,
    low_stock_threshold: 5,
    is_active: true,
    mrp: "180.00",
    photo_url: null,
    variants_json: '["Small","Large"]',
    metadata_json: "Brand: Pasaley",
    is_downloadable: false,
    download_url: null,
    created_at: "2026-12-13T00:00:00Z",
  },
];

describe("InventoryPage", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockActiveStore = {
      store_id: "store-1",
      store_name: "Test Store",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#d97706",
      permissions: ["product:read", "product:write"],
      setup_completed: true,
      tax_rate: 0,
    };
  });

  afterEach(() => {
    cleanup();
  });

  it("opens edit modal with pre-filled values and submits PATCH update", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/products" && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products/prod-1" && options?.method === "PATCH") {
        return Promise.resolve({
          ...sampleProducts[0],
          name: "E2E Coffee Roast",
          unit_price: "165.00",
        });
      }
      return Promise.resolve([]);
    });

    renderInventory();

    const editBtn = await screen.findByRole("button", { name: /Edit/i });
    fireEvent.click(editBtn);

    expect(screen.getByText("Edit Product")).toBeInTheDocument();
    const nameInput = screen.getByLabelText("Product Name") as HTMLInputElement;
    const priceInput = screen.getByLabelText("Selling Price") as HTMLInputElement;
    const variantsInput = screen.getByLabelText("Variants (comma-separated)") as HTMLInputElement;

    expect(nameInput.value).toBe("E2E Coffee");
    expect(priceInput.value).toBe("150.00");
    expect(variantsInput.value).toBe("Small, Large");

    fireEvent.change(nameInput, { target: { value: "E2E Coffee Roast" } });
    fireEvent.change(priceInput, { target: { value: "165" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/products/prod-1",
        expect.objectContaining({
          method: "PATCH",
        })
      );
    });

    const patchCall = mockApiFetch.mock.calls.find(
      ([path, opts]) => path === "/stores/store-1/products/prod-1" && opts?.method === "PATCH"
    );
    expect(patchCall).toBeDefined();
    const parsedBody = JSON.parse((patchCall![1] as RequestInit).body as string);
    expect(parsedBody.name).toBe("E2E Coffee Roast");
    expect(parsedBody.unit_price).toBe(165);
    expect(parsedBody.variants_json).toBe('["Small","Large"]');

    await waitFor(() => {
      expect(screen.queryByText("Edit Product")).not.toBeInTheDocument();
    });
  });

  it("hides Edit button and Actions column for cashier without product:write permission", async () => {
    mockActiveStore = {
      ...mockActiveStore,
      role: "cashier" as unknown as "owner",
      permissions: ["product:read"],
    };
    mockApiFetch.mockResolvedValueOnce(sampleProducts);

    renderInventory();

    await screen.findByText("E2E Coffee");
    expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit/i })).not.toBeInTheDocument();
  });
});
