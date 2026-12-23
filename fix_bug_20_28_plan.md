# Implementation Plan: Fix BUG-20 through BUG-28

## 1. Overview & Worktree Setup

- **Worktree Path:** `/home/dhunjuwork/Projects/Pasaley-bug-20-28`
- **Branch:** `fix/bug-20-28` (branched from `Dhunju` at `7351dd0`)
- **`.agents` Symlink:** `/home/dhunjuwork/Projects/Pasaley-bug-20-28/.agents -> /home/dhunjuwork/Projects/Pasaley/.agents`
- **Environment Note:** `backend/.env` is not copied or read directly; `backend/tests/test_postgres_rls.py` automatically falls back to the main worktree's `backend/.env` via `git rev-parse --git-common-dir`.
- **Database Migration:** No Alembic migration is required (`payments.amount` already has `CHECK (amount >= 0)` via `ck_payment_amount_nonnegative` in `backend/app/models/payment.py`).

---

## 2. Per-Bug Root Cause, Flaws/Edge Cases & Implementation Approach

### BUG-20: Popover Overlap & No Escape/Click-Outside Close (`frontend/src/App.tsx`)

- **Root Cause:**
  - The global search dropdown (`searchResults`) and notifications drawer (`showNotifDrawer`) are controlled by independent state variables. Opening one does not close the other, so both `.search-dropdown` panels overlap at `z-index: 60`.
  - Neither popover closes on `Escape`, click-outside (`mousedown`), route navigation, or active store switch.
  - In-flight debounced search requests can resolve after the user clears/closes search and reopen a ghost dropdown.
- **Implementation Approach:**
  - Add `searchContainerRef` and `notifContainerRef` (`useRef<HTMLDivElement>(null)`), `showSearchDropdown` state (or clear results on close), and `useLocation()` to close both popovers on route change.
  - Enforce mutual exclusion: toggling notifications open closes the search dropdown; focusing/typing in the search input closes `showNotifDrawer`.
  - When either popover is open, attach document `mousedown` (closing both if target is outside both refs) and `keydown` (`Escape` closes both) listeners, cleaning them up on unmount/close.
  - Add a cancellation flag (`let cancelled = false` in `useEffect` cleanup) for the debounced search fetch so stale responses cannot reopen the dropdown.
  - On `activeStoreId` change, close `showNotifDrawer`, clear `searchQuery`, and clear `searchResults`.
  - Add `aria-expanded={showNotifDrawer}` and `aria-haspopup="true"` on the notifications toggle button.

---

### BUG-21: Missing `@media print` Styles (`frontend/src/index.css`, `OrdersHistoryPage.tsx`, `PosCheckoutPage.tsx`, `InvoicesReportsPage.tsx`)

- **Root Cause & Critical Nuance:**
  - `frontend/src/index.css` has no `@media print` rules, so `window.print()` prints `.sidebar`, `.topbar`, `.modal-backdrop`, and action buttons.
  - `window.print()` is called in **three** places:
    1. `frontend/src/pages/OrdersHistoryPage.tsx:350` (inside receipt `.modal-backdrop > .modal-card`)
    2. `frontend/src/pages/PosCheckoutPage.tsx:712` (inside paid receipt `.modal-backdrop > .modal-card`)
    3. `frontend/src/pages/InvoicesReportsPage.tsx:112` (full-page report, no modal)
  - **Flaw to avoid:** Naively hiding `.modal-backdrop` in `@media print` would hide the receipt itself when printing from Orders or POS; naively hiding `.page-content` would make `InvoicesReportsPage` print blank.
- **Implementation Approach:**
  - Add `.receipt-print-modal` to the receipt `.modal-backdrop` in `OrdersHistoryPage.tsx` and `PosCheckoutPage.tsx`.
  - Add `.no-print` to the modal action button rows (Print / Close / Done) and to the report toolbar buttons in `InvoicesReportsPage.tsx`.
  - In `frontend/src/index.css`, add `@media print`:
    - Hide `.sidebar`, `.topbar`, `.search-dropdown`, and `.no-print`.
    - Reset `body`, `.app-shell`, `.main-area`, and `.page-content` (`background: #fff`, `padding: 0`, `margin: 0`, `max-width: none`, `display: block`) and `.card` (`box-shadow: none`, `break-inside: avoid`).
    - Hide non-receipt `.modal-backdrop:not(.receipt-print-modal)`.
    - When a receipt modal is open (`.page-content:has(.receipt-print-modal) > * > :not(.receipt-print-modal)`), hide background page siblings and reset `.receipt-print-modal` (`position: static; inset: auto; background: none; padding: 0; display: block`) and its `.modal-card` (`box-shadow: none; border: none; max-width: 100%; padding: 0; margin: 0`).

