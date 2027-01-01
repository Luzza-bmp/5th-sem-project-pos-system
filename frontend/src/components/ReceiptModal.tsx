import { CheckCircle2, Printer } from "lucide-react";
import { Invoice } from "../api/client";

interface ParsedCustomItem {
  name: string;
  qty: number;
  line_total: number;
}

function parseCustomItems(raw: string | null | undefined): ParsedCustomItem[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null)
      .map((item) => {
        const qty = Number(item.qty);
        const lineTotal = Number(item.line_total);
        return {
          name: typeof item.name === "string" && item.name.trim() ? item.name.trim() : "Custom Item",
          qty: Number.isFinite(qty) && qty > 0 ? qty : 1,
          line_total: Number.isFinite(lineTotal) ? lineTotal : 0,
        };
      });
  } catch {
    return [];
  }
}

interface ReceiptModalProps {
  invoice: Invoice;
  storeName: string;
  currency: string;
  onClose: () => void;
  closeLabel?: string;
  showSuccessBadge?: boolean;
}

export function ReceiptModal({
  invoice,
  storeName,
  currency,
  onClose,
  closeLabel = "Close",
  showSuccessBadge = false,
}: ReceiptModalProps) {
  const customItems = parseCustomItems(invoice.custom_items_json);
  const timestamp = invoice.finalized_at || invoice.created_at;
  const formattedTimestamp = timestamp ? new Date(timestamp).toLocaleString() : "";
  const discountNum = Number(invoice.discount);
  const taxRateNum = Number(invoice.tax_rate ?? 0);
  const taxAmountNum = Number(invoice.tax_amount ?? 0);

  return (
    <div className="modal-backdrop receipt-print-modal">
      <div className="modal-card">
        <div
          style={{
            textAlign: "center",
            borderBottom: "1px dashed var(--border)",
            paddingBottom: 12,
            marginBottom: 12,
          }}
        >
          {showSuccessBadge && (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                color: "var(--success)",
                fontWeight: 700,
                fontSize: 13,
                marginBottom: 4,
              }}
            >
              <CheckCircle2 size={16} /> Payment Verified
            </div>
          )}
          <h3 style={{ margin: 0, overflowWrap: "anywhere" }}>{storeName}</h3>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2, overflowWrap: "anywhere" }}>
            Receipt #{invoice.invoice_number}
            {formattedTimestamp ? ` · ${formattedTimestamp}` : ""}
          </div>
          {(invoice.customer_name || invoice.payment_method) && (
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2, overflowWrap: "anywhere" }}>
              {invoice.customer_name ? `Customer: ${invoice.customer_name}` : ""}
              {invoice.customer_name && invoice.payment_method ? " · " : ""}
              {invoice.payment_method ? `Paid via ${invoice.payment_method.toUpperCase()}` : ""}
            </div>
          )}
        </div>

        {(invoice.items.length > 0 || customItems.length > 0) && (
          <div style={{ display: "grid", gap: 6, fontSize: 13, marginBottom: 12 }}>
            {invoice.items.map((it) => (
              <div key={it.id} style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  {it.product_name_snapshot} x {it.qty}
                </span>
                <span style={{ whiteSpace: "nowrap" }}>
                  {currency} {Number(it.line_total).toFixed(2)}
                </span>
              </div>
            ))}
            {customItems.map((ci, idx) => (
              <div key={`${ci.name}-${idx}`} style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  {ci.name} (Custom) x {ci.qty}
                </span>
                <span style={{ whiteSpace: "nowrap" }}>
                  {currency} {ci.line_total.toFixed(2)}
                </span>
              </div>
            ))}
          </div>
        )}

        <div
          style={{
            borderTop: "1px dashed var(--border)",
            paddingTop: 10,
            fontSize: 13,
            display: "grid",
            gap: 4,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
            <span>Subtotal</span>
            <span style={{ whiteSpace: "nowrap" }}>
              {currency} {Number(invoice.subtotal).toFixed(2)}
            </span>
          </div>
          {discountNum > 0 && (
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span>Discount</span>
              <span style={{ whiteSpace: "nowrap" }}>
                -{currency} {discountNum.toFixed(2)}
              </span>
            </div>
          )}
          {(taxRateNum > 0 || taxAmountNum > 0) && (
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <span>
                Tax ({taxRateNum.toFixed(2)}%{invoice.is_tax_inclusive ? ", incl." : ""})
              </span>
              <span style={{ whiteSpace: "nowrap" }}>
                {currency} {taxAmountNum.toFixed(2)}
              </span>
            </div>
          )}
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, fontWeight: 800, fontSize: 15 }}>
            <span>Total</span>
            <span style={{ whiteSpace: "nowrap" }}>
              {currency} {Number(invoice.total).toFixed(2)}
            </span>
          </div>
        </div>

        <div
          className="no-print"
          style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap", marginTop: 16 }}
        >
          <button type="button" className="btn btn-secondary" onClick={() => window.print()}>
            <Printer size={14} /> Print Receipt
          </button>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            {closeLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
