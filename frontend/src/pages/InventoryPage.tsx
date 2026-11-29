import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownUp, History, PackagePlus } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { apiFetch, Product, StockMovement } from "../api/client";
import { useAuth } from "../context/AuthContext";

const productSchema = z.object({
  name: z.string().min(1, "Product name is required"),
  sku: z.string().optional(),
  category: z.string().min(1, "Category is required"),
  unit_type: z.string().min(1, "Unit type is required"),
  unit_price: z.coerce.number().min(0, "Price must be >= 0"),
  cost_price: z.coerce.number().min(0, "Cost must be >= 0"),
  stock_qty: z.coerce.number().int().min(0, "Stock must be >= 0"),
  low_stock_threshold: z.coerce.number().int().min(0),
});

export function InventoryPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";
  const canEdit = activeStore?.role === "owner" || activeStore?.role === "manager";

  const [tab, setTab] = useState<"catalog" | "ledger">("catalog");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [adjustTarget, setAdjustTarget] = useState<Product | null>(null);
  const [adjustDelta, setAdjustDelta] = useState("5");
  const [adjustNote, setAdjustNote] = useState("Manual stock count adjustment");

  const form = useForm<z.infer<typeof productSchema>>({
    resolver: zodResolver(productSchema),
    defaultValues: {
      category: "General",
      unit_type: "pcs",
      unit_price: 0,
      cost_price: 0,
      stock_qty: 10,
      low_stock_threshold: 5,
    },
  });

  const { data: products = [] } = useQuery({
    queryKey: ["products", storeId],
    queryFn: () => apiFetch<Product[]>(`/stores/${storeId}/products`),
    enabled: Boolean(storeId),
  });

  const { data: movements = [] } = useQuery({
    queryKey: ["movements", storeId],
    queryFn: () => apiFetch<StockMovement[]>(`/stores/${storeId}/products/movements?limit=100`),
    enabled: Boolean(storeId) && tab === "ledger",
  });

  const createMutation = useMutation({
    mutationFn: (values: z.infer<typeof productSchema>) =>
      apiFetch<Product>(`/stores/${storeId}/products`, {
        method: "POST",
        body: JSON.stringify({
          ...values,
          unit_price: values.unit_price.toFixed(2),
          cost_price: values.cost_price.toFixed(2),
        }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      form.reset({
        name: "",
        sku: "",
        category: "General",
        unit_type: "pcs",
        unit_price: 0,
        cost_price: 0,
        stock_qty: 10,
        low_stock_threshold: 5,
      });
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["summary", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const adjustMutation = useMutation({
    mutationFn: () => {
      if (!adjustTarget) throw new Error("No product selected");
      return apiFetch<Product>(`/stores/${storeId}/products/${adjustTarget.id}/adjust-stock`, {
        method: "POST",
        body: JSON.stringify({
          delta_qty: Number(adjustDelta),
          note: adjustNote.trim() || "Manual adjustment",
        }),
      });
    },
    onSuccess: () => {
      setErrorMsg(null);
      setAdjustTarget(null);
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["movements", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div style={{ display: "flex", gap: 8 }}>
          <button className={`btn ${tab === "catalog" ? "btn-primary" : "btn-secondary"}`} onClick={() => setTab("catalog")}>
            <PackagePlus size={16} /> Product Catalog ({products.length})
          </button>
          <button className={`btn ${tab === "ledger" ? "btn-primary" : "btn-secondary"}`} onClick={() => setTab("ledger")}>
            <History size={16} /> Stock Movement Ledger
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="badge badge-danger" style={{ padding: "10px 14px", borderRadius: 10 }}>
          {errorMsg}
        </div>
      )}

      {tab === "catalog" ? (
        <div style={{ display: "grid", gap: 20 }}>
          {canEdit && (
            <div className="card">
              <h3 style={{ margin: "0 0 14px" }}>Add New Product</h3>
              <form
                onSubmit={form.handleSubmit((vals) => createMutation.mutate(vals))}
                style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12 }}
              >
                <div>
                  <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Product Name *</label>
                  <input className="input" placeholder="e.g. Wai Wai Noodles" {...form.register("name")} />
                </div>
                <div>
                  <label style={{ fontSize: 12, color: "var(--text-muted)" }}>SKU</label>
                  <input className="input" placeholder="SKU-001" {...form.register("sku")} />
                </div>
                <div>
                  <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Category</label>
                  <input className="input" placeholder="Snacks" {...form.register("category")} />
                </div>
                <div>
                  <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Unit</label>
                  <input className="input" placeholder="pcs / kg / pack" {...form.register("unit_type")} />
                </div>
                <div>
                  <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Selling Price</label>
                  <input className="input" type="number" step="0.01" {...form.register("unit_price")} />
                </div>
                <div>
                  <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Opening Stock</label>
                  <input className="input" type="number" {...form.register("stock_qty")} />
                </div>
                <div style={{ display: "flex", alignItems: "end" }}>
                  <button className="btn btn-primary" style={{ width: "100%" }} type="submit" disabled={createMutation.isPending}>
                    Add Product
                  </button>
                </div>
              </form>
            </div>
          )}

          <div className="card" style={{ overflowX: "auto" }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>SKU</th>
                  <th>Category</th>
                  <th>Price</th>
                  <th>Stock</th>
                  <th>Status</th>
                  {canEdit && <th>Action</th>}
                </tr>
              </thead>
              <tbody>
                {products.map((p) => {
                  const low = p.stock_qty <= p.low_stock_threshold;
                  return (
                    <tr key={p.id}>
                      <td style={{ fontWeight: 600 }}>{p.name}</td>
                      <td style={{ color: "var(--text-muted)" }}>{p.sku || "—"}</td>
                      <td>{p.category}</td>
                      <td>{activeStore?.currency_code} {p.unit_price}</td>
                      <td style={{ fontWeight: 700 }}>{p.stock_qty} {p.unit_type}</td>
                      <td>
                        <span className={`badge ${p.stock_qty === 0 ? "badge-danger" : low ? "badge-warning" : "badge-success"}`}>
                          {p.stock_qty === 0 ? "Out of stock" : low ? "Low stock" : "In stock"}
                        </span>
                      </td>
                      {canEdit && (
                        <td>
                          <button className="btn btn-secondary" style={{ padding: "5px 10px", fontSize: 12 }} onClick={() => setAdjustTarget(p)}>
                            <ArrowDownUp size={13} /> Adjust
                          </button>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="card" style={{ overflowX: "auto" }}>
          <h3 style={{ margin: "0 0 12px" }}>Stock Movement Audit Ledger</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Type</th>
                <th>Delta</th>
                <th>Balance After</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {movements.map((m) => (
                <tr key={m.id}>
                  <td style={{ fontSize: 12, color: "var(--text-muted)" }}>{new Date(m.created_at).toLocaleString()}</td>
                  <td>
                    <span className={`badge ${m.movement_type === "sale" ? "badge-info" : m.movement_type === "restock" ? "badge-success" : "badge-warning"}`}>
                      {m.movement_type}
                    </span>
                  </td>
                  <td style={{ fontWeight: 700, color: m.delta_qty >= 0 ? "var(--success)" : "var(--danger)" }}>
                    {m.delta_qty >= 0 ? `+${m.delta_qty}` : m.delta_qty}
                  </td>
                  <td style={{ fontWeight: 600 }}>{m.balance_after}</td>
                  <td style={{ color: "var(--text-muted)" }}>{m.note || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {adjustTarget && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h3 style={{ marginTop: 0 }}>Adjust Stock: {adjustTarget.name}</h3>
            <p style={{ fontSize: 13, color: "var(--text-muted)" }}>Current stock: {adjustTarget.stock_qty} {adjustTarget.unit_type}</p>
            <div style={{ display: "grid", gap: 10, marginBottom: 16 }}>
              <div>
                <label style={{ fontSize: 12 }}>Delta Quantity (e.g. +10 or -2)</label>
                <input className="input" type="number" value={adjustDelta} onChange={(e) => setAdjustDelta(e.target.value)} />
              </div>
              <div>
                <label style={{ fontSize: 12 }}>Reason / Note</label>
                <input className="input" value={adjustNote} onChange={(e) => setAdjustNote(e.target.value)} />
              </div>
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button className="btn btn-secondary" onClick={() => setAdjustTarget(null)}>Cancel</button>
              <button className="btn btn-primary" onClick={() => adjustMutation.mutate()} disabled={adjustMutation.isPending}>
                Save Adjustment
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