---

### BUG-22: Activity Filter Fires Per Keystroke Without Resetting Page (`frontend/src/pages/ActivitySearchPage.tsx`)

- **Root Cause:**
  - `deviceFilter` is directly in the `useEffect` dependency array (`[loadFeed, page, deviceFilter]`), firing an API request on every keystroke without resetting `page` to `1`.
  - Clicking the `Filter` button when `page > 1` calls both `setPage(1)` and `void loadFeed(1, deviceFilter)`, causing a double fetch.
  - `error` is never cleared on subsequent fetches, and `page` is not reset when switching `activeStore`.
- **Implementation Approach:**
  - Split `deviceInput` (controlled input value) from `appliedDevice` (active query filter).
  - Debounce `deviceInput` (300ms) into `appliedDevice` and support immediate submit via `<form onSubmit>` (Enter / Filter button), pending user confirmation on Question 1.
  - Always reset `page` to `1` whenever `appliedDevice` or `storeId` changes.
  - Drive fetching exclusively from `useEffect(() => { void loadFeed(page, appliedDevice); }, [loadFeed, page, appliedDevice])` and clear `setError(null)` at the start of `loadFeed` so clicking Filter never double-fetches.

---

### BUG-23: Stock Operations Refresh & Load More Buttons Missing `btn-secondary` (`frontend/src/pages/StockOperationsPage.tsx`)

- **Root Cause:**
  - Lines 388 (`Refresh`) and 449 (`Load More`) use bare `className="btn"`, which lacks background/border rules in `index.css` and falls back to default browser button styling.
- **Implementation Approach:**
  - Update both buttons to `className="btn btn-secondary"`.

---

### BUG-24: Unsafe `JSON.parse` in `OrdersHistoryPage` Receipt Render (`frontend/src/pages/OrdersHistoryPage.tsx`)

- **Root Cause:**
  - Lines 311–323 call `(JSON.parse(receiptInvoice.custom_items_json) as ...).map(...)` directly inside JSX without `try/catch` or `Array.isArray` validation. Corrupt or non-array JSON crashes the React tree.
- **Implementation Approach:**
  - Extract a pure helper `parseCustomItems(raw: string | null | undefined)` that catches `JSON.parse` errors, verifies `Array.isArray(parsed)`, validates/normalizes each item (`name`, finite `qty`, finite `line_total`), and returns `[]` on invalid input.

---

### BUG-25: Input Truncation & Table Cell Wrapping (`frontend/src/pages/PosCheckoutPage.tsx`, `frontend/src/pages/OrdersHistoryPage.tsx`)

- **Root Cause:**
  - `PosCheckoutPage.tsx:535`: A 3-column grid (`gridTemplateColumns: "1fr 1fr 1fr"`) inside the narrow cart sidebar leaves ~115px per input, truncating `placeholder="Default (0%)"` to `"Default (0%"` and cramping the Payment Method `<select>`.
  - `OrdersHistoryPage.tsx:143,150,151,167`: Bill # (`INV-00001`), Payment (`eSewa QR` / `CASH`), Total (`NPR 120.00`), and Date cells lack `whiteSpace: "nowrap"`, causing mid-token wrapping (`INV-\n00001`, `eSewa\nQR`).
- **Implementation Approach:**
  - In `PosCheckoutPage.tsx`, split the 3-column row into a 2-column row (`gridTemplateColumns: "1fr 1fr"`) for Discount and Tax Rate, and place Payment Method full-width below (preserving `placeholder={\`Default (\${activeSession.orderType === "sale" ? storeTaxRate : 0}%)\`}` so existing tests and clarity remain intact).
  - In `OrdersHistoryPage.tsx`, add `whiteSpace: "nowrap"` to the Bill #, Payment, Total, and Date `<td>` cells (and table `<th>` where appropriate); the card wrapper already has `overflowX: "auto"`.

---

### BUG-26: Error Hidden Behind Modal in `StaffSettingsPage` & Stale Profile Form State in `SettingsSecurityPage`

- **Root Cause:**
  - `StaffSettingsPage.tsx:187-214,246-250`: `saveMemberDetails` writes errors to page-level `errorMsg`, which renders behind the `position: fixed; z-index: 50` `.modal-backdrop` while `editingMember` stays open.
  - `SettingsSecurityPage.tsx:21-25`: `fullName`, `phone`, and `appLockEnabled` are initialized from `user` via `useState` once on mount with no `useEffect` syncing them when `user` updates (unlike `activeStore`, which has a sync `useEffect` at lines 33–44).
