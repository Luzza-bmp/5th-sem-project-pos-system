# Implementation Plan: Remove Email Verification Security Code Flow

## 1. Overview & Decisions

This plan covers the full-stack removal of the **6-digit email verification code** flow during registration and onboarding (`Verify Your Email` UI, `POST /api/v1/auth/resend-verification`, `POST /api/v1/auth/verify-email`, `EmailVerifyRequest`, `User.email_verified`, `User.verification_code`, and a new Alembic migration dropping both columns from `users`):

- **Scope:** Full-stack removal of email verification code generation, API endpoints, Pydantic schema fields, ORM model fields, SQLite column sync entries, frontend UI/state, and database columns via a forward Alembic migration.
- **Keep PIN App Lock:** Keep the optional post-login **Application Lock & PIN** (`pin_hash`, `app_lock_enabled`, `/auth/pin`, `/auth/pin/verify`, `SettingsSecurityPage.tsx`, and the lock modal in `App.tsx`).
- **Keep Production Config Guard:** Keep `Settings.validate_runtime_security()` rejecting `DEBUG=true` in production.
- **Why Removal Fixes Existing Flaws:**
  1. **Broken in production:** `/auth/resend-verification` had no SMTP or mail provider wired up—when `DEBUG=false`, it returned `"Verification code sent"` with no way for the user to receive a code.
  2. **Not enforced:** `email_verified` was never checked by `get_current_user` or any store/POS route, so it added onboarding friction without providing real 2FA or email ownership verification.
  3. **Debug-only bypass:** `/auth/verify-email` carried a hardcoded `"123456"` bypass and exposed `dev_code` when `DEBUG=true`.
- **Worktree & Branch:** Work is isolated in `/home/dhunjuwork/Projects/Pasaley-remove-email-verification` on branch `refactor/remove-email-verification` (branched from `Dhunju`).

---

## 2. Phase 1 — Frontend Changes (`frontend/`)

### 2.1 Update `frontend/src/pages/AuthPage.tsx`
- Remove `verifyCode` and `verifyMessage` state (`lines 46–47`).
- Remove `handleSendVerify` (`lines 129–146`) and `handleConfirmVerify` (`lines 148–164`).
- Remove the `{user.email_verified === false && (...)}` **"Verify Your Email"** block (`lines 206–225`).

### 2.2 Update `frontend/src/api/client.ts`
- Remove `email_verified?: boolean;` from the `User` interface (`line 7`).

### 2.3 Update `frontend/src/pages/AuthPage.test.tsx`
- Remove `email_verified?: boolean` from `mockAuthState` (`line 10`) and `email_verified: true` from the store-onboarding test (`line 92`).
- Add a test verifying that on the authenticated store-onboarding screen, `"Verify Your Email"` and `"6-digit code (or 123456)"` are not rendered and no requests are made to `/auth/resend-verification` or `/auth/verify-email`.

---

## 3. Phase 2 — Backend Changes (`backend/`)

### 3.1 Models (`backend/app/models/user.py`)
- Remove `email_verified` (`line 35`) and `verification_code` (`line 36`) columns from `User`.

### 3.2 Schemas (`backend/app/schemas/auth.py`)
- Remove `email_verified: bool = True` from `UserOut` (`line 56`).
- Remove `EmailVerifyRequest` (`lines 79–80`).

### 3.3 Routes (`backend/app/routes/auth.py`)
- Remove unused `import secrets` (`line 2`) and `EmailVerifyRequest` import (`line 20`).
- Remove `_generate_verification_code()` (`lines 43–44`).
- In `register()` (`lines 179–187`), remove `email_verified=False` and `verification_code=_generate_verification_code()`.
- Remove `POST /resend-verification` (`lines 319–327`) and `POST /verify-email` (`lines 330–346`).
- Keep `POST /pin` and `POST /pin/verify` untouched.

### 3.4 SQLite Dev Column Sync (`backend/app/main.py`)
- Remove `("users", "email_verified", "BOOLEAN NOT NULL DEFAULT 1")` (`line 18`) and `("users", "verification_code", "VARCHAR(16)")` (`line 19`) from `_sync_sqlite_columns()`.

