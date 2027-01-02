export interface User {
  id: string;
  email: string;
  full_name: string;
  phone?: string | null;
  is_active: boolean;
  is_verified?: boolean;
  app_lock_enabled?: boolean;
  last_login_at?: string | null;
  created_at: string;
}

export interface StoreSummary {
  store_id: string;
  store_name: string;
  theme_color: string;
  currency_code: string;
  role: "owner" | "manager" | "cashier";
  workspace_type?: string;
  setup_completed?: boolean;
  store_photo_url?: string | null;
  address?: string | null;
  phone?: string | null;
  business_category?: string | null;
  tax_rate?: string | number;
  is_tax_inclusive?: boolean;
  timezone?: string;
  permissions?: string[];
}

export interface AuthResponse {
  access_token: string;
  refresh_token?: string | null;
  token_type: string;
  expires_in?: number;
  message?: string | null;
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
  mrp?: string | null;
  photo_url?: string | null;
  variants_json?: string | null;
  metadata_json?: string | null;
  is_downloadable?: boolean;
  download_url?: string | null;
  created_at: string;
}

export interface StockMovement {
  id: string;
  store_id: string;
  product_id: string;
  product_name?: string | null;
  actor_user_id?: string | null;
  actor_name?: string | null;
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

export type PaymentProvider = "khalti_test" | "cash";

export type PaymentCheckStatus = "pending" | "verified" | "failed" | "expired" | "refunded";

export interface PaymentCheckResponse {
  status: PaymentCheckStatus;
  payment: Payment;
  invoice: Invoice | null;
  detail?: string | null;
}

export interface Payment {
  id: string;
  store_id: string;
  invoice_id: string;
  provider: PaymentProvider | (string & {});
  provider_ref: string;
  amount: string;
  status: "initiated" | "verified" | "failed" | "expired" | "refunded";
  qr_payload: string | null;
  checkout_url: string | null;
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
  order_type?: "sale" | "purchase";
  payment_method?: string;
  party_id?: string | null;
  notes?: string | null;
  return_reason?: string | null;
  custom_items_json?: string | null;
  subtotal: string;
  discount: string;
  tax_rate?: string;
  tax_amount?: string;
  is_tax_inclusive?: boolean;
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
  note?: string | null;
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

export interface StoreInvite {
  id: string;
  store_id: string;
  email: string;
  role: "manager" | "cashier" | "owner";
  created_by_user_id?: string | null;
  expires_at: string;
  accepted_at?: string | null;
  revoked_at?: string | null;
  created_at: string;
  status: "pending" | "accepted" | "revoked" | "expired";
}

export interface StoreMember {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: "owner" | "manager" | "cashier";
  is_active: boolean;
  permissions?: string[];
  custom_permissions?: string[];
  salary_amount?: string | null;
  salary_cycle?: string | null;
  created_at: string;
}

export interface Party {
  id: string;
  store_id: string;
  party_type: "customer" | "supplier";
  name: string;
  phone: string | null;
  email: string | null;
  address: string | null;
  opening_balance: string;
  receivable_balance: string;
  payable_balance: string;
  notes: string | null;
  created_at: string;
}

export interface PartySummary {
  total_receivable: string;
  total_payable: string;
  customer_count: number;
  supplier_count: number;
}

export interface LedgerCategory {
  id: string;
  store_id: string;
  name: string;
  kind: "income" | "expense";
  description: string | null;
}

export interface CashAccount {
  id: string;
  store_id: string;
  name: string;
  account_type: "cash" | "bank";
  balance: string;
  is_default: boolean;
}

export interface FinancialEntry {
  id: string;
  store_id: string;
  entry_type: "income" | "expense";
  category_id: string | null;
  category_name?: string | null;
  cash_account_id: string | null;
  cash_account_name?: string | null;
  amount: string;
  description: string;
  entry_date: string;
}

export interface FinancialStatement {
  currency_code: string;
  income: {
    gross_pos_sales?: number;
    tax_collected?: number;
    pos_sales: number;
    other_income: number;
    total_income: number;
  };
  cogs?: number;
  gross_profit?: number;
  expenses: {
    cogs?: number;
    pos_purchases: number;
    pos_purchases_gross?: number;
    purchase_tax_paid?: number;
    operating_expenses: number;
    total_expenses: number;
  };
  net_profit: number;
  balance_sheet: {
    cash_and_bank: number;
    accounts_receivable: number;
    accounts_payable: number;
    net_position: number;
  };
}

export interface StockCount {
  id: string;
  store_id: string;
  title: string;
  status: "open" | "reconciled";
  items_json: string;
  notes: string | null;
  reconciled_at: string | null;
  created_at: string;
}

export interface AuditEventItem {
  id: string;
  actor_name: string;
  device_name: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  summary: string;
  created_at: string;
}

export interface RegisteredDevice {
  id: string;
  device_name: string;
  device_type: string;
  sync_mode: "cloud" | "lan" | "offline";
  is_online: boolean;
  last_synced_at: string;
}

export interface NotificationItem {
  id: string;
  category: string;
  title: string;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface NotificationPreferences {
  transaction_alerts: boolean;
  stock_alerts: boolean;
  in_app_enabled: boolean;
  email_enabled: boolean;
  sound_enabled: boolean;
}

export function hasPermission(store: StoreSummary | null, perm: string): boolean {
  if (!store) return false;
  if (store.role === "owner") return true;
  return Array.isArray(store.permissions) && store.permissions.includes(perm);
}

const LEGACY_TOKEN_KEY = "pasaley_token";
const LEGACY_REFRESH_TOKEN_KEY = "pasaley_refresh_token";
const NO_REFRESH_PATHS = new Set([
  "/auth/login",
  "/auth/register",
  "/auth/signup",
  "/auth/google",
  "/auth/refresh",
  "/auth/logout",
  "/auth/verify-email",
  "/auth/resend-verification",
  "/auth/forgot-password",
  "/auth/reset-password",
  "/auth/change-password",
  "/auth/pin",
  "/auth/pin/verify",
]);
let accessTokenMemory: string | null = null;
let refreshAuthPromise: Promise<AuthResponse> | null = null;

export function getStoredToken(): string | null {
  return accessTokenMemory;
}

export function setStoredToken(token: string | null): void {
  accessTokenMemory = token;
  if (token === null) {
    localStorage.removeItem(LEGACY_TOKEN_KEY);
    localStorage.removeItem(LEGACY_REFRESH_TOKEN_KEY);
  }
}

function extractErrorMessage(errBody: unknown, status: number): string {
  const detail = (errBody as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const messages = detail
      .map((item) => {
        if (typeof item !== "object" || item === null) return null;
        const validation = item as { msg?: unknown; loc?: unknown };
        if (typeof validation.msg !== "string") return null;
        const field = Array.isArray(validation.loc)
          ? validation.loc.filter((part) => typeof part === "string" || typeof part === "number").join(".")
          : "";
        const message = validation.msg.replace(/^Value error,\s*/i, "");
        return field ? `${field}: ${message}` : message;
      })
      .filter((message): message is string => Boolean(message));
    if (messages.length > 0) return messages.join("; ");
  }
  return `Request failed with status ${status}`;
}

export async function refreshAuthSession(): Promise<AuthResponse> {
  if (!refreshAuthPromise) {
    refreshAuthPromise = (async () => {
      try {
        const res = await fetch("/api/v1/auth/refresh", {
          method: "POST",
          credentials: "include",
        });
        if (!res.ok) {
          setStoredToken(null);
          const errBody = await res.json().catch(() => ({}));
          throw new Error(extractErrorMessage(errBody, res.status));
        }
        const auth = (await res.json()) as AuthResponse;
        setStoredToken(auth.access_token);
        return auth;
      } catch (err) {
        setStoredToken(null);
        throw err;
      } finally {
        refreshAuthPromise = null;
      }
    })();
  }
  return refreshAuthPromise;
}

async function attemptTokenRefresh(): Promise<boolean> {
  try {
    await refreshAuthSession();
    return true;
  } catch {
    return false;
  }
}

async function rawApiFetch(path: string, options: RequestInit = {}, allowRetry = true): Promise<Response> {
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
    credentials: "include",
    headers,
  });

  if (response.status === 401 && allowRetry && !NO_REFRESH_PATHS.has(path)) {
    const refreshed = await attemptTokenRefresh();
    if (refreshed) {
      return rawApiFetch(path, options, false);
    }
  }

  if (!response.ok) {
    const errBody = await response.json().catch(() => ({}));
    throw new Error(extractErrorMessage(errBody, response.status));
  }
  return response;
}

export async function apiFetch<T>(path: string, options: RequestInit = {}, allowRetry = true): Promise<T> {
  const response = await rawApiFetch(path, options, allowRetry);
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

export async function apiFetchBlob(path: string, options: RequestInit = {}, allowRetry = true): Promise<Blob> {
  const response = await rawApiFetch(path, options, allowRetry);
  return response.blob();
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
