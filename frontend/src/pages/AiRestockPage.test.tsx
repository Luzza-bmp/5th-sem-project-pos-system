import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AiRestockPage } from "./AiRestockPage";

const mockApiFetch = vi.fn();

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeStore: {
      store_id: "store-1",
      store_name: "Test Store",
      role: "owner",
      currency_code: "NPR",
      theme_color: "#D81B60",
      permissions: ["ai:propose", "ai:approve", "product:read"],
    },
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

function renderAiRestock() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <AiRestockPage />
    </QueryClientProvider>
  );
}

describe("AiRestockPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApiFetch.mockImplementation((path: string) => {
      if (path.endsWith("/restock/batches")) {
        return Promise.resolve([
          {
            id: "batch-1",
            store_id: "store-1",
            instruction_text: "Add 10 current noodles and 5 unknown snack",
            ai_provider: "groq",
            status: "pending_review",
            created_at: "2026-12-25T00:00:00Z",
            reviewed_at: null,
            lines: [
              {
                id: "line-1",
                batch_id: "batch-1",
                raw_item_name: "current noodles",
                requested_qty: 10,
                unit_note: null,
                note: null,
                matched_product_id: "prod-1",
                matched_product_name: "Current Noodles",
                match_confidence: 100,
                status: "pending",
                approved_at: null,
              },
              {
                id: "line-2",
                batch_id: "batch-1",
                raw_item_name: "unknown snack",
                requested_qty: 5,
                unit_note: null,
                note: "Unmatched (closest: Current Noodles at 40%)",
                matched_product_id: null,
                matched_product_name: null,
                match_confidence: 40,
                status: "unmatched",
                approved_at: null,
              },
            ],
          },
        ]);
      }
      if (path.endsWith("/products")) {
        return Promise.resolve([
          {
            id: "prod-1",
            store_id: "store-1",
            name: "Current Noodles",
            sku: "CN-1",
            category: "Snacks",
            unit_type: "pkt",
            unit_price: "50.00",
            cost_price: "40.00",
            stock_qty: 5,
            low_stock_threshold: 5,
            is_active: true,
            created_at: "2026-12-25T00:00:00Z",
          },
        ]);
      }
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("renders line notes and sends decisions payload with optional final_quantity on approve/reject", async () => {
    renderAiRestock();

    await waitFor(() => {
      expect(screen.getByText("Unmatched (closest: Current Noodles at 40%)")).toBeInTheDocument();
    });

    const qtyInput = screen.getByLabelText("Quantity for current noodles");
    fireEvent.change(qtyInput, { target: { value: "12" } });

    fireEvent.click(screen.getByRole("button", { name: "Approve current noodles" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/restock/batches/batch-1/review",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            decisions: [{ line_id: "line-1", action: "approve", final_quantity: 12 }],
          }),
        })
      );
    });

    fireEvent.click(screen.getByRole("button", { name: "Reject current noodles" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/restock/batches/batch-1/review",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            decisions: [{ line_id: "line-1", action: "reject" }],
          }),
        })
      );
    });
  });

  it("sends decisions array when clicking Approve All", async () => {
    renderAiRestock();

    const approveAllBtn = await screen.findByRole("button", { name: "Approve All (1)" });
    fireEvent.click(approveAllBtn);

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/restock/batches/batch-1/review",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            decisions: [{ line_id: "line-1", action: "approve" }],
          }),
        })
      );
    });
  });

  it("wraps restock table in .table-wrap and constrains outer grid for mobile layout (BUG-16)", async () => {
    const { container } = renderAiRestock();
    await screen.findByText("Approve All (1)");
    const tableWrap = container.querySelector(".table-wrap");
    expect(tableWrap).not.toBeNull();
    expect(tableWrap?.querySelector("table.table")).not.toBeNull();
  });
});
