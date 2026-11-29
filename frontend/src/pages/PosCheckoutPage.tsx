import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Minus, Plus, QrCode, Search, ShoppingCart, Trash2, X } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useState } from "react";
import { apiFetch, Invoice, monogramColors, Payment, Product } from "../api/client";
import { useAuth } from "../context/AuthContext";

interface CartLine {
  product: Product;
  qty: number;
}

export function PosCheckoutPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";

  const [search, setSearch] = useState("");
  const [cart, setCart] = useState<CartLine[]>([]);
  const [customerName, setCustomerName] = useState("");
  const [discount, setDiscount] = useState("0");
  const [provider, setProvider] = useState<"esewa_test" | "khalti_test" | "cash">("esewa_test");
  const [activePayment, setActivePayment] = useState<{ payment: Payment; invoice: Invoice } | null>(null);
  const [paidReceipt, setPaidReceipt] = useState<Invoice | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: products = [], isLoading } = useQuery({
    queryKey: ["products", storeId, search],
    queryFn: () =>
      apiFetch<Product[]>(`/stores/${storeId}/products${search ? `?q=${encodeURIComponent(search)}` : ""}`),
    enabled: Boolean(storeId),
  });

  const checkoutMutation = useMutation({
    mutationFn: async () => {
      const invoice = await apiFetch<Invoice>(`/stores/${storeId}/invoices`, {
        method: "POST",
        body: JSON.stringify({
          customer_name: customerName.trim() || null,
          discount: Number(discount || 0).toFixed(2),
          items: cart.map((c) => ({ product_id: c.product.id, qty: c.qty })),
        }),
      });
      const payment = await apiFetch<Payment>(`/stores/${storeId}/payments/initiate`, {
        method: "POST",
        body: JSON.stringify({ invoice_id: invoice.id, provider }),
      });
      return { payment, invoice };
    },
    onSuccess: (data) => {
      setErrorMsg(null);
      setActivePayment(data);
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  const verifyMutation = useMutation({
    mutationFn: async (outcome: "success" | "failed" | "timeout") => {
      if (!activePayment) throw new Error("No active payment");
      return apiFetch<{ payment: Payment; invoice: Invoice }>(`/stores/${storeId}/payments/verify`, {
        method: "POST",
        body: JSON.stringify({
          provider_ref: activePayment.payment.provider_ref,
          paid_amount: activePayment.payment.amount,
          simulate_outcome: outcome,
        }),
      });
    },
    onSuccess: (data) => {
      setErrorMsg(null);
      setActivePayment(null);
      setPaidReceipt(data.invoice);
      setCart([]);
      setCustomerName("");
      setDiscount("0");
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["invoices", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["summary", storeId] });
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  const addToCart = (product: Product) => {
    setErrorMsg(null);
    setCart((prev) => {
      const existing = prev.find((l) => l.product.id === product.id);
      if (existing) {
        if (existing.qty >= product.stock_qty) return prev;
        return prev.map((l) => (l.product.id === product.id ? { ...l, qty: l.qty + 1 } : l));
      }
      if (product.stock_qty <= 0) return prev;
      return [...prev, { product, qty: 1 }];
    });
  };

  const updateQty = (productId: string, delta: number) => {
    setCart((prev) =>
      prev
        .map((l) => {
          if (l.product.id !== productId) return l;
          const next = Math.min(l.product.stock_qty, l.qty + delta);
          return next > 0 ? { ...l, qty: next } : null;
        })
        .filter((x): x is CartLine => x !== null)
    );
  };

  const subtotal = cart.reduce((acc, l) => acc + Number(l.product.unit_price) * l.qty, 0);
  const discountVal = Math.max(0, Math.min(subtotal, Number(discount || 0)));
  const total = Math.max(0, subtotal - discountVal);

  return (
    <div className="grid-pos">
      {/* Left: Product Catalog */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginBottom: 16 }}>
          <h2 style={{ margin: 0, fontSize: 18 }}>Product Catalog</h2>
          <div style={{ position: "relative", width: 260 }}>
            <Search size={16} style={{ position: "absolute", left: 10, top: 11, color: "var(--text-muted)" }} />
            <input
              className="input"
              style={{ paddingLeft: 32 }}
              placeholder="Search name, SKU, category..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>

        {isLoading ? (
          <p style={{ color: "var(--text-muted)" }}>Loading products...</p>
        ) : products.length === 0 ? (
          <p style={{ color: "var(--text-muted)" }}>
            No products yet. Add products from the <strong>Inventory</strong> tab to start selling.
          </p>
        ) : (
          <div className="product-grid">
            {products.map((product) => {
              const mono = monogramColors(product.name);
              const outOfStock = product.stock_qty <= 0;
              const lowStock = product.stock_qty > 0 && product.stock_qty <= product.low_stock_threshold;
              return (
                <button
                  key={product.id}
                  className="product-card"
                  disabled={outOfStock}
                  onClick={() => addToCart(product)}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                    <div
                      style={{
                        width: 34,
                        height: 34,
                        borderRadius: 9,
                        background: mono.bg,
                        color: mono.fg,
                        display: "grid",
                        placeItems: "center",
                        fontWeight: 800,
                        fontSize: 14,
                      }}
                    >
                      {product.name.slice(0, 2).toUpperCase()}
                    </div>
                    <span className={`badge ${outOfStock ? "badge-danger" : lowStock ? "badge-warning" : "badge-success"}`}>
                      {outOfStock ? "Out" : `${product.stock_qty} ${product.unit_type}`}
                    </span>
                  </div>
                  <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 4 }}>{product.name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 6 }}>{product.category}</div>
                  <div style={{ fontWeight: 800, color: "var(--primary)", fontSize: 15 }}>
                    {activeStore?.currency_code} {product.unit_price}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Right: Cart & Checkout */}
      <div className="card" style={{ position: "sticky", top: 20 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 14 }}>
          <h2 style={{ margin: 0, fontSize: 18, display: "flex", alignItems: "center", gap: 8 }}>
            <ShoppingCart size={18} /> Current Bill
          </h2>
          {cart.length > 0 && (
            <button className="btn btn-secondary" style={{ padding: "5px 10px", fontSize: 12 }} onClick={() => setCart([])}>
              Clear
            </button>
          )}
        </div>

        {errorMsg && (
          <div className="badge badge-danger" style={{ width: "100%", padding: "10px 12px", borderRadius: 10, marginBottom: 12 }}>
            {errorMsg}
          </div>
        )}

        {cart.length === 0 ? (
          <p style={{ color: "var(--text-muted)", fontSize: 14, padding: "24px 0", textAlign: "center" }}>
            Click a product on the left to add it to the bill.
          </p>
        ) : (
          <div style={{ display: "grid", gap: 10, marginBottom: 16 }}>
            {cart.map((line) => (
              <div
                key={line.product.id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "8px 10px",
                  border: "1px solid var(--border)",
                  borderRadius: 10,
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: 14 }}>{line.product.name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {activeStore?.currency_code} {line.product.unit_price} / {line.product.unit_type}
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button className="btn btn-secondary" style={{ padding: 6 }} onClick={() => updateQty(line.product.id, -1)}>
                    <Minus size={14} />
                  </button>
                  <span style={{ minWidth: 24, textAlign: "center", fontWeight: 700 }}>{line.qty}</span>
                  <button className="btn btn-secondary" style={{ padding: 6 }} onClick={() => updateQty(line.product.id, 1)}>
                    <Plus size={14} />
                  </button>
                  <button
                    className="btn btn-secondary"
                    style={{ padding: 6, color: "var(--danger)" }}
                    onClick={() => updateQty(line.product.id, -line.qty)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
          <input
            className="input"
            placeholder="Customer name (optional)"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
          />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <div>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Discount ({activeStore?.currency_code})</label>
              <input
                className="input"
                type="number"
                min="0"
                step="1"
                value={discount}
                onChange={(e) => setDiscount(e.target.value)}
              />
            </div>
            <div>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Payment Method</label>
              <select
                className="select"
                value={provider}
                onChange={(e) => setProvider(e.target.value as "esewa_test" | "khalti_test" | "cash")}
              >
                <option value="esewa_test">eSewa (Test QR)</option>
                <option value="khalti_test">Khalti (Test QR)</option>
                <option value="cash">Cash</option>
              </select>
            </div>
          </div>
        </div>

        <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12, display: "grid", gap: 6, marginBottom: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 14, color: "var(--text-muted)" }}>
            <span>Subtotal</span>
            <span>{activeStore?.currency_code} {subtotal.toFixed(2)}</span>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 14, color: "var(--text-muted)" }}>
            <span>Discount</span>
            <span>- {activeStore?.currency_code} {discountVal.toFixed(2)}</span>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 18, fontWeight: 800 }}>
            <span>Total</span>
            <span>{activeStore?.currency_code} {total.toFixed(2)}</span>
          </div>
        </div>

        <button
          className="btn btn-primary"
          style={{ width: "100%", padding: "12px 16px" }}
          disabled={cart.length === 0 || checkoutMutation.isPending}
          onClick={() => checkoutMutation.mutate()}
        >
          <QrCode size={18} />
          {checkoutMutation.isPending ? "Creating Invoice..." : "Proceed to Payment"}
        </button>
      </div>

      {/* QR Payment Verification Modal */}
      {activePayment && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
              <div>
                <span
                  className="badge"
                  style={{
                    background:
                      activePayment.payment.provider === "esewa_test"
                        ? "#e8f5e9"
                        : activePayment.payment.provider === "khalti_test"
                        ? "#f3e5f5"
                        : "#fff3e0",
                    color:
                      activePayment.payment.provider === "esewa_test"
                        ? "var(--esewa)"
                        : activePayment.payment.provider === "khalti_test"
                        ? "var(--khalti)"
                        : "#b45309",
                  }}
                >
                  {activePayment.payment.provider.toUpperCase()}
                </span>
                <h3 style={{ margin: "6px 0 0" }}>Scan & Verify Payment</h3>
              </div>
              <button className="btn btn-secondary" style={{ padding: 6 }} onClick={() => setActivePayment(null)}>
                <X size={16} />
              </button>
            </div>

            <div style={{ display: "grid", placeItems: "center", padding: 16, background: "var(--surface-subtle)", borderRadius: 12, marginBottom: 14 }}>
              <QRCodeSVG value={activePayment.payment.qr_payload ?? activePayment.payment.provider_ref} size={180} />
              <div style={{ marginTop: 10, fontWeight: 800, fontSize: 18 }}>
                {activeStore?.currency_code} {activePayment.payment.amount}
              </div>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Ref: {activePayment.payment.provider_ref}
              </div>
            </div>

            {errorMsg && (
              <div className="badge badge-danger" style={{ width: "100%", padding: "8px 12px", borderRadius: 8, marginBottom: 12 }}>
                {errorMsg}
              </div>
            )}

            <div style={{ display: "grid", gap: 8 }}>
              <button
                className="btn btn-success"
                disabled={verifyMutation.isPending}
                onClick={() => verifyMutation.mutate("success")}
              >
                <CheckCircle2 size={16} />
                {verifyMutation.isPending ? "Verifying with Server..." : "Confirm & Verify Payment"}
              </button>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <button
                  className="btn btn-secondary"
                  disabled={verifyMutation.isPending}
                  onClick={() => verifyMutation.mutate("failed")}
                >
                  Simulate Failed
                </button>
                <button
                  className="btn btn-secondary"
                  disabled={verifyMutation.isPending}
                  onClick={() => verifyMutation.mutate("timeout")}
                >
                  Simulate Timeout
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Paid Receipt Modal */}
      {paidReceipt && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--success)", fontWeight: 700 }}>
                <CheckCircle2 size={20} /> Payment Verified & Stock Updated
              </div>
              <button className="btn btn-secondary" style={{ padding: 6 }} onClick={() => setPaidReceipt(null)}>
                <X size={16} />
              </button>
            </div>
            <div style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 12 }}>
              Invoice: <strong>{paidReceipt.invoice_number}</strong>
            </div>
            <div style={{ borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)", padding: "10px 0", marginBottom: 12 }}>
              {paidReceipt.items.map((item) => (
                <div key={item.id} style={{ display: "flex", justifyContent: "space-between", fontSize: 14, marginBottom: 4 }}>
                  <span>
                    {item.product_name_snapshot} × {item.qty} {item.unit_type_snapshot}
                  </span>
                  <span>{activeStore?.currency_code} {item.line_total}</span>
                </div>
              ))}
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 800, fontSize: 17 }}>
              <span>Total Paid</span>
              <span>{activeStore?.currency_code} {paidReceipt.total}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
