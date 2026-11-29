export interface User {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
}

export interface StoreSummary {
  store_id: string;
  store_name: string;
  theme_color: string;
  currency_code: string;
  role: "owner" | "manager" | "cashier";
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
  stores: StoreSummary[];
}

export interface Product {
  id: string;
  store_id: string;
  name: string;
  sku: string | null;
  category: string;
  unit_type: string;
  unit_price: string;
  cost_price: string;
  stock_qty: number;
  low_stock_threshold: number;
  is_active: boolean;
  created_at: string;
}

export interface StockMovement {
  id: string;
  store_id: string;
  product_id: string;
  movement_type: string;
  delta_qty: number;
  balance_after: number;
  reference_type: string | null;
  reference_id: string | null;
  note: string | null;
  created_at: string;
}

export interface InvoiceItem {
  id: string;
  product_id: string;
  product_name_snapshot: string;
  unit_type_snapshot: string;
  qty: number;
  unit_price: string;
  line_total: string;
}

export interface Payment {
  id: string;
  store_id: string;
  invoice_id: string;
  provider: "esewa_test" | "khalti_test" | "cash";
  provider_ref: string;
  amount: string;
  status: "initiated" | "verified" | "failed" | "expired";
  qr_payload: string | null;
  expires_at: string;
  verified_at: string | null;
  created_at: string;
}

export interface Invoice {
  id: string;
  store_id: string;
  invoice_number: string;
  customer_name: string | null;
  status: string;
  subtotal: string;
  discount: string;
  total: string;
  finalized_at: string | null;
  created_at: string;
  items: InvoiceItem[];
  payments: Payment[];
}

export interface RestockLine {
  id: string;
  batch_id: string;
  raw_item_name: string;
  requested_qty: number;
  unit_note: string | null;
  matched_product_id: string | null;
  matched_product_name: string | null;
  match_confidence: number;
  status: "pending" | "unmatched" | "approved" | "rejected";
  approved_at: string | null;
}

export interface RestockBatch {
  id: string;
  store_id: string;
  instruction_text: string;
  ai_provider: string;
  status: string;
  created_at: string;
  reviewed_at: string | null;
  lines: RestockLine[];
}

export interface StoreReportSummary {
  store_name: string;
  currency_code: string;
  total_products: number;
  low_stock_count: number;
  paid_invoices_count: number;
  total_revenue: string;
  pending_restock_batches: number;
}

export interface StoreMember {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: "owner" | "manager" | "cashier";
  is_active: boolean;
  created_at: string;
}

const TOKEN_KEY = "pasaley_token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`/api/v1${path}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    const errBody = await response.json().catch(() => ({}));
    const message =
      typeof errBody.detail === "string"
        ? errBody.detail
        : `Request failed with status ${response.status}`;
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

const MONOGRAM_PALETTE = [
  { bg: "#ffdcc2", fg: "#6d3a00" },
  { bg: "#dced4a", fg: "#333900" },
  { bg: "#c6e5f7", fg: "#184e63" },
  { bg: "#fadeca", fg: "#5f3b18" },
  { bg: "#e7d7ff", fg: "#4f2d73" },
  { bg: "#cdeccf", fg: "#1f4f2a" },
];

export function monogramColors(name: string): { bg: string; fg: string } {
  let hash = 0;
  const clean = name.trim().toLowerCase();
  for (let i = 0; i < clean.length; i += 1) {
    hash = (hash * 31 + clean.charCodeAt(i)) | 0;
  }
  return MONOGRAM_PALETTE[Math.abs(hash) % MONOGRAM_PALETTE.length];
}
