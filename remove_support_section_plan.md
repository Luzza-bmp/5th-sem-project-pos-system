# Implementation Plan: Remove Support & Issue Reporting and `support_email`

## 1. Overview & Decisions

This plan covers the full-stack removal of the **Support & Issue Reporting** feature and `support_email` field from Pasaley, based on the confirmed requirements:

- **Scope:** Full-stack removal of Support & Issue Reporting (`support_tickets` table, `/support/tickets` endpoints, models, schemas, frontend UI, and tests) **and** complete removal of `support_email` across frontend, backend, and database migration.
- **UI & File Rename:** Rename visible UI labels to **"Settings & Security"** (sidebar navigation, page heading, and subtitle) and rename `SettingsSupportPage.tsx` → `SettingsSecurityPage.tsx` (plus `SettingsSupportPage.test.tsx` → `SettingsSecurityPage.test.tsx`).
- **Worktree & Branch:** Work is isolated in `/home/dhunjuwork/Projects/Pasaley-remove-support` on branch `refactor/remove-support-section` (branched from `Dhunju`).

---

## 2. Phase 1 — Frontend Changes (`frontend/`)

### 2.1 Rename & Update `frontend/src/pages/SettingsSupportPage.tsx` → `frontend/src/pages/SettingsSecurityPage.tsx`
- Rename exported component `SettingsSupportPage` to `SettingsSecurityPage`.
- Remove unused imports: `LifeBuoy` and `Mail` from `lucide-react`, and `SupportTicket` from `../api/client`.
- Remove state and effects:
  - `supportEmail`, `tickets`, `ticketSubject`, `ticketCategory`, `ticketDesc`, and `storeId` (if unused).
  - The `useEffect` calling `GET /stores/${storeId}/support/tickets`.
  - `handleSubmitTicket`.
- In `handleSaveStore`, remove `support_email` from the `PATCH /stores/${activeStore.store_id}` request payload.
- In the Store Settings form, remove the `Support Email` `<input>` and adjust the grid wrapper around `currencyCode` so the currency `<select>` lays out cleanly.
- Update page header and subtitle:
  - Heading: `<h2>Settings & Security</h2>`
  - Subtitle: `Store settings, photo & color preferences, PIN application lock, and password management.`
- Remove the entire **Support & Issue Reporting** card (including the `mailto:` button, ticket submission form, and ticket list).

### 2.2 Update `frontend/src/App.tsx`
- Update import to `import { SettingsSecurityPage } from "./pages/SettingsSecurityPage";`.
- Update sidebar `NavLink` label from `Settings & Support` to `Settings & Security` (keep `/settings` route path).
- Update `<Route path="/settings" element={<SettingsSecurityPage />} />`.

### 2.3 Update `frontend/src/pages/AuthPage.tsx`
- Remove `support_email` from the store creation Zod schema (`z.string().optional()`).
- Remove any `support_email` form defaults/submission references (if present).
- Remove the `Support Email (optional)` `<input>` from the store creation form.

### 2.4 Update `frontend/src/api/client.ts`
- Remove `support_email?: string | null;` from `StoreSummary`.
- Remove `export interface SupportTicket { ... }`.

### 2.5 Rename & Update `frontend/src/pages/SettingsSupportPage.test.tsx` → `frontend/src/pages/SettingsSecurityPage.test.tsx`
- Update imports and `describe` block to `SettingsSecurityPage`.
- Remove `support_email` from `mockActiveStore` and from the expected `PATCH /stores/store-1` payload assertion.
- Remove the `/support/tickets` mock branch in `beforeEach`.
- Add an explicit test verifying:
  - The **"Support & Issue Reporting"** section and **"Support Email"** input are not rendered.
  - No API request is made to `/support/tickets`.

---

## 3. Phase 2 — Backend Changes (`backend/`)

### 3.1 Models
- **`backend/app/models/operations.py`**: Remove the `SupportTicket` ORM model.
- **`backend/app/models/__init__.py`**: Remove `SupportTicket` import and `__all__` export.
- **`backend/app/models/store.py`**: Remove the `support_email` column from `Store`.

### 3.2 Schemas
- **`backend/app/schemas/store.py`**: Remove `support_email` from `StoreCreate`, `StoreUpdate`, and `StoreOut`.
- **`backend/app/schemas/auth.py`**: Remove `support_email` from the store summary schema.

