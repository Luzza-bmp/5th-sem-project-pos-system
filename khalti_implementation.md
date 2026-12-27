# Khalti ePayment Integration — Implementation Summary

**Date:** 2026-12-26  
**Scope Completed:** Backend Phase 1 (Initiation), Backend Phase 2A (Verification & Atomic Finalization), Migration `a3d1f8c2e4b9` Security Hardening, and Frontend Flow Inspection (no frontend files modified yet).

---

## 1. Files Created / Modified

| File | Action | Purpose |
| :--- | :--- | :--- |
| `backend/app/config.py` | Modified | Added `khalti_env`, `khalti_initiate_url`, `khalti_verify_url` (`khalti_lookup_url` alias), `khalti_return_url`, `khalti_website_url`, and sandbox/production mismatch guards. |
| `backend/app/services/payment_service.py` | Modified | Implemented real Khalti `/epayment/initiate/` and `/epayment/lookup/` calls, `Decimal` NPR-to-paisa conversion, secret redaction, `FOR UPDATE` row locking, status handling, and PostgreSQL `SECURITY DEFINER` calls. |
| `backend/app/services/pos_service.py` | Modified | Added `commit: bool = True` to `finalize_invoice()` and PostgreSQL delegation to `public.finalize_verified_invoice(:store_id, :invoice_id)`. |
| `backend/app/schemas/pos.py` | Modified | Changed `PaymentVerifyRequest.simulate_outcome` default from `"success"` to `None` so real-Khalti mode can detect and reject client-supplied simulation flags. |
| `backend/migrations/versions/a3d1f8c2e4b9_add_finalize_verified_invoice_function.py` | Created | Hardens `payments` RLS, adds partial unique index `uq_payments_one_verified_per_invoice`, and creates `public.mark_payment_verified()` and `public.finalize_verified_invoice()`. **Not yet applied to Supabase.** |
| `backend/tests/test_khalti_initiation.py` | Created | 18 mocked unit/integration tests for Khalti configuration and initiation. |
| `backend/tests/test_khalti_verification.py` | Created | 14 mocked unit/integration tests for Khalti verification, concurrency, rollback, purchase restock, idempotency, and migration SQL assertions. |
| `backend/tests/test_postgres_rls.py` | Modified | Added `test_rls_payments_hardening_and_finalize_verified_invoice` (for live PostgreSQL RLS verification). |

---

## 2. Phase 1 — Configuration & Real Khalti Initiation

### Configuration (`backend/app/config.py`)
- `KHALTI_ENV`: `"sandbox"` (default) or `"production"`.
- Auto-resolved official endpoints when unset:
  - **Sandbox:** `https://dev.khalti.com/api/v2/epayment/initiate/` and `https://dev.khalti.com/api/v2/epayment/lookup/`
  - **Production:** `https://khalti.com/api/v2/epayment/initiate/` and `https://khalti.com/api/v2/epayment/lookup/`
- `KHALTI_SECRET_KEY`, `KHALTI_RETURN_URL` (default `http://localhost:5173/pos`), `KHALTI_WEBSITE_URL` (default `http://localhost:5173`).
- Validation blocks mismatched hostnames and key prefixes (`live_*` rejected in `sandbox`, `test_*` rejected in `production`), requires `https://` for Khalti API URLs, and enforces `https://` for return/website URLs in `production`.

### Initiation (`initiate_payment()`)
- Active when `provider == "khalti_test"` and `PAYMENT_ALLOW_SANDBOX_SIMULATION=false` (local simulation preserved when `true`).
- Converts `invoice.total` to integer paisa using exact `Decimal` arithmetic (`ROUND_HALF_UP`).
- Sends `POST` to Khalti initiate endpoint with `Authorization: Key <secret_key>`, `amount` (paisa), `purchase_order_id`, `purchase_order_name`, `return_url`, `website_url`, and `customer_info` when `invoice.customer_name` is present.
- Handles timeouts (`504`), network errors (`502`), HTTP `>= 400` with secret redaction (`502`), malformed/non-dict JSON (`502`), and missing/invalid `pidx` or `payment_url` (`502`) before writing to the database.
- Stores:
  - `pidx` -> `Payment.provider_ref`
  - `payment_url` -> `Payment.checkout_url` and `Payment.qr_payload`
  - Sanitized metadata (no secrets) -> `Payment.raw_response`
- Persists `Payment(status="initiated")` and marks the invoice `pending_payment` (via `public.mark_invoice_pending_payment` on PostgreSQL) in one transaction with full rollback on error.

---

## 3. Phase 2A — Secure Verification & Atomic Finalization

