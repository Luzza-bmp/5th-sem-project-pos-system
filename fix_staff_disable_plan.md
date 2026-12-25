# Implementation Plan: Fix Staff Disable 500 Error & Disappearing Staff (PostgreSQL RLS)

## 1. Overview & Root Cause Analysis

- **Worktree & Branch:** `/home/dhunjuwork/Projects/Pasaley-fix-staff-disable` on branch `fix/staff-disable-rls` (branched from `Dhunju`).
- **Symptom:** Clicking **Disable** on a staff member in **Staff & Permissions** returned a **500 Internal Server Error** and appeared to do nothing; on subsequent loads/refetches, the staff member vanished from the list.

### Exact Root Cause (PostgreSQL RLS)

1. In `backend/migrations/versions/f3b9d2c1a4e5_sync_extended_schema_and_supabase_rls.py` (lines 286–303), the RLS helper `public.shares_store_with_user(target_user_id uuid)` checks `AND m2.status = 'active'`:
   ```sql
   SELECT EXISTS (
       SELECT 1
       FROM public.members AS m1
       JOIN public.members AS m2 ON m1.store_id = m2.store_id
       WHERE m1.user_id = public.current_app_user_id()
         AND m1.status = 'active'
         AND m2.user_id = target_user_id
         AND m2.status = 'active'
   );
   ```
2. When an owner clicks **Disable**, `PATCH /stores/{store_id}/members/{member_id}` (`backend/app/routes/stores.py:202-275`) sets `member.is_active = False` (which sets `members.status = 'inactive'` via the hybrid property in `backend/app/models/member.py`) and calls `db.commit()` (line 258).
3. Immediately after commit, line 261 runs `user = db.get(User, member.user_id)`. Under PostgreSQL RLS (`users_select_store_coworkers` → `USING (public.shares_store_with_user(id))`), `m2.status = 'active'` is now `FALSE`, so `db.get(User, ...)` returns `None`.
4. Line 262 (`assert user is not None`) raises `AssertionError` → **HTTP 500 Internal Server Error**.
5. Because the `PATCH` failed, `StaffSettingsPage.tsx` runs `onError` (showing the 500 error) and skips `queryClient.invalidateQueries` → visually "nothing happened".
6. Because `db.commit()` already succeeded before the 500, `members.status` is now `'inactive'` in PostgreSQL. On subsequent page load/refetch, `GET /stores/{store_id}/members` (`stores.py:172-199`) runs an inner `.join(User, User.id == StockMember.user_id)`, which drops the row because RLS hides the inactive member's `public.users` row → the staff member **vanishes from the list** and cannot be re-enabled in the UI.

> **Data Safety Note:** The staff member is **not deleted** from the database; their row remains in `public.members` with `status = 'inactive'`. Applying the migration immediately restores them in the Staff & Permissions table as **Disabled** with an **Enable** button.

---

## 2. Flaws Identified & Suggestions

### 2.1 Database / RLS (`f3b9d2c1a4e5`)
- `public.shares_store_with_user` checks `m2.status = 'active'`, which contradicts `members_select_active_members` (allowing active store members to read all `members` rows in the store regardless of status).
- **Important:** `m1.status = 'active'` **must remain** so disabled users cannot read coworkers' `public.users` rows.

### 2.2 Backend (`backend/app/routes/stores.py`)
- `assert user is not None` at line 262 is a runtime `assert` in production route code and executes *after* `db.commit()`. Fetch `user = db.get(User, member.user_id)` **before** mutating/committing and raise `HTTPException(status_code=404, detail="User not found")` if missing.
- The audit log summary (`stores.py:256`) omits the target staff member's name/email (`Updated staff member role=..., active=..., salary=...`), making audit history harder to read.
- **Minor RLS/API alignment note:** `members_update_managers` RLS allows `ARRAY['owner', 'manager']` while `update_member_role` requires `staff:manage` (owner-only by default). Keep this in mind if managers are ever granted `staff:manage`.

### 2.3 Frontend (`frontend/src/pages/StaffSettingsPage.tsx`)
- **No confirmation before disabling:** Clicking **Disable** immediately revokes the staff member's store access with no confirmation prompt.
- **No pending/disabled state on toggle button:** The Disable/Enable button (lines 279–285) has no `disabled` or per-row loading state while `toggleMemberMutation.isPending`, allowing accidental double-clicks.
- **Stale error banner:** `toggleMemberMutation` (as well as `createStoreMutation` and `acceptInviteMutation`) never clears `errorMsg` on start/success, leaving old error banners stuck on screen after a later action succeeds.
- **Visual distinction for disabled rows:** Disabled staff rows look visually identical to active rows except for the status badge; subtle row dimming improves clarity.
- **Owner disable button mismatch:** The UI hides Disable/Enable for all `owner` rows (`m.role !== "owner"` at line 278), whereas the backend supports disabling another owner when `activeOwnerCount > 1` (while still blocking self-deactivation and disabling the sole active owner).

### 2.4 Test Suite Gaps
- `backend/tests/test_authorization_tenancy.py` (lines 90–94) does not assert `status_code == 200` on the disable `PATCH`, does not verify the disabled staff member still appears in `GET /members` with `is_active: False`, and does not test re-enabling.
- `backend/tests/test_postgres_rls.py` has no test verifying `shares_store_with_user` returns `True` for an active member viewing an `inactive` coworker and `False` for an `inactive` member viewing an active coworker.