### 3.3 Routes
- **`backend/app/routes/operations.py`**:
  - Update router tag from `"Operations, Audit, Sync & Support"` to `"Operations, Audit & Sync"`.
  - Remove `SupportTicket` import, `SupportTicketCreate`, `SupportTicketOut`, `list_support_tickets` (`GET /support/tickets`), and `create_support_ticket` (`POST /support/tickets`).
- **`backend/app/routes/stores.py`**:
  - Remove `support_email` from store listing, store creation, the `PATCH` nullable fields tuple (`("address", "phone", "business_category", "store_photo_url")`), and invite acceptance response.
- **`backend/app/routes/auth.py`**:
  - Remove `support_email=store.support_email` when building store summaries.

### 3.4 SQLite Dev Column Sync
- **`backend/app/main.py`**:
  - Remove `("stores", "support_email", "VARCHAR(255)")` from `_sync_sqlite_columns()`.

---

## 4. Phase 3 — Database Migration (`backend/migrations/versions/`)

Create a new Alembic migration revising `a1c4e9b2d7f0` (e.g., `remove_support_tickets_and_support_email.py`):

- **`upgrade()`**:
  - If PostgreSQL (`op.get_bind().dialect.name == "postgresql"`): drop policies `support_tickets_select_members`, `support_tickets_insert_members`, and `support_tickets_update_members` on `public.support_tickets` using `DROP POLICY IF EXISTS`.
  - Drop index `ix_support_tickets_store_id` and drop table `support_tickets`.
  - Drop column `support_email` from `stores` using `with op.batch_alter_table("stores") as batch_op: batch_op.drop_column("support_email")` so it works cleanly on both PostgreSQL and SQLite.
- **`downgrade()`**:
  - Re-add `stores.support_email` (`sa.String(length=255), nullable=True`).
  - Recreate `support_tickets` table and `ix_support_tickets_store_id` index.
  - If PostgreSQL: re-grant `SELECT, INSERT, UPDATE` to `pasaley_app`, enable RLS, and recreate the 3 member policies (`support_tickets_select_members`, `support_tickets_insert_members`, `support_tickets_update_members`).

---

## 5. Phase 4 — Backend Tests & Documentation

- **`backend/tests/test_extended_features.py`**: Remove the `POST /api/v1/stores/{store_id}/support/tickets` test block and update any docstrings/comments mentioning Support.
- **`backend/tests/test_postgres_rls.py`**: Remove `"support_tickets"` from `EXPECTED_RLS_TABLES`.
- **Other backend tests** (e.g., `backend/tests/test_store_settings.py`): Inspect and update any remaining `support_email` assertions.
- **`README.md`**:
  - Update extended tables list (remove `support_tickets`).
  - Update file tree (`SettingsSecurityPage.tsx` / `SettingsSecurityPage.test.tsx`).
  - Update route table row (`Settings & Security` at `/settings`, remove support tickets mention).
- **`database_setup.md`**:
  - Document the new migration removing `support_tickets` and `stores.support_email`.
  - Update the active RLS table list.

---

## 6. Phase 5 — Verification Checklist

1. **Frontend tests, build, and lint:**
   ```bash
   cd frontend && npm test && npm run build && npm run lint
   ```
2. **Backend test suite:**
   ```bash
   cd backend && ../.venv/bin/pytest
   ```
   *(or `pytest` in the active virtual environment)*
3. **Alembic migration check:**
   - Verify `alembic heads` shows a single head.
   - Test `alembic upgrade head` (and `downgrade -1` → `upgrade head` against a dev/test DB if available).
4. **Repository grep check:**
   ```bash
   git grep -i -E "support_email|support_ticket|SupportTicket|SettingsSupport"
   ```
   Confirm zero code matches remain outside historical Alembic migrations (`f3b9d2c1a4e5`).

---

## 7. Risks, Pitfalls & Suggestions

- **Destructive DB Migration:** Dropping `support_tickets` and `stores.support_email` permanently deletes existing data. Back up any production or Supabase data before running `alembic upgrade head`.
- **Existing Local SQLite DB (`pasaley_dev.db`):** SQLite dev fallback uses `Base.metadata.create_all` and `_sync_sqlite_columns()` (which only adds columns). Existing local `pasaley_dev.db` files will retain the old `support_tickets` table and `support_email` column harmlessly unless recreated or migrated.
- **Historical Migrations:** Do **not** edit `f3b9d2c1a4e5_sync_extended_schema_and_supabase_rls.py`; always drop via a new forward migration revising `a1c4e9b2d7f0`.
- **Worktree Cleanup:** After merging `refactor/remove-support-section`, remove `../Pasaley-remove-support` with `git worktree remove ../Pasaley-remove-support`.