---

## 4. Phase 3 — Database Migration (`backend/migrations/versions/`)

Create a new Alembic migration revising `d4f8b2e6a9c1` (e.g., `<rev_id>_remove_user_email_verification_columns.py`):

- **`upgrade()`**:
  - Use `with op.batch_alter_table("users") as batch_op:` to drop `verification_code` and `email_verified` so the migration works cleanly on both PostgreSQL and SQLite.
- **`downgrade()`**:
  - Use `with op.batch_alter_table("users") as batch_op:` to re-add `email_verified` (`sa.Boolean(), server_default=sa.true(), nullable=False`) and `verification_code` (`sa.String(length=16), nullable=True`).
- **Historical Migrations:** Do **not** edit `f3b9d2c1a4e5_sync_extended_schema_and_supabase_rls.py`.
- **RLS Policies:** No RLS policies on `users` reference `email_verified` or `verification_code`, so no RLS policy changes are needed.

---

## 5. Phase 4 — Backend Tests & Documentation

- **`backend/tests/test_auth.py`**:
  - Remove `test_verification_code_gating_in_debug_and_production` (`lines 147–168`).
  - Add a test asserting `POST /api/v1/auth/register` succeeds without `email_verified` or `verification_code` in `user`, and that `POST /api/v1/auth/resend-verification` and `POST /api/v1/auth/verify-email` return `404`.
  - Keep `test_production_config_rejects_unsafe_defaults` unchanged.
- **`backend/tests/test_extended_features.py`**:
  - Remove the `/auth/resend-verification` and `/auth/verify-email` steps (`lines 15–21`) and update the step 1 comment (`line 6`) to `# 1. Register + PIN Lock + Store Setup`.
  - Keep the PIN lock assertions (`lines 23–27`).
- **`README.md`**:
  - Remove mentions of dev-gated verification codes / email verification on lines 58, 283, 406, and 501 (keeping `DEBUG` documented as enabling debug mode).
- **`database_setup.md`**:
  - Add the new Alembic migration to the migration history list (`lines 136–144`) and update the expected `alembic current` head (`line 159`).

---

## 6. Phase 5 — Verification Checklist

1. **Frontend tests, build, and lint:**
   ```bash
   cd frontend && npm test && npm run build && npm run lint
   ```
2. **Backend test suite:**
   ```bash
   cd backend && /home/dhunjuwork/Projects/Pasaley/.venv/bin/pytest
   ```
   Verify that `backend/tests/test_postgres_rls.py` executes and passes with `0 skipped` (per `AGENTS.md`).
3. **Alembic migration check:**
   - Verify `alembic heads` shows a single head.
   - Test `alembic upgrade head` (and `downgrade -1` → `upgrade head` against a dev/test DB).
4. **Repository grep check:**
   ```bash
   git grep -inE "email_verified|verification_code|verify-email|resend-verification|dev_code|Verify Your Email"
   ```
   Confirm zero code matches remain outside historical Alembic migration `f3b9d2c1a4e5` and this plan `.md` file.

---

## 7. Risks, Pitfalls & Worktree Cleanup

- **Destructive DB Migration:** Dropping `users.email_verified` and `users.verification_code` permanently deletes existing values in those columns. Back up any production or Supabase data before running `alembic upgrade head`.
- **Existing Local SQLite DB (`pasaley_dev.db`):** SQLite dev fallback uses `Base.metadata.create_all` and `_sync_sqlite_columns()` (which only adds columns). Existing local `pasaley_dev.db` files will retain the old columns harmlessly unless recreated or migrated.
- **Unverified Emails Trade-off:** Removing this flow means there is no email ownership check on registration until an SMTP-backed verification flow is intentionally added later.
- **Worktree Cleanup:** After merging `refactor/remove-email-verification`, remove `../Pasaley-remove-email-verification` from the main repository with `git worktree remove ../Pasaley-remove-email-verification`.