---

## 3. Confirmed Decisions

1. **RLS visibility scope:** Restrict inactive coworker visibility to **owner/manager only** (in `public.shares_store_with_user`, `members_select_active_members`, and `list_store_members`).
2. **Disable confirmation:** Show a confirmation modal before disabling a staff member (no confirmation needed to re-enable).
3. **Permanent Remove action:** Add a separate permanent **Remove** action (`DELETE /stores/{store_id}/members/{member_id}` + PostgreSQL `DELETE` grant & `members_delete_owners` RLS policy + UI confirmation modal).
4. **Owner protection:** Keep **Disable** (and **Remove**) hidden for all owners; one owner cannot disable or remove another owner (enforced in both UI and backend).

---

## 4. Phased Implementation Plan

### Phase 1 — Database Migration (`backend/migrations/versions/`)
- Create a new Alembic migration (`d4f8b2e6a9c1_fix_staff_disable_rls_and_member_delete.py`) revising `c2e7a9d4b1f8`.
- **`upgrade()`** (PostgreSQL only):
  - Run `CREATE OR REPLACE FUNCTION public.shares_store_with_user(target_user_id uuid)` allowing `m2.status = 'active' OR m1.role IN ('owner', 'manager')` while keeping `m1.status = 'active'`.
  - Preserve `SECURITY DEFINER`, `SET search_path TO 'pg_catalog', 'public'`, `OWNER TO postgres`, `REVOKE ALL ... FROM PUBLIC`, and `GRANT EXECUTE ... TO pasaley_app`.
  - Tighten `members_select_active_members` on `public.members` so inactive member rows are visible only to `owner` and `manager`.
  - Grant `DELETE` on `public.members` to `pasaley_app` and create `members_delete_owners` policy restricting deletion to `owner` for non-owner, non-self members.
- **`downgrade()`** (PostgreSQL only):
  - Drop `members_delete_owners`, revoke `DELETE` on `public.members`, restore `members_select_active_members`, and restore `shares_store_with_user`.

### Phase 2 — Backend Hardening (`backend/app/routes/stores.py`)
- In `list_store_members`: filter `StockMember.is_active.is_(True)` when `ctx.membership.role not in ("owner", "manager")` so SQLite matches PostgreSQL RLS.
- In `update_member_role`:
  - Fetch `user = db.get(User, member.user_id)` **before** mutating/committing and raise `HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")` if `user is None` (removing `assert user is not None`).
  - Block disabling any `owner` account (`400 "Owner accounts cannot be disabled"`).
  - Include the target member's name and email in the `log_audit` summary.
- Add `DELETE /{store_id}/members/{member_id}` (`204 No Content`) requiring `staff:manage`, blocking self-removal and owner removal, logging `staff.remove` audit entry, and deleting the `StockMember` row.

### Phase 3 — Frontend UX & Safety (`frontend/src/pages/StaffSettingsPage.tsx`)
- Track `togglingMemberId` and `removingMemberId` to disable the row's action buttons and show pending labels (`Disabling...` / `Enabling...` / `Removing...`).
- Clear `errorMsg` in `onMutate` / `onSuccess` for `toggleMemberMutation`, `removeMemberMutation`, `createStoreMutation`, and `acceptInviteMutation`.
- Add confirmation modals for disabling a staff member (`Cancel` / `Confirm Disable`) and permanently removing a staff member (`Cancel` / `Permanently Remove`).
- Subtly dim disabled rows (`opacity: 0.72`) so disabled staff are clearly distinguished from active staff.
- Keep Disable/Enable and Remove hidden for all `owner` rows (`m.role !== "owner"`).

### Phase 4 — Tests & Documentation
- **`backend/tests/test_postgres_rls.py`**:
  - Add a test provisioning a store with an owner and a cashier, setting the cashier's `status = 'inactive'`, and asserting:
    1. Active owner still sees the cashier in `public.users` and `shares_store_with_user(cashier)` returns `True`.
    2. Inactive cashier gets `False` for `shares_store_with_user(owner)` and `0` rows from `public.users` for the owner.
    3. Cross-tenant isolation still holds.
- **`backend/tests/test_authorization_tenancy.py`**:
  - Assert `PATCH` disable returns `200` with `is_active is False`.
  - Assert `GET /members` still lists the disabled cashier.
  - Assert `PATCH` re-enable returns `200` with `is_active is True` and restores store access.
- **`frontend/src/pages/StaffSettingsPage.test.tsx`**:
  - Add tests for disabling (including confirmation if enabled), pending button state, clearing error banners, and re-enabling a disabled staff member.
- **`database_setup.md`**:
  - Document the new migration updating `public.shares_store_with_user`.

---

## 5. Verification Checklist

1. **Backend test suite:**
   ```bash
   cd backend && ../.venv/bin/pytest
   ```
2. **PostgreSQL RLS tests** (when `TEST_POSTGRES_URL` is configured):
   ```bash
   cd backend && TEST_POSTGRES_URL=... ../.venv/bin/pytest tests/test_postgres_rls.py
   ```
3. **Alembic migration check:**
   ```bash
   cd backend && ../.venv/bin/alembic upgrade head
   ```
   Verify on PostgreSQL/Supabase that the previously disabled staff member reappears in Staff & Permissions as **Disabled** and can be re-enabled.
4. **Frontend tests, build, and lint:**
   ```bash
   cd frontend && npm test && npm run build && npm run lint
   ```
