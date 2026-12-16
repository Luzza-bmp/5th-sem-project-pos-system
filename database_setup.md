# Pasaley — Database Setup Guide

This guide explains how each team member can configure their own Supabase development database.

## 1. Prerequisites

Install the following:

- Git
- Python 3.11+ (Python 3.12 recommended)
- PostgreSQL client (optional)
- A Supabase account
- VS Code or another code editor

## 2. Clone the Repository

Clone the Pasaley repository and switch to the development branch containing the database migrations.

```bash
git clone https://github.com/Luzza-bmp/5th-sem-project-pos-system.git
cd 5th-sem-project-pos-system
git checkout Dhunju
```

## 3. Create Your Own Supabase Project

1. Visit https://supabase.com.
2. Create a new Supabase project.
3. Give your project a name, such as `pasaley-dev-yourname`.
4. Create and securely save your database password.
5. Choose a region.
6. Wait until the database is ready.

**Important:** Every developer must use their own Supabase project. Do not connect to another developer's development database unless explicitly agreed.

## 4. Bootstrap PostgreSQL Roles

Open your Supabase project:

1. Navigate to SQL Editor.
2. Create a new query.
3. Open this file from the repository:

   `backend/database/bootstrap_roles.sql`

4. Copy its contents into the Supabase SQL Editor.
5. Execute the SQL.

This creates the required PostgreSQL roles:

- `pasaley_app` — application runtime role.
- `pasaley_provisioner` — restricted store-provisioning role.

## 5. Set the Application Role Password

The bootstrap script does not create a password for `pasaley_app`.

In Supabase SQL Editor, execute the following after replacing the placeholder with your own strong password:

```sql
ALTER ROLE pasaley_app
WITH PASSWORD 'YOUR_OWN_STRONG_PASSWORD';
```

Never commit this password to GitHub or share it in the team repository.

## 6. Configure the Python Environment

Create the repository virtual environment at the repository root (if it does not yet exist), activate it, and install dependencies:

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

**Windows (PowerShell):**
```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

## 7. Configure Environment Variables

Create a `.env` file inside `backend` by copying `.env.example` from the repository root:

**macOS / Linux:**
```bash
cp .env.example backend/.env
```

**Windows (PowerShell):**
```powershell
Copy-Item .env.example backend\.env
```

Replace the placeholders in `backend/.env` using the database connection details in your own Supabase project's **Connect** panel:

```env
DATABASE_URL=postgresql+psycopg://pasaley_app.YOUR_PROJECT_REF:APP_PASSWORD@YOUR_POOLER_HOST:5432/postgres

MIGRATION_DATABASE_URL=postgresql+psycopg://postgres.YOUR_PROJECT_REF:DB_PASSWORD@YOUR_POOLER_HOST:5432/postgres
```

Replace the placeholders with your own Supabase connection information.

- `DATABASE_URL`: Uses the `pasaley_app` role for normal application database operations.
- `MIGRATION_DATABASE_URL`: Uses your project's database owner connection for Alembic migrations.

Use the connection details provided by your own Supabase project's Connect page. The connection URL format may differ depending on whether you use the direct connection or a pooler.

For a Supabase pooler, use the exact host, port, and username shown by Supabase; pooler usernames commonly include the project reference. Use the `postgresql+psycopg://` scheme so SQLAlchemy selects the installed Psycopg 3 driver. If a password contains special characters, URL-encode it before placing it in a connection URL.

**Security rules:**

- Never commit `.env`.
- Never share your database owner password.
- Never put database credentials in frontend code.
- Keep `MIGRATION_DATABASE_URL` private.

> **Local Dev Fallback (SQLite):** If `DATABASE_URL` and `MIGRATION_DATABASE_URL` are omitted from `backend/.env` (or `backend/.env` is not created), the backend automatically falls back to a local SQLite database (`pasaley_dev.db` at the repository root) and creates tables on startup.

## 8. Run Database Migrations

Make sure your virtual environment is activated and your terminal is inside `backend`:

```bash
cd backend
alembic upgrade head
```

This applies the 9 version-controlled migrations in order:

- `8a594b869d5b` — Initial 11-table POS schema (`stores`, `users`, `members`, `invites`, `products`, `invoices`, `items`, `payments`, `stock_movements`, `restock_batches`, `restock_lines`).
- `6917bb725011` — Security helper functions (`current_app_user_id()`, `has_store_role()`, `is_active_store_member()`, `provision_initial_store()`), PostgreSQL grants, Row Level Security (RLS) policies, and the `rls_auto_enable` event trigger.
- `d7c3f91a2e64` — Extended POS API columns and constraints.
- `e8a1c4b9f210` — `refresh_tokens` table (with RLS) and `users.last_login_at`.
- `f3b9d2c1a4e5` — 10 extended store-scoped operational tables (`parties`, `ledger_categories`, `cash_accounts`, `financial_entries`, `stock_counts`, `audit_events`, `registered_devices`, `notification_items`, `notification_preferences`, `support_tickets`) and Supabase RLS policy sync.
- `a1c4e9b2d7f0` — Tax fields on `stores` (`is_tax_inclusive`) and `invoices` (`tax_rate`, `tax_amount`, `is_tax_inclusive`).
- `c2e7a9d4b1f8` — Remove `support_tickets` table (and its RLS policies) and drop `stores.support_email`.
- `d4f8b2e6a9c1` — Fix `public.shares_store_with_user` and `members_select_active_members` so `owner`/`manager` can view inactive staff, and add `DELETE` grant + `members_delete_owners` RLS policy on `public.members`.
- `b7e3c1a8d5f2` — Remove `email_verified` and `verification_code` columns from `users`.

Do not manually create the application tables. Alembic manages the database schema.

## 9. Verify the Database

Open Supabase SQL Editor and run:

```sql
SELECT version_num
FROM alembic_version;
```

The expected current migration revision is:

```text
b7e3c1a8d5f2
```

Verify Row Level Security across all 21 application tables:

```sql
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
      'stores', 'users', 'members', 'invites',
      'invoices', 'products', 'restock_batches',
      'restock_lines', 'items', 'payments',
      'stock_movements', 'refresh_tokens',
      'parties', 'ledger_categories', 'cash_accounts',
      'financial_entries', 'stock_counts', 'audit_events',
      'registered_devices', 'notification_items',
      'notification_preferences'
  )
ORDER BY tablename;
```

All 21 application tables should show `rowsecurity = true`.

### Optional: Run the PostgreSQL RLS Test Suite

Once `DATABASE_URL` and `MIGRATION_DATABASE_URL` are configured in `backend/.env`, you can verify tenant isolation and RLS enforcement directly from the repository root:

**macOS / Linux:**
```bash
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests/test_postgres_rls.py -v
```

**Windows (PowerShell):**
```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest backend\tests\test_postgres_rls.py -v
```

## 10. Important Team Rules

1. Each developer uses their own Supabase development project.
2. Each developer manages their own `.env` file.
3. Never commit passwords, API keys, or database connection strings.
4. Use Alembic migrations for schema changes.
5. Commit new migration files to Git so the entire team can access them.
6. Do not run experimental migrations against another developer's database.
7. Coordinate before merging database changes into the shared `main` branch.

---

**Setup complete!**

You now have an independent Pasaley development database configured using the team's version-controlled migrations.