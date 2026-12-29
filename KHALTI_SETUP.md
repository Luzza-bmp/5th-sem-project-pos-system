# Khalti ePayment Gateway Integration Guide (Pasaley POS)


## Table of Contents

1. [Project Overview](#section-1-project-overview)
2. [Requirements and Prerequisites](#section-2-requirements-and-prerequisites)
3. [Khalti Sandbox Account Setup](#section-3-khalti-sandbox-account-setup)
4. [Environment Configuration](#section-4-environment-configuration)
5. [How the Khalti Payment Integration Works](#section-6-how-the-khalti-payment-integration-works)
6. [Important Implementation Details](#section-7-important-implementation-details)
7. [Testing Khalti](#section-8-testing-khalti)
8. [Troubleshooting](#section-9-troubleshooting)
9. [Security Considerations](#section-10-security-considerations)
10. [Sandbox vs. Production](#section-11-sandbox-vs-production)
11. [Useful References](#section-12-useful-references)

---

## Section 1: Project Overview

Pasaley POS integrates **Khalti ePayment (v2)** so cashiers can accept digital wallet payments during Point-of-Sale (POS) checkout.

- **What it does:** When a cashier selects **Khalti QR** at checkout, the backend initiates a server-side payment session with Khalti, receives a unique transaction token (`pidx`) and a hosted checkout URL (`payment_url`), and the frontend renders that URL as a dynamic QR code (plus a clickable HTTPS link).

- **Why we integrated it:** It enables real-time, server-verified digital payments with automatic invoice finalization and inventory deduction.

- **Hosted checkout vs. static merchant QR:** This integration uses **Khalti's hosted ePayment checkout** (`payment_url` per invoice), **not** a static bank/merchant QR code. Each checkout generates a unique `pidx` and `payment_url` tied to the exact invoice total, so the backend can verify the exact amount and status before marking the invoice `paid`.

---

## Section 2: Requirements and Prerequisites

Before configuring Khalti locally, ensure you have:

1. **Khalti Sandbox Merchant Account & Secret Key** (see [Section 3](#section-3-khalti-sandbox-account-setup)).
2. **Backend environment** (verified from `backend/requirements.txt` and `backend/.venv`):
   - **Python 3.12+** (tested on Python `3.12.10`)
   - Key backend packages: `fastapi==0.165.0`, `pydantic-settings==2.16.3`, `httpx>=0.27.2,<1.0.0`, `SQLAlchemy==2.1.9`, `alembic==1.20.1`, `psycopg==3.3.9`, `uvicorn==0.54.0`
3. **Frontend environment** (verified from `frontend/package.json`):
   - **Node.js & npm**
   - Key frontend packages: `react@^18.3.1`, `vite@^5.4.11`, `@tanstack/react-query@^5.60.5`, `qrcode.react@^4.1.0`, `typescript@^5.6.2`
4. **Database:** Either the local SQLite development fallback (`pasaley_dev.db`, automatic if `DATABASE_URL` is omitted) or PostgreSQL/Supabase with Alembic migrations applied.

---

## Section 3: Khalti Sandbox Account Setup

1. Review the official Khalti onboarding docs: <https://docs.khalti.com/getting-started/>.
2. Open the Khalti Sandbox Merchant Dashboard:
   - **Sandbox Merchant Portal:** <https://test-admin.khalti.com> (also accessible via <https://develop-admin.khalti.com>)
   - **Sandbox Login OTP (from Khalti docs):** `987654`
3. Log in or sign up for a sandbox merchant account and navigate to your **Keys / API Keys** section in the sandbox dashboard to copy your **Secret Key**.
   > Note: In the sandbox dashboard, Khalti may label the key as a "live secret key" inside the test portal, but keys generated on `test-admin.khalti.com` / `develop-admin.khalti.com` are strictly for the sandbox (`dev.khalti.com`) environment.
4. Put that secret key **only** in your local `backend/.env` file as `KHALTI_SECRET_KEY=...`.
5. **Never commit `backend/.env`** or paste your secret key into Slack, screenshots, or frontend code. Every teammate must configure their own `backend/.env`.

---

## Section 4: Environment Configuration

Settings are loaded by `Settings` in `backend/app/config.py` from `backend/.env` (note: the root `.env.example` currently includes `KHALTI_SECRET_KEY` and `PAYMENT_ALLOW_SANDBOX_SIMULATION`; add the remaining `KHALTI_*` variables below to `backend/.env` when enabling real Khalti sandbox mode).

### Khalti Environment Variables (`backend/.env`)

| Variable Name | Purpose | Safe Example Value | Required? |
| :--- | :--- | :--- | :--- |
| `KHALTI_ENV` | Selects `"sandbox"` or `"production"` (case-insensitive). Auto-resolves official Khalti URLs if left blank. | `sandbox` | Recommended (defaults to `sandbox`) |
| `KHALTI_SECRET_KEY` | Khalti merchant secret key used in `Authorization: Key <secret>`. | `your_khalti_sandbox_secret_key` | **Yes** when `PAYMENT_ALLOW_SANDBOX_SIMULATION=false` |
| `KHALTI_INITIATE_URL` | Khalti ePayment initiation endpoint. Defaults to sandbox/production URL based on `KHALTI_ENV`. | `https://dev.khalti.com/api/v2/epayment/initiate/` | Optional (auto-resolved from `KHALTI_ENV`) |
| `KHALTI_LOOKUP_URL` *(alias: `KHALTI_VERIFY_URL`)* | Khalti ePayment lookup/verification endpoint. `config.py` accepts either `KHALTI_LOOKUP_URL` or `KHALTI_VERIFY_URL`. | `https://dev.khalti.com/api/v2/epayment/lookup/` | Optional (auto-resolved from `KHALTI_ENV`) |
| `KHALTI_RETURN_URL` | URL Khalti redirects the customer's browser to after hosted checkout. | `http://localhost:5173/pos` | **Yes** when real Khalti is enabled (defaults to `http://localhost:5173/pos`) |
| `KHALTI_WEBSITE_URL` | Merchant website URL sent to Khalti during initiation. | `http://localhost:5173` | **Yes** when real Khalti is enabled (defaults to `http://localhost:5173`) |
| `PAYMENT_ALLOW_SANDBOX_SIMULATION` | `true` uses local deterministic simulation (no network call); `false` enables real Khalti API calls. | `false` | **Yes** (`false` for real Khalti sandbox; must be `false` in production) |

### Safe Example `backend/.env` Snippet

```ini
# Khalti Sandbox Configuration (copy into backend/.env and insert your own key)
KHALTI_ENV=sandbox
KHALTI_SECRET_KEY=REPLACE_WITH_YOUR_SANDBOX_SECRET_KEY
KHALTI_INITIATE_URL=https://dev.khalti.com/api/v2/epayment/initiate/
KHALTI_LOOKUP_URL=https://dev.khalti.com/api/v2/epayment/lookup/
KHALTI_RETURN_URL=http://localhost:5173/pos
KHALTI_WEBSITE_URL=http://localhost:5173
PAYMENT_ALLOW_SANDBOX_SIMULATION=false
```

### Key Rules

- **Use `KHALTI_ENV=sandbox`** for all local development. `Settings` automatically rejects mixing sandbox keys (`test_*`) with production, production keys (`live_*`) with sandbox, or mismatched hostnames (`dev.khalti.com` vs `khalti.com`).
- **Set `PAYMENT_ALLOW_SANDBOX_SIMULATION=false`** to call the real Khalti sandbox API instead of the local simulation.
- **Restart the backend after editing `backend/.env`**: `get_settings()` in `backend/app/config.py` uses `@lru_cache`, so an already-running `uvicorn` server will keep old settings until restarted.
- **Never put `KHALTI_SECRET_KEY` in frontend environment variables** (`VITE_*`). All Khalti API calls happen strictly on the backend.

---

## Section 6: How the Khalti Payment Integration Works

> **Core Principle:** The frontend **never** decides whether a payment succeeded. Only the backend verifies the transaction with Khalti and finalizes the invoice.

### End-to-End Chronological Flow

1. **Cashier selects Khalti:** In `PosCheckoutPage.tsx`, the cashier chooses **Khalti QR** (`provider = "khalti_test"`).
2. **POS creates a draft invoice:** Clicking **Checkout & Pay** sends `POST /api/v1/stores/{store_id}/invoices`. The backend calculates subtotal, discount, tax, and total server-side and creates an `Invoice` with `status = "draft"` and `payment_method = "khalti"`.
3. **Backend initiates payment with Khalti:** The frontend calls `POST /api/v1/stores/{store_id}/payments/initiate` with `{ invoice_id, provider: "khalti_test" }`.
4. **Backend sends payment details to Khalti:** `initiate_payment()` converts `invoice.total` (NPR) to integer **paisa** using exact `Decimal` arithmetic (`ROUND_HALF_UP`), generates a unique `purchase_order_id`, and sends `POST` to `KHALTI_INITIATE_URL` with `Authorization: Key <KHALTI_SECRET_KEY>`, `return_url`, `website_url`, `amount` (paisa), `purchase_order_id`, `purchase_order_name`, and `customer_info` (if `customer_name` is present).
5. **Khalti returns `pidx` and `payment_url`:** Khalti responds with a unique payment identifier (`pidx`) and hosted checkout URL (`payment_url`).
6. **Backend stores payment & marks invoice `pending_payment`:** `initiate_payment()` stores `pidx` in `Payment.provider_ref`, `payment_url` in both `Payment.checkout_url` and `Payment.qr_payload`, a sanitized summary in `Payment.raw_response` (no secrets), and transitions the invoice to `pending_payment` (via `public.mark_invoice_pending_payment()` on PostgreSQL) in one transaction.
7. **Frontend renders dynamic QR code:** `PosCheckoutPage.tsx` opens the **Pay with Khalti** modal, validates `checkout_url` with `safeHttpUrl()`, renders a scannable `QRCodeSVG`, and provides an HTTPS **Open Khalti checkout** link.
8. **Customer scans & pays:** The customer scans the QR code (or opens the link) and completes payment on Khalti's hosted checkout page.
9. **POS polls the backend:** While the modal is open and non-terminal, `PosCheckoutPage.tsx` polls `POST /api/v1/stores/{store_id}/payments/{payment_id}/check` every **4 seconds** (or when the cashier clicks **Check Payment Status**).
10. **Backend performs server-side Khalti Lookup:** `check_payment_status()` delegates to `verify_payment()`, which locks the `Payment` and `Invoice` rows (`SELECT ... FOR UPDATE`) and calls `POST` to `KHALTI_LOOKUP_URL` using the stored `Payment.provider_ref` (`pidx`) — never trusting client-supplied tokens or query parameters.
11. **Backend validates `pidx`, status, and exact amount:** It verifies that Khalti's returned `pidx` matches `Payment.provider_ref`, `status` is `"Completed"`, and `total_amount` (in paisa) equals the exact invoice total in paisa.
12. **Backend marks payment `verified`:** On PostgreSQL, `verify_payment()` calls `public.mark_payment_verified()` (`SECURITY DEFINER`), setting `status = 'verified'` and `verified_at`.
13. **Backend finalizes the invoice:** Inside the **same database transaction**, `finalize_invoice(..., commit=False)` calls `public.finalize_verified_invoice()` on PostgreSQL (or atomic SQLite updates), setting `invoices.status = 'paid'` and `finalized_at`.
14. **Stock is deducted & movements recorded:** `finalize_verified_invoice()` deducts `products.stock` (for `'sale'`) or increases it (for `'purchase'`), inserts rows into `stock_movements`, and commits once.
15. **Frontend displays receipt:** Only when `POST .../check` returns `status === "verified"` **and** `invoice.status === "paid"` does `PosCheckoutPage.tsx` close the modal, clear the cart, and display the printable receipt.

### Responsibilities Summary

| Layer | Responsibility |
| :--- | :--- |
| **Frontend (`PosCheckoutPage.tsx`)** | Cart UI, invoking `/invoices` and `/payments/initiate`, rendering `QRCodeSVG` from `checkout_url`, polling `POST /payments/{id}/check`, showing receipt only after finalized invoice is returned. |
| **Backend (`FastAPI`)** | Holding `KHALTI_SECRET_KEY`, converting NPR to paisa, calling Khalti Initiate & Lookup APIs, validating `pidx` and `total_amount`, coordinating verification + stock finalization in one transaction. |
| **Khalti API** | Hosting the checkout page (`payment_url`), processing wallet/bank payment, and reporting authoritative transaction status via `/epayment/lookup/`. |
| **Database (PostgreSQL / SQLite)** | Enforcing row locks (`FOR UPDATE`), one-verified-payment-per-invoice uniqueness, RLS tenant isolation, and atomic stock updates via `SECURITY DEFINER` functions. |

---

## Section 7: Important Implementation Details

### Key Files and Responsibilities

| File | Responsibility |
| :--- | :--- |
| `backend/app/config.py` | `Settings` class: Khalti env/URL resolution, sandbox vs. production mismatch validation, `validate_khalti_config()`, `@lru_cache` on `get_settings()`. |
| `backend/app/routes/payments.py` | Exposes `POST /stores/{store_id}/payments/initiate`, `POST /stores/{store_id}/payments/verify`, `POST /stores/{store_id}/payments/{payment_id}/check`, and read-only `GET /stores/{store_id}/payments/{payment_id}`. |
| `backend/app/services/payment_service.py` | `initiate_payment()`, `_initiate_khalti_epayment()`, `_npr_to_paisa()`, `_lookup_khalti_epayment()`, `verify_payment()`, `check_payment_status()`. |
| `backend/app/services/pos_service.py` | `create_invoice()` (server-side totals/tax) and `finalize_invoice()` (delegates to `public.finalize_verified_invoice` on PostgreSQL; atomic stock update on SQLite). |
| `backend/app/schemas/pos.py` | `PaymentInitiateRequest`, `PaymentVerifyRequest`, `PaymentOut` (includes `checkout_url`), `PaymentCheckResponse`, `InvoiceOut`. |
| `backend/app/models/payment.py` | `Payment` ORM model (`provider_ref`, `amount`, `payment_method`, `checkout_url`, `qr_payload`, `expires_at`, `raw_response`, `status`, `verified_at`). |
| `backend/app/models/invoice.py` | `Invoice` ORM model (`total`, `status`, `order_type`, `payment_method`, `finalized_at`). |
| `frontend/src/api/client.ts` | `Payment`, `PaymentCheckStatus`, `PaymentCheckResponse`, `Invoice` TypeScript interfaces and `apiFetch()`. |
| `frontend/src/pages/PosCheckoutPage.tsx` | Checkout mutation, Khalti QR modal, `useQuery` 4-second polling on `POST .../check`, terminal state handling, receipt modal, and void-on-cancel. |

### Database Functions, Migrations & RLS Policies

- **Migration `9c4e7b1a2d3f_add_mark_invoice_pending_payment_function.py`**:
  - Adds `public.mark_invoice_pending_payment(p_store_id uuid, p_invoice_id uuid)` (`SECURITY DEFINER`) so cashiers can transition an invoice from `draft`/`pending` to `pending_payment` during initiation without broad `UPDATE` privileges on `invoices`.
- **Migration `a3d1f8c2e4b9_add_finalize_verified_invoice_function.py`**:
  - Creates partial unique index `uq_payments_one_verified_per_invoice` on `public.payments (invoice_id) WHERE status = 'verified'`.
  - Tightens `payments` RLS (`payments_insert_members` requires `status IN ('pending', 'initiated') AND verified_at IS NULL`; `payments_update_members` allows updates only on `pending`/`initiated` rows and blocks setting `status = 'verified'`).
  - Restricts `pasaley_app` `UPDATE` privileges on `public.payments` to `(status, raw_response)` only.
  - Adds `public.mark_payment_verified(p_store_id, p_payment_id, p_raw_response)` (`SECURITY DEFINER`) to mark a payment `verified` after verifying active store membership, row locks, and exact `amount = invoice.total`.
  - Adds `public.finalize_verified_invoice(p_store_id, p_invoice_id)` (`SECURITY DEFINER`) to validate exactly 1 `verified` payment covering `invoice.total`, validate `order_type IN ('sale', 'purchase')`, atomically update `products.stock` + `products.updated_at`, insert `stock_movements`, and mark the invoice `paid`.

### Statuses and Behavior

- **Payment statuses (`Payment` model constraint):** `'pending'`, `'initiated'`, `'successful'`, `'verified'`, `'failed'`, `'expired'`, `'refunded'`. (Real Khalti checkout creates `'initiated'` and transitions to `'verified'`, `'failed'`, or `'expired'`.)
- **Invoice statuses (`Invoice` model constraint):** `'draft'`, `'pending_payment'`, `'pending'`, `'paid'`, `'cancelled'`, `'refunded'`.
- **Duplicate verification prevention:** `verify_payment()` and `check_payment_status()` lock `Payment` (`FOR UPDATE`), return idempotently if already `verified` + `paid` on `/check` (or `409` on `/verify`), and `uq_payments_one_verified_per_invoice` blocks a second verified payment at the DB level.
- **Amount validation:** `_npr_to_paisa()` converts NPR to integer paisa (`Decimal` + `ROUND_HALF_UP`). Lookup requires `data.total_amount == expected_paisa` (and DB functions require `payment.amount == invoice.total`). Mismatches mark the payment `failed` and reject finalization.
- **Pending / Expired / Canceled handling:**
  - Khalti `Pending` or `Initiated` -> keeps `payment.status = "initiated"`, `/check` returns `status: "pending"` (`invoice: null`), frontend continues polling.
  - Khalti `Expired` -> marks `payment.status = "expired"`, `/check` returns `status: "expired"`, frontend stops polling.
  - Khalti `User canceled` -> marks `payment.status = "failed"`, `/check` returns `status: "failed"`, frontend stops polling.
- **Timeouts & network errors:** `KHALTI_HTTP_TIMEOUT` is `10.0s` total / `5.0s` connect. Timeouts return `504`, network/HTTP/invalid JSON errors return `502` without marking the payment `failed`, and the frontend shows a temporary connection notice and keeps retrying.

---

## Section 8: Testing Khalti

### Sandbox Test Wallet Credentials (from Official Khalti Docs)

Official documentation: <https://docs.khalti.com/getting-started/>

> **Warning:** These are **public Khalti sandbox test credentials** documented by Khalti for testing only — **not** real accounts or real money.

| Credential | Value(s) |
| :--- | :--- |
| **Test Khalti IDs (Mobile Numbers)** | `9800000000`, `9800000001`, `9800000002`, `9800000003`, `9800000004`, `9800000005` |
| **Test MPIN** | `1111` |
| **Test OTP** | `987654` |

*(If a shared test wallet hits a concurrent request or balance error, switch to another number from the list above.)*

### Step-by-Step Sandbox Testing Procedure

1. **Configure `backend/.env`** using the sandbox settings from [Section 4](#section-4-environment-configuration) (`KHALTI_ENV=sandbox`, your `KHALTI_SECRET_KEY`, and `PAYMENT_ALLOW_SANDBOX_SIMULATION=false`).
2. **Start the backend** in PowerShell (from repo root):
   ```powershell
   .\start_backend.ps1
   ```
3. **Start the frontend** in a second PowerShell window (from repo root):
   ```powershell
   .\start_frontend.ps1
   ```
4. **Log in** at <http://localhost:5173> using an owner, manager, or cashier account for a store that has products in stock.
5. **Create a sale:** Add at least one in-stock product to the cart on the POS Checkout page.
6. **Select Khalti:** Change **Payment Method** from **Cash** to **Khalti QR**.
7. **Generate the QR code:** Click **Checkout & Pay**. The **Pay with Khalti** modal opens with a QR code and an **Open Khalti checkout (HTTPS)** link.
8. **Scan or open checkout:** Scan the QR code with your phone (or click **Open Khalti checkout (HTTPS)** in a browser tab) to open `test-pay.khalti.com`.
9. **Complete the sandbox payment:** Enter one of the test mobile numbers (e.g., `9800000000`), MPIN `1111`, and OTP `987654`.
10. **Return to the POS and observe polling:** Within ~4 seconds (or immediately upon clicking **Check Payment Status**), `POST /payments/{id}/check` verifies the transaction with Khalti.
11. **Confirm invoice & receipt:** The modal closes, the cart clears, and **Receipt #...** appears (`invoice.status === "paid"`).
12. **Confirm stock decreased:** Check **Inventory** or **Stock Operations** to verify `stock_qty` decreased by the sold quantity and a `'sale'` stock movement was recorded.

### Automated Tests (Mocked HTTP)

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_khalti_initiation.py backend/tests/test_khalti_verification.py -v
```

```powershell
cd frontend
npm test
```

---

## Section 9: Troubleshooting

| Issue / Error | Likely Cause | Solution |
| :--- | :--- | :--- |
| **HTTP 400 Bad Request** | Zero/negative invoice total, amount mismatch, expired session, or client `simulate_outcome` sent when real Khalti is enabled. | Ensure cart total > `0.00`, initiate a fresh payment if expired, and do not send `simulate_outcome`. |
| **HTTP 401 / 403** | Expired/missing JWT, user lacks `pos:checkout` / `payment:verify`, or Khalti rejected `KHALTI_SECRET_KEY`. | Re-login to POS; verify `KHALTI_SECRET_KEY` in `backend/.env` matches your `test-admin.khalti.com` sandbox key and restart backend. |
| **HTTP 502 Bad Gateway** | Khalti returned HTTP 4xx/5xx, network unreachable, malformed JSON, `pidx` mismatch, or unsupported status. | Check the error message in the response/logs (secret is redacted). Confirm `KHALTI_INITIATE_URL` and `KHALTI_LOOKUP_URL` use `https://dev.khalti.com/...`. |
| **HTTP 504 Gateway Timeout** | Khalti sandbox did not respond within `10s` (`5s` connect). | Retry via **Check Payment Status** or wait for the next 4s poll. |
| **Invalid sandbox mobile / PIN** | Wrong test number, MPIN, or OTP, or shared test wallet busy. | Use `9800000000`–`9800000005`, MPIN `1111`, OTP `987654` (try another number if busy). |
| **QR code not appearing / order completed immediately** | Payment Method dropdown defaulted back to **Cash** after page reload (`provider` resets to `"cash"`). | Ensure **Khalti QR** is selected before clicking **Checkout & Pay**. |
| **QR code contains JSON (`{"provider":"khalti_test",...}`) instead of a URL** | Backend is still running in local simulation mode (`PAYMENT_ALLOW_SANDBOX_SIMULATION=true` or backend was not restarted after editing `.env`). | Set `PAYMENT_ALLOW_SANDBOX_SIMULATION=false` in `backend/.env` and **restart `uvicorn`** (`get_settings()` is `@lru_cache` cached). |
| **Payment stays `Pending payment`** | Customer has not completed payment on Khalti yet, or closed Khalti tab before submitting OTP. | Complete payment on Khalti or cancel the modal (`X`) to void the unpaid invoice. |
| **Completed in Khalti but POS not updating** | Frontend tab was closed/reloaded during payment, or `uvicorn` has stale config, or `check` returned transient network error. | Click **Check Payment Status**; verify backend logs for `POST /payments/{id}/check`. |

> **Note on Sandbox Availability:** Khalti support informed our team that the Khalti sandbox environment may be unavailable outside office hours. This is operational information received from support rather than a guaranteed permanent API rule; if `dev.khalti.com` returns `502`/`504` late at night or on holidays, re-test during Khalti support/office hours.

---


## Section 11: Sandbox vs. Production

| Aspect | Sandbox (`KHALTI_ENV=sandbox`) | Production (`KHALTI_ENV=production`) |
| :--- | :--- | :--- |
| **Initiate URL** | `https://dev.khalti.com/api/v2/epayment/initiate/` | `https://khalti.com/api/v2/epayment/initiate/` |
| **Lookup URL** | `https://dev.khalti.com/api/v2/epayment/lookup/` | `https://khalti.com/api/v2/epayment/lookup/` |
| **Secret Key** | Sandbox key from `test-admin.khalti.com` | Live merchant secret key from production Khalti merchant portal |
| **Return / Website URLs** | `http://localhost:5173/...` allowed | **Must** be valid `https://` URLs (enforced by `validate_khalti_config()`) |
| **Runtime Security** | `APP_ENV=development` allowed | `APP_ENV=production` requires `DEBUG=false`, `PAYMENT_ALLOW_SANDBOX_SIMULATION=false`, and strong `JWT_SECRET_KEY` (>= 32 chars) |

Before going live:
1. Obtain approved **production Khalti merchant credentials** and configure `KHALTI_ENV=production` with HTTPS `KHALTI_RETURN_URL` and `KHALTI_WEBSITE_URL`.
2. Test production checkout end-to-end with a small real transaction in a controlled environment (sandbox tests do not replace production verification).
3. **Settlement / Merchant Account Ownership Note:** Currently, `Settings` configures a single central `KHALTI_SECRET_KEY` per backend deployment; multi-store production settlement and merchant account ownership arrangements have **not** been finalized or implemented per-store.

---

## Section 12: Useful References

- **Official Khalti Documentation (Getting Started):** <https://docs.khalti.com/getting-started/>
- **Khalti Sandbox Merchant Dashboard:** <https://test-admin.khalti.com>
- **Project Source Files:**
  - `backend/app/config.py`
  - `backend/app/routes/payments.py`
  - `backend/app/services/payment_service.py`
  - `backend/app/services/pos_service.py`
  - `backend/app/schemas/pos.py`
  - `backend/app/models/payment.py`
  - `backend/app/models/invoice.py`
  - `backend/migrations/versions/9c4e7b1a2d3f_add_mark_invoice_pending_payment_function.py`
  - `backend/migrations/versions/a3d1f8c2e4b9_add_finalize_verified_invoice_function.py`
  - `frontend/src/api/client.ts`
  - `frontend/src/pages/PosCheckoutPage.tsx`