- **Implementation Approach:**
  - In `StaffSettingsPage.tsx`, add `editError` and `savingMember` state, clear `editError` on modal open/close/submit, render `editError` inside the Edit Staff `.modal-card`, and disable Save while submitting.
  - In `SettingsSecurityPage.tsx`, add a `useEffect` keyed on primitive fields `[user?.id, user?.full_name, user?.phone, user?.app_lock_enabled]` to sync `fullName`, `phone`, and `appLockEnabled` without clobbering unsaved profile edits when only `activeStore` refreshes.

---

### BUG-27: Zero-Total (`0.00`) Invoices Unpayable via `PaymentVerifyRequest` (`backend/app/schemas/pos.py`, `backend/app/services/payment_service.py`)

- **Root Cause:**
  - `InvoiceCreateRequest` allows `unit_price >= 0` and `discount == subtotal`, producing valid `0.00` invoices, and `initiate_payment` creates `Payment(amount=0.00)` (DB check constraint is already `amount >= 0`).
  - However, `PaymentVerifyRequest.paid_amount` (`backend/app/schemas/pos.py:220`) enforces `gt=0`, rejecting `0.00` with HTTP 422 and trapping the invoice in `pending_payment`.
- **Security & Provider Nuance:**
  - Changing `gt=0` to `ge=0` does not weaken non-zero payment integrity because `verify_payment` (`payment_service.py:172`) strictly enforces `paid_amount.quantize(Decimal("0.01")) == payment.amount.quantize(Decimal("0.01"))` (so `0.00` against a `120.00` invoice still fails with `400 Amount mismatch`).
  - In `_verify_with_provider` (`payment_service.py:71-136`), live eSewa/Khalti APIs reject `0.00` transactions; when `payment.amount == Decimal("0.00")` and `req.simulate_outcome == "success"`, short-circuit verification as zero-amount settled (while still honoring `simulate_outcome == "failed"` and `"timeout"`).
- **Implementation Approach:**
  - `backend/app/schemas/pos.py`: change `PaymentVerifyRequest.paid_amount` from `Field(gt=0, ...)` to `Field(ge=0, ...)`.
  - `backend/app/services/payment_service.py`: in `_verify_with_provider`, handle `payment.amount == Decimal("0.00")` before live eSewa/Khalti HTTP calls (after `failed` / `timeout` simulation checks).

---

### BUG-28: Non-Atomic `adjust_stock` & `reconcile_stock_count` Updates (`backend/app/routes/products.py`)

- **Root Cause:**
  - `adjust_stock` (`products.py:232-270`) performs a non-atomic read-modify-write (`new_qty = product.stock_qty + payload.delta_qty; product.stock_qty = new_qty`), risking lost updates and negative stock under concurrent requests.
  - `reconcile_stock_count` (`products.py:457-514`) has two races:
    1. Non-atomic `sc.status == "reconciled"` check allowing concurrent double-reconciliation and duplicate `StockMovement` rows.
    2. Unlocked per-product read-modify-write in arbitrary JSON order (risking lost updates and AB-BA deadlocks with `finalize_invoice`, which sorts by `str(product_id)`).
- **Implementation Approach:**
  - **`adjust_stock`:**
    - Use an atomic `update(Product)` filtered by `Product.id == product_id`, `Product.store_id == ctx.store.id`, and (when `payload.delta_qty < 0`) `Product.stock_qty >= abs(payload.delta_qty)`, with `.values(stock_qty=Product.stock_qty + payload.delta_qty).returning(Product.stock_qty)`.
    - If no row is returned, query `Product` existence to distinguish `404 Product not found` from `409 Conflict` (insufficient stock).
    - Use the returned `new_qty` as `balance_after` in `StockMovement`, commit, and return the updated `Product`.
  - **`reconcile_stock_count`:**
    - Atomically claim the reconciliation transition via `update(StockCount).where(StockCount.id == count_id, StockCount.store_id == ctx.store.id, StockCount.status != "reconciled").values(status="reconciled", reconciled_at=now)`. If `rowcount != 1`, fetch `StockCount` to return `404` (not found) or return `sc` idempotently (already reconciled).
    - Parse `sc.items_json` safely, validate `counted_qty >= 0`, and sort entries by `str(product_id)` (matching `pos_service.py:249` lock order).
    - Lock each `Product` row with `.with_for_update()` before computing `delta = counted_qty - p.stock_qty` and updating `p.stock_qty = counted_qty`, inserting `StockMovement`, and creating low-stock notifications.
    - Wrap in `try/except` with `db.rollback()` so any failure reverts `StockCount.status` back to `"open"`.