### Verification (`verify_payment()` & `_lookup_khalti_epayment()`)
- Locks both `Payment` and `Invoice` rows with `SELECT ... FOR UPDATE`.
- Rejects client-supplied `simulate_outcome` (`400`) when real Khalti mode is enabled.
- Uses **only** the stored `Payment.provider_ref` (`pidx`) for the Khalti lookup API call, ignoring any client-supplied `provider_token`.
- Validates response `pidx == stored_pidx` (`502` on mismatch).
- Status handling:
  - `Completed`: verifies integer `total_amount == _npr_to_paisa(payment.amount)` (marks `failed` and raises `400` on mismatch).
  - `Pending` / `Initiated`: keeps `payment.status == "initiated"` (retryable) and raises `409`.
  - `Expired`: marks `payment.status = "expired"` and raises `400`.
  - `User canceled`: marks `payment.status = "failed"` and raises `402`.
  - Unknown/missing status: saves sanitized `raw_response` and raises `502` without finalizing.
- Executes payment verification (`status = 'verified'`) and `finalize_invoice(..., commit=False)` in a **single transaction** before committing once. If finalization fails (e.g., insufficient stock), `payment.status` rolls back so it never remains `verified` on an unpaid invoice.

---

## 4. Security Audit & Migration `a3d1f8c2e4b9` Hardening

A read-only audit of the initial `a3d1f8c2e4b9` migration caught and fixed:
1. **Column name bug:** Replaced `products.stock_qty` (SQLAlchemy synonym only) with the actual PostgreSQL column `products.stock`.
2. **Timestamps:** Added `updated_at = pg_catalog.now()` when updating `products.stock`.
3. **Explicit `order_type` validation:** Accepts only `'sale'` (deduct stock, `'sale'` movement) and `'purchase'` (increase stock, `'restock'` movement); raises `P0001` for any other value.
4. **One verified payment per invoice:** Added partial unique index `uq_payments_one_verified_per_invoice` on `public.payments(invoice_id) WHERE status = 'verified'`, plus independent `COUNT(*)` and `v_verified_amount < v_invoice_total` checks inside `finalize_verified_invoice()`.
5. **Preventing direct `verified` manipulation by `pasaley_app`:**
   - Tightened `payments_insert_members` to `WITH CHECK (public.is_active_store_member(store_id) AND status IN ('pending', 'initiated'))`.
   - Tightened `payments_update_members` to `USING (... AND status IN ('pending', 'initiated'))` and `WITH CHECK (... AND status IN ('pending', 'initiated', 'failed', 'expired'))`.
   - Added `public.mark_payment_verified(p_store_id, p_payment_id, p_raw_response)` (`SECURITY DEFINER`, owned by `postgres`, `SET search_path TO 'pg_catalog', 'public'`, `REVOKE ALL ... FROM PUBLIC`, `GRANT EXECUTE ... TO pasaley_app`).

---

## 5. Test Results

Command executed:
```powershell
backend\.venv\Scripts\pytest.exe backend/tests/test_khalti_verification.py backend/tests/test_khalti_initiation.py backend/tests/test_payments.py backend/tests/test_pos_concurrency.py backend/tests/test_pos_tax.py backend/tests/test_reports_summary.py -v
```

Result: **`47 passed, 1 warning in 21.79s`**
- `test_khalti_verification.py`: 14 passed
- `test_khalti_initiation.py`: 18 passed
- `test_payments.py`: 5 passed
- `test_pos_concurrency.py`: 1 passed
- `test_pos_tax.py`: 5 passed
- `test_reports_summary.py`: 4 passed

*(Warning is Starlette's `TestClient` `httpx` deprecation notice.)*

---

## 6. Remaining Work / Next Steps

1. **Review and apply migration** `a3d1f8c2e4b9` to PostgreSQL/Supabase (`alembic upgrade head`) and run `test_postgres_rls.py` against a live Postgres test database.
2. **Expose `checkout_url`** in `PaymentOut` (`backend/app/schemas/pos.py`).
3. **Frontend updates** (not yet modified):
   - Add `checkout_url?: string | null` to `Payment` in `frontend/src/api/client.ts`.
   - Update `PosCheckoutPage.tsx` to render an `"Open Khalti Checkout"` link (via `safeHttpUrl`), add automatic status polling + manual `"Check Payment Status"` button, and handle `pidx` query parameters on same-tab return redirect.
   - Note: `PosCheckoutPage` is mounted at `/` (not `/pos`), so `KHALTI_RETURN_URL` should match the active route or redirect cleanly.
4. **Live sandbox test:** Test initiation and lookup against `dev.khalti.com` with real sandbox credentials in `backend/.env` and `PAYMENT_ALLOW_SANDBOX_SIMULATION=false`.
