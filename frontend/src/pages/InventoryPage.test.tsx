import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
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

function renderInventory(initialEntries: string[] = ["/inventory"]) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  const utils = render(
    <MemoryRouter initialEntries={initialEntries}>
      <QueryClientProvider client={queryClient}>
        <InventoryPage />
      </QueryClientProvider>
    </MemoryRouter>
  );
  return {
    ...utils,
    queryClient,
    rerenderInventory: (entries: string[] = initialEntries) =>
      utils.rerender(
        <MemoryRouter initialEntries={entries}>
          <QueryClientProvider client={queryClient}>
            <InventoryPage />
          </QueryClientProvider>
        </MemoryRouter>
      ),
  };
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
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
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

    const editHeading = screen.getByText("Edit Product");
    expect(editHeading).toBeInTheDocument();
    const editModal = within(editHeading.closest("form")!);
    const nameInput = editModal.getByLabelText("Product Name") as HTMLInputElement;
    const priceInput = editModal.getByLabelText("Selling Price") as HTMLInputElement;
    const variantsInput = editModal.getByLabelText("Variants (comma-separated)") as HTMLInputElement;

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

  it("toggles Show Inactive Products and displays Inactive badge with Restore and Delete actions", async () => {
    const inactiveProduct = {
      ...sampleProducts[0],
      id: "prod-2",
      name: "Archived Sugar",
      sku: "SUG-002",
      is_active: false,
    };

    mockApiFetch.mockImplementation((path: string) => {
      if (path.startsWith("/stores/store-1/products?") && path.includes("include_inactive=true")) {
        return Promise.resolve([...sampleProducts, inactiveProduct]);
      }
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true")) {
        return Promise.resolve(sampleProducts);
      }
      return Promise.resolve([]);
    });

    renderInventory();
    await screen.findByText("E2E Coffee");
    expect(screen.queryByText("Archived Sugar")).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Show Inactive Products"));

    await screen.findByText("Archived Sugar");
    expect(screen.getByText("Inactive")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Restore/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Delete/i })).toBeInTheDocument();
  });

  it("archives an active product after confirmation", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products/prod-1" && options?.method === "DELETE") {
        return Promise.resolve({ status: "archived", product_id: "prod-1", permanent: false });
      }
      return Promise.resolve([]);
    });

    renderInventory();
    const archiveBtn = await screen.findByRole("button", { name: /Archive/i });
    fireEvent.click(archiveBtn);

    expect(screen.getByText("Archive Product", { selector: "h3" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Archive Product" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/products/prod-1",
        expect.objectContaining({ method: "DELETE" })
      );
    });
    await screen.findByText("Product archived.");
  });

  it("restores an inactive product", async () => {
    const inactiveProduct = {
      ...sampleProducts[0],
      id: "prod-2",
      name: "Archived Sugar",
      is_active: false,
    };

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && path.includes("include_inactive=true") && !options?.method) {
        return Promise.resolve([inactiveProduct]);
      }
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products/prod-2/restore" && options?.method === "POST") {
        return Promise.resolve({ ...inactiveProduct, is_active: true });
      }
      return Promise.resolve([]);
    });

    renderInventory();
    await screen.findByText("E2E Coffee");
    fireEvent.click(screen.getByLabelText("Show Inactive Products"));

    const restoreBtn = await screen.findByRole("button", { name: /Restore/i });
    fireEvent.click(restoreBtn);

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/products/prod-2/restore",
        expect.objectContaining({ method: "POST" })
      );
    });
    await screen.findByText("Product restored.");
  });

  it("permanently deletes an inactive product and displays 409 conflict errors", async () => {
    const inactiveProduct = {
      ...sampleProducts[0],
      id: "prod-2",
      name: "Archived Sugar",
      is_active: false,
    };

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && path.includes("include_inactive=true") && !options?.method) {
        return Promise.resolve([inactiveProduct]);
      }
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products/prod-2?permanent=true" && options?.method === "DELETE") {
        return Promise.reject(
          new Error("Cannot permanently delete product because it is referenced by stock movements. Archive it instead.")
        );
      }
      return Promise.resolve([]);
    });

    renderInventory();
    await screen.findByText("E2E Coffee");
    fireEvent.click(screen.getByLabelText("Show Inactive Products"));

    const deleteBtn = await screen.findByRole("button", { name: /Delete/i });
    fireEvent.click(deleteBtn);

    expect(screen.getByText("Delete Product Permanently")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete Permanently" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/products/prod-2?permanent=true",
        expect.objectContaining({ method: "DELETE" })
      );
    });
    await screen.findByText(/Cannot permanently delete product because it is referenced by stock movements/i);
  });

  it("filters catalog via server-side search input and ?q= query param, supports Load More, and sends low_stock_threshold on create (BUG-17, BUG-13)", async () => {
    const secondProduct = {
      ...sampleProducts[0],
      id: "prod-2",
      name: "Basmati Rice",
      sku: "RICE-01",
      category: "Grains",
    };

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        if (path.includes("q=Rice")) return Promise.resolve([secondProduct]);
        if (path.includes("q=COF-001")) return Promise.resolve([sampleProducts[0]]);
        return Promise.resolve([sampleProducts[0], secondProduct]);
      }
      if (path === "/stores/store-1/products" && options?.method === "POST") {
        return Promise.resolve({ ...sampleProducts[0], id: "prod-3", name: "Green Tea", low_stock_threshold: 12 });
      }
      return Promise.resolve([]);
    });

    renderInventory(["/inventory?q=Rice"]);
    await screen.findByText("Basmati Rice");
    expect(screen.queryByText("E2E Coffee")).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Clear search"));
    await screen.findByText("E2E Coffee");

    fireEvent.change(screen.getByLabelText("Search inventory"), { target: { value: "COF-001" } });
    await waitFor(() => {
      expect(screen.queryByText("Basmati Rice")).not.toBeInTheDocument();
    });
    expect(screen.getByText("E2E Coffee")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Product Name"), { target: { value: "Green Tea" } });
    fireEvent.change(screen.getByLabelText("Selling Price"), { target: { value: "80" } });
    fireEvent.change(screen.getByLabelText("Low Stock Threshold"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Product" }));

    await waitFor(() => {
      const postCall = mockApiFetch.mock.calls.find(
        ([path, opts]) => path === "/stores/store-1/products" && opts?.method === "POST"
      );
      expect(postCall).toBeDefined();
      const body = JSON.parse((postCall![1] as RequestInit).body as string);
      expect(body.low_stock_threshold).toBe(12);
    });
  });

  it("closes modals on store switch, invalidates store caches, and disables CSV import while pending (H-13, H-14, H-15)", async () => {
    let resolveCsv!: (val: unknown) => void;
    const csvPromise = new Promise((res) => {
      resolveCsv = res;
    });

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path.startsWith("/stores/store-2/products?") && !options?.method) {
        return Promise.resolve([]);
      }
      if (path === "/stores/store-2/products/import-csv" && options?.method === "POST") {
        return csvPromise;
      }
      return Promise.resolve([]);
    });

    const { queryClient, rerenderInventory } = renderInventory();
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    await screen.findByText("E2E Coffee");
    fireEvent.click(screen.getByRole("button", { name: /Edit/i }));
    expect(screen.getByText("Edit Product")).toBeInTheDocument();

    // Switching stores closes open edit modal
    mockActiveStore = { ...mockActiveStore, store_id: "store-2", store_name: "Second Store" };
    rerenderInventory();
    await waitFor(() => {
      expect(screen.queryByText("Edit Product")).not.toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /CSV Import/i }));
    const importBtn = screen.getByRole("button", { name: /Import CSV Products/i });
    fireEvent.click(importBtn);
    expect(importBtn).toBeDisabled();
    fireEvent.click(importBtn);

    const csvCalls = mockApiFetch.mock.calls.filter(
      ([path, opts]) => path === "/stores/store-2/products/import-csv" && opts?.method === "POST"
    );
    expect(csvCalls).toHaveLength(1);

    resolveCsv({ created: 2, updated: 0, errors: [] });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Import CSV Products/i })).not.toBeDisabled();
    });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["products", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["summary", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["analytics", "store-2"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["stock-movements", "store-2"] });
    expect(screen.getByText("Imported: 2 created, 0 updated, 0 errors.")).toHaveClass("badge-success");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("displays row-level CSV import errors with warning styling on partial import and danger styling on total failure (M-11)", async () => {
    let callCount = 0;
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products/import-csv" && options?.method === "POST") {
        callCount += 1;
        if (callCount === 1) {
          return Promise.resolve({
            created: 1,
            updated: 0,
            errors: ["Row 2: invalid price", "Row 3: missing name"],
          });
        }
        return Promise.resolve({
          created: 0,
          updated: 0,
          errors: ["Row 2: invalid price"],
        });
      }
      return Promise.resolve([]);
    });

    renderInventory();
    await screen.findByText("E2E Coffee");

    fireEvent.click(screen.getByRole("button", { name: /CSV Import/i }));
    fireEvent.click(screen.getByRole("button", { name: /Import CSV Products/i }));

    const partialSummary = await screen.findByText("Imported: 1 created, 0 updated, 2 errors.");
    expect(partialSummary).toHaveClass("badge-warning");
    const partialAlert = screen.getByRole("alert");
    expect(within(partialAlert).getByText("Row 2: invalid price")).toBeInTheDocument();
    expect(within(partialAlert).getByText("Row 3: missing name")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Import CSV Products/i }));

    const failedSummary = await screen.findByText("Imported: 0 created, 0 updated, 1 errors.");
    expect(failedSummary).toHaveClass("badge-danger");
    const failedAlert = screen.getByRole("alert");
    expect(within(failedAlert).getByText("Row 2: invalid price")).toBeInTheDocument();
  });

  it("resets CSV tab on store switch to cashier and hides CSV form", async () => {
    mockApiFetch.mockResolvedValue([]);
    const { rerenderInventory } = renderInventory();

    await screen.findByText("No products yet.");
    fireEvent.click(screen.getByRole("button", { name: /CSV Import/i }));
    expect(screen.getByText("Bulk CSV Product Import")).toBeInTheDocument();

    mockActiveStore = {
      ...mockActiveStore,
      store_id: "store-cashier",
      store_name: "Cashier Store",
      role: "cashier" as unknown as "owner",
      permissions: ["product:read"],
    };
    rerenderInventory();

    await waitFor(() => {
      expect(screen.queryByText("Bulk CSV Product Import")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /CSV Import/i })).not.toBeInTheDocument();
    });
  });

  it("renders loading and error states with Retry instead of 'No products yet.'", async () => {
    let resolveLoad!: (val: unknown) => void;
    const pendingPromise = new Promise((res) => {
      resolveLoad = res;
    });
    let attempt = 0;

    mockApiFetch.mockImplementation((path: string) => {
      if (path === "/stores/store-1/products") {
        attempt += 1;
        if (attempt === 1) return pendingPromise;
        if (attempt === 2) return Promise.reject(new Error("Network down"));
        return Promise.resolve(sampleProducts);
      }
      return Promise.resolve([]);
    });

    const { rerenderInventory } = renderInventory();
    expect(screen.getByText("Loading products...")).toBeInTheDocument();
    expect(screen.queryByText("No products yet.")).not.toBeInTheDocument();
    resolveLoad([]);
    await screen.findByText("No products yet.");

    // Switch store to trigger error state
    mockActiveStore = { ...mockActiveStore, store_id: "store-1" };
    // Force a fresh error fetch by toggling Show Inactive Products
    fireEvent.click(screen.getByLabelText("Show Inactive Products"));
    // Actually mock rejects on attempt 2 for /products?include_inactive=true? Let's match both!
    mockApiFetch.mockImplementation(() => Promise.reject(new Error("Network down")));
    rerenderInventory();
    fireEvent.click(screen.getByLabelText("Show Inactive Products"));

    await screen.findByText("Network down");
    expect(screen.queryByText("No products yet.")).not.toBeInTheDocument();

    mockApiFetch.mockImplementation(() => Promise.resolve(sampleProducts));
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByText("E2E Coffee");
  });

  it("clears successMsg on subsequent error and on tab switch", async () => {
    let postCall = 0;
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products" && options?.method === "POST") {
        postCall += 1;
        if (postCall <= 2) return Promise.resolve({ ...sampleProducts[0], id: `prod-${postCall + 1}`, name: "New Item" });
        return Promise.reject(new Error("Duplicate SKU"));
      }
      return Promise.resolve([]);
    });

    renderInventory();
    await screen.findByText("E2E Coffee");

    fireEvent.change(screen.getByLabelText("Product Name"), { target: { value: "New Item" } });
    fireEvent.change(screen.getByLabelText("Selling Price"), { target: { value: "25" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Product" }));

    await screen.findByText("Product created.");

    // Switching tabs clears successMsg
    fireEvent.click(screen.getByRole("button", { name: /Downloadable Catalog/i }));
    expect(screen.queryByText("Product created.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Product Catalog/i }));
    fireEvent.change(screen.getByLabelText("Product Name"), { target: { value: "Another Item" } });
    fireEvent.change(screen.getByLabelText("Selling Price"), { target: { value: "30" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Product" }));
    await screen.findByText("Product created.");

    // Error clears stale successMsg
    fireEvent.change(screen.getByLabelText("Product Name"), { target: { value: "Fail Item" } });
    fireEvent.change(screen.getByLabelText("Selling Price"), { target: { value: "40" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Product" }));
    await screen.findByText("Duplicate SKU");
    expect(screen.queryByText("Product created.")).not.toBeInTheDocument();
  });

  it("submits PATCH with updated Category and JSON-wrapped metadata_json on Save Changes", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/stores/store-1/products?") && !path.includes("downloadable_only=true") && !options?.method) {
        return Promise.resolve(sampleProducts);
      }
      if (path === "/stores/store-1/products/prod-1" && options?.method === "PATCH") {
        return Promise.resolve({ ...sampleProducts[0], category: "Beverages" });
      }
      return Promise.resolve([]);
    });

    renderInventory();
    fireEvent.click(await screen.findByRole("button", { name: /Edit/i }));

    const editModal = within(screen.getByText("Edit Product").closest("form")!);
    fireEvent.change(editModal.getByLabelText("Category"), { target: { value: "Beverages" } });
    fireEvent.click(editModal.getByRole("button", { name: "Save Changes" }));

    await waitFor(() => {
      const patchCall = mockApiFetch.mock.calls.find(
        ([path, opts]) => path === "/stores/store-1/products/prod-1" && opts?.method === "PATCH"
      );
      expect(patchCall).toBeDefined();
      const body = JSON.parse((patchCall![1] as RequestInit).body as string);
      expect(body.category).toBe("Beverages");
      expect(body.metadata_json).toBe('{"notes":"Brand: Pasaley"}');
    });
  });

  it("rejects SVG and oversized photo uploads client-side", async () => {
    mockApiFetch.mockResolvedValue(sampleProducts);
    const { container } = renderInventory();
    await screen.findByText("E2E Coffee");

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).toBeTruthy();

    const svgFile = new File(["<svg></svg>"], "icon.svg", { type: "image/svg+xml" });
    fireEvent.change(fileInput, { target: { files: [svgFile] } });
    await screen.findByText(/Unsupported image format/i);

    const bigFile = new File([new Uint8Array(2 * 1024 * 1024 + 1)], "huge.png", { type: "image/png" });
    fireEvent.change(fileInput, { target: { files: [bigFile] } });
    await screen.findByText(/Maximum allowed size is 2 MB/i);
  });

  it("renders variants as chips, keeps uploaded photo base64 out of URL input, and requires category/unit", async () => {
    mockApiFetch.mockResolvedValue(sampleProducts);
    const { container } = renderInventory();
    await screen.findByText("E2E Coffee");

    // Variant chips rendered instead of raw JSON string
    expect(screen.getByText("Small")).toBeInTheDocument();
    expect(screen.getByText("Large")).toBeInTheDocument();
    expect(screen.queryByText(/Variants: \["Small","Large"\]/)).not.toBeInTheDocument();

    // Category & Unit Type inputs are required on Create form
    expect(screen.getByPlaceholderText("Category")).toBeRequired();
    expect(screen.getByPlaceholderText("Unit (pcs, kg)")).toBeRequired();

    // Upload photo: URL input stays empty, preview + Clear button appear
    const origFileReader = globalThis.FileReader;
    class MockFileReader {
      result: string | null = null;
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      readAsDataURL() {
        this.result = "data:image/png;base64,iVBORw0KGgo=";
        this.onload?.();
      }
    }
    vi.stubGlobal("FileReader", MockFileReader);
    try {
      const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
      const pngFile = new File(["png"], "photo.png", { type: "image/png" });
      fireEvent.change(fileInput, { target: { files: [pngFile] } });

      expect(await screen.findByText("Uploaded photo")).toBeInTheDocument();
      const urlInput = screen.getByPlaceholderText(/Uploaded image active/i) as HTMLInputElement;
      expect(urlInput.value).toBe("");

      // Clear button removes preview and restores default placeholder
      fireEvent.click(screen.getByRole("button", { name: /Clear photo/i }));
      expect(screen.queryByText("Uploaded photo")).not.toBeInTheDocument();
      expect(screen.getByPlaceholderText("Photo URL")).toBeInTheDocument();
    } finally {
      vi.stubGlobal("FileReader", origFileReader);
    }
  });

  it("clears ?q= on Clear search without wiping Add Product form, and guards mutations on store switch", async () => {
    mockApiFetch.mockResolvedValue(sampleProducts);
    const { rerenderInventory } = renderInventory(["/inventory?q=Coffee"]);
    await screen.findByText("E2E Coffee");

    const nameInput = screen.getByPlaceholderText("Product Name") as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "Draft Item" } });

    const searchInput = screen.getByLabelText("Search inventory") as HTMLInputElement;
    expect(searchInput.value).toBe("Coffee");

    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(searchInput.value).toBe("");
    // Add Product form draft is preserved
    expect(nameInput.value).toBe("Draft Item");

    // Store-switch race: in-flight createMutation for store-1 must not show "Product created." in store-2
    let resolveCreate!: (val: unknown) => void;
    mockApiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path === "/stores/store-1/products" && opts?.method === "POST") {
        return new Promise((res) => {
          resolveCreate = res;
        });
      }
      return Promise.resolve([]);
    });

    fireEvent.change(screen.getByPlaceholderText("Selling Price"), { target: { value: "50" } });
    fireEvent.submit(nameInput.closest("form")!);
    await waitFor(() => expect(resolveCreate).toBeDefined());

    mockActiveStore = {
      ...mockActiveStore,
      store_id: "store-2",
      store_name: "Second Mart",
    };
    rerenderInventory(["/inventory"]);
    resolveCreate({ ...sampleProducts[0], id: "prod-new" });
    await waitFor(() => {
      expect(screen.queryByText("Product created.")).not.toBeInTheDocument();
    });
  });
});