---

## 3. Additional Flaws / Suggestions Found

1. **`OrdersHistoryPage.tsx` Edit & Return Modals:** `handleSaveEdit` (`OrdersHistoryPage.tsx:44-62`) and `handleReturn` (`OrdersHistoryPage.tsx:75-90`) have the exact same hidden-error-behind-modal flaw as `StaffSettingsPage` (BUG-26), writing errors to page-level `error` behind `.modal-backdrop`.
2. **`ActivitySearchPage.tsx` Error & Store-Switch Reset:** `error` is never cleared on subsequent fetches, and `page` is not reset when switching `activeStore`.
3. **`App.tsx` Search Fetch Race:** In-flight debounced search requests can resolve after closing/clearing the search input and reopen the dropdown unless cancelled in `useEffect` cleanup.

---

## 4. Questions for User (with Recommended Answers)

1. **Q1 (BUG-22 — `ActivitySearchPage` filter UX):** Should typing in the device filter auto-search after a 300ms debounce (resetting to page 1) while keeping Enter / Filter button for immediate search, OR only search when clicking Filter / pressing Enter?
   - **Recommended:** 300ms debounced auto-filter + immediate submit on Enter / Filter button, always resetting `page` to `1` and never double-fetching.
2. **Q2 (BUG-27 — Zero-total invoices with eSewa/Khalti):** Should `0.00` invoices be allowed with any payment provider (short-circuiting external eSewa/Khalti HTTP calls when `amount == 0.00`), OR restrict `0.00` invoices to `provider="cash"` only?
   - **Recommended:** Allow `ge=0` for all providers and short-circuit external eSewa/Khalti HTTP verification when `amount == 0.00` (while keeping amount-mismatch and failed/timeout checks intact) so POS checkout never blocks a 100%-discounted cart if eSewa/Khalti was left selected.
3. **Q3 (BUG-26 — Scope extension to `OrdersHistoryPage`):** Should we also display in-modal errors inside the Edit Order and Return Order modals in `OrdersHistoryPage.tsx` (same hidden-behind-backdrop bug)?
   - **Recommended:** Yes — small, clean improvement that eliminates the exact same UX bug.

---

## 5. Test & Verification Plan

### Backend Tests
- **Targets:** `backend/tests/test_payments.py`, `backend/tests/test_stock_movements.py`, `backend/tests/test_pos_concurrency.py`
- **Cases:**
  - Zero-total (`0.00`) invoice initiation, verification (`paid_amount="0.00"`), finalization, and rejection of `paid_amount="0.00"` against a non-zero invoice (`400`).
  - Atomic `adjust_stock` (negative stock rejection -> `409`, valid delta -> accurate `balance_after`) and `reconcile_stock_count` (idempotent repeat call, no duplicate movements, rollback on error).
- **Command (from worktree root):**
  ```bash
  PYTHONPATH=backend /home/dhunjuwork/Projects/Pasaley/.venv/bin/python -m pytest backend/tests -v
  ```
  Verify `backend/tests/test_postgres_rls.py` executes and passes with `0 skipped`.

### Frontend Tests
- **Targets:** `App.test.tsx`, `ActivitySearchPage.test.tsx`, `StockOperationsPage.test.tsx`, `OrdersHistoryPage.test.tsx`, `PosCheckoutPage.test.tsx`, `StaffSettingsPage.test.tsx`, `SettingsSecurityPage.test.tsx`
- **Cases:**
  - Popover mutual exclusion, `Escape`, click-outside, and store-switch reset in `App.tsx`.
  - `ActivitySearchPage` no per-keystroke fetch, page reset to `1`, and no double fetch.
  - `StockOperationsPage` `btn-secondary` class on Refresh & Load More buttons.
  - `OrdersHistoryPage` malformed/non-array `custom_items_json` does not crash receipt modal, plus `white-space: nowrap` styling on Bill #, Payment, Total, and Date cells.
  - `StaffSettingsPage` edit error rendered inside modal; `SettingsSecurityPage` profile fields sync when `user` updates.
- **Command (from `frontend/`):**
  ```bash
  npm run lint && npm test && npm run build
  ```
