# Pasaley — Multi-Tenant Cloud POS System

<img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" /> <img src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black" /> <img src="https://img.shields.io/badge/TypeScript-5.6-3178C6?style=flat-square&logo=typescript&logoColor=white" /> <img src="https://img.shields.io/badge/PostgreSQL%20%2F%20SQLite-ready-blue?style=flat-square" /> <img src="https://img.shields.io/badge/tests-79%20passing-brightgreen?style=flat-square" />

> **5th Semester Project** — Multi-tenant Point-of-Sale (POS) system with store isolation, PostgreSQL Row-Level Security (RLS), eSewa/Khalti QR payment verification, Groq AI–assisted inventory restocking, and full cross-platform local setup for **Windows, macOS, and Linux**.  
> **Branch:** `Dhunju` · **Database Guide:** [database_setup.md](database_setup.md)

---

## Table of Contents

- [Project Overview](#project-overview)
- [Objectives](#objectives)
- [What's Built](#whats-built)
- [Technology Stack & Architecture](#technology-stack--architecture)
- [Getting Started (Windows, macOS & Linux)](#getting-started-windows-macos--linux)
- [Database Design & Security](#database-design--security)
- [Project Structure](#project-structure)
- [Backend API](#backend-api)
- [Frontend Pages](#frontend-pages)
- [Payment Flow](#payment-flow)
- [AI Restocking Flow](#ai-restocking-flow)
- [Environment Variables](#environment-variables)
- [Running Tests & Builds](#running-tests--builds)
- [Recent Updates](#recent-updates)
- [Contributors & License](#contributors--license)

---

## Project Overview

Traditional small businesses often manage their sales and inventory manually or use disconnected tools, leading to inaccurate stock records, slow billing, and poor restocking decisions.

Pasaley provides a centralized cloud POS platform built around three core principles:

1. **Multi-tenancy:** Multiple independent stores operate on the same platform with strict data isolation.
2. **Security:** Access is controlled by JWT authentication, role-based permissions (`owner`, `manager`, `cashier`), and PostgreSQL Row-Level Security (RLS).
3. **Intelligence:** Natural-language AI restocking (Groq + RapidFuzz) and an AI store assistant help owners manage inventory faster.

## Objectives

- Develop a cloud-based multi-tenant POS system for multiple stores.
- Provide secure user authentication, refresh token rotation, and role-based access control.
- Simplify product, inventory, stock count, sales/purchase, and payment management.
- Maintain accurate stock movement and audit logs.
- Generate invoices, financial statements, and sales reports.
- Implement AI-assisted inventory restocking recommendations with human-in-the-loop approval.
- Enforce secure data isolation between stores at both the API and database layers.

---

## What's Built

| Feature | Status |
|---|---|
| Multi-tenant store registration & full store profile settings (phone, address, tax rate, tax-inclusive mode, theme defaulting to pink, currency, photo URL) | ✅ |
| Operational Dashboard (`/dashboard` KPIs, daily analytics, low-stock alerts, payment breakdown & quick actions) | ✅ |
| JWT auth (register, login, `HttpOnly` refresh cookie rotation, logout, change password, PIN lock & production config guard) | ✅ |
| Role-based access control (`owner` / `manager` / `cashier`) + custom permissions | ✅ |
| Staff invite token system, member management & role assignment edit modal (grouped granular permissions, disable/re-enable, owner guard & permanent member removal) | ✅ |
| Product & inventory management (edit modal gated by `product:write`, archive/restore lifecycle, conditional permanent delete with `409 Conflict` guard, variants, CSV import) + physical stock counts | ✅ |
| Enriched stock movement history API & Stock Operations UI tab + activity audit ledgers | ✅ |
| POS checkout with server-side totals, store/per-cart tax calculation (exclusive & inclusive modes), tax-aware receipts & reports, analytics cache invalidation, manager/owner-only price overrides & custom items, order history, voids & returns | ✅ |
| eSewa & Khalti test-mode QR payments + Cash payments | ✅ |
| Server-side payment verification (amount check, expiry, duplicate-callback guard) | ✅ |
| Atomic stock deduction & idempotent invoice finalization | ✅ |
| Groq AI + RapidFuzz restock parser & human-in-the-loop approval | ✅ |
| AI store assistant & transaction extractor | ✅ |
| Customers & suppliers (`parties`) ledger | ✅ |
| Accounting (categories, cash/bank accounts, entries, P&L / balance sheet) | ✅ |
| Device sync, notifications & global search | ✅ |
| PostgreSQL / Supabase primary database with Alembic + RLS policies (all 21 tables) | ✅ |
| SQLite dev fallback (zero-setup local run) | ✅ |
| React + TypeScript + Vite SPA (14 pages) | ✅ |
| Backend integration & PostgreSQL RLS test suite (`38 passed`) | ✅ |
| Frontend Vitest & ESLint suite (`41 passed`, `0` lint errors) | ✅ |

---

## Technology Stack & Architecture

| Component | Technology |
|---|---|
| Backend | Python (3.11+, 3.12 recommended), FastAPI |
| Frontend | React 18, TypeScript, Vite, TanStack Query |
| Primary Database | PostgreSQL (Supabase) with Row-Level Security (RLS) |
| Local Dev Fallback | SQLite (`pasaley_dev.db`) |
| ORM & Migrations | SQLAlchemy, Alembic |
| Data Validation | Pydantic v2 |
| Authentication | JWT (Access + Refresh tokens), Argon2 password hashing |
| AI & Matching | Groq (`llama-3.3-70b-versatile`), RapidFuzz |

```text
┌────────────────────────────────────────────────────────────────────┐
│                        React / Vite SPA                            │
│  Dashboard · POS · Orders · Inventory · Stock · Parties · Staff    │
│  Accounting · Reports · AI Restock · Activity · Sync · Settings    │
│  Vite dev-proxy  →  http://localhost:5173/api → http://localhost:8000
└──────────────────────────────┬─────────────────────────────────────┘
                               │ HTTP / JSON
┌──────────────────────────────▼─────────────────────────────────────┐
│                    FastAPI Backend (/api/v1)                       │
│  /auth · /stores · /products · /invoices · /payments               │
│  /restock · /ai · /reports · /parties · /accounting · operations   │
│                                                                    │
│  ┌─────────────┐  ┌──────────────────┐  ┌──────────────────────┐  │
│  │  JWT Auth   │  │  RBAC + RLS Ctx  │  │  Pydantic v2 Schemas │  │
│  └─────────────┘  └──────────────────┘  └──────────────────────┘  │
│  ┌─────────────┐  ┌──────────────────┐  ┌──────────────────────┐  │
│  │  SQLAlchemy │  │  Payment Service │  │  Groq + RapidFuzz    │  │
│  │  ORM        │  │  (eSewa/Khalti)  │  │  AI Restock          │  │
│  └──────┬──────┘  └──────────────────┘  └──────────────────────┘  │
└─────────┼──────────────────────────────────────────────────────────┘
          │
  ┌───────▼───────────────┐          ┌──────────────────────┐
  │ PostgreSQL / Supabase │   OR     │  SQLite (local dev)  │
  │ (Primary + RLS)       │          │  pasaley_dev.db      │
  └───────────────────────┘          └──────────────────────┘
```

---

## Getting Started (Windows, macOS & Linux)

### Prerequisites

Make sure you have installed:

- **Python 3.11 or newer** (Python 3.12 recommended):
  - **Windows:** Check **"Add python.exe to PATH"** during installation (or install via `winget install Python.Python.3.12`).
  - **macOS:** Install via Homebrew (`brew install python@3.12`) so `python3` resolves to 3.11+ instead of the older system Python.
- **Node.js 18 or newer** (includes `npm`; macOS: `brew install node`, Windows: `winget install OpenJS.NodeJS.LTS`).
- **Git** (macOS: `xcode-select --install` or `brew install git`, Windows: `winget install Git.Git`).
- **A Supabase account** (for the primary PostgreSQL + RLS database; optional if you only want the SQLite local fallback)

### 1 · Clone the Repository

Run in **PowerShell** (Windows) or **Terminal** (macOS / Linux):

```bash
git clone https://github.com/Luzza-bmp/5th-sem-project-pos-system.git
cd 5th-sem-project-pos-system
git checkout Dhunju
```

### 2 · Configure the Database (Supabase / PostgreSQL — Primary)

Each developer should use their own independent Supabase project. Follow [database_setup.md](database_setup.md) to:

1. Create a Supabase project.
2. Run [`backend/database/bootstrap_roles.sql`](backend/database/bootstrap_roles.sql) in the Supabase SQL Editor to create `pasaley_app` and `pasaley_provisioner`, and set a password for `pasaley_app`.
3. Copy `.env.example` to **`backend/.env`** (note: the backend reads `backend/.env`, not the repo root):

**Windows (PowerShell):**
```powershell
Copy-Item .env.example backend\.env
```

**macOS / Linux:**
```bash
cp .env.example backend/.env
```

4. Edit `backend/.env` and fill in your Supabase `DATABASE_URL` (`pasaley_app`) and `MIGRATION_DATABASE_URL` (owner/postgres role), plus a strong `JWT_SECRET_KEY`.

> **Local Dev Fallback (SQLite — No Database Required):**  
> If `backend/.env` is omitted or does not configure PostgreSQL URLs, the backend automatically uses SQLite (`pasaley_dev.db` at the repo root) and creates tables on startup.

### 3 · Run the Backend & Frontend

#### Option A: One-Command Startup Scripts (Recommended)

Open **two terminals** at the repository root:

**Windows (PowerShell):**
```powershell
# Terminal 1 (Backend)
.\start_backend.ps1

# Terminal 2 (Frontend)
.\start_frontend.ps1
```
> *If Windows PowerShell blocks local scripts, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.*

**macOS / Linux:**
```bash
# If needed once: chmod +x start_backend.sh start_frontend.sh

# Terminal 1 (Backend)
./start_backend.sh

# Terminal 2 (Frontend)
./start_frontend.sh
```

Both sets of scripts automatically create `.venv` (if missing), install Python/npm dependencies, run `alembic upgrade head` when `MIGRATION_DATABASE_URL` is configured (or fall back to SQLite), and start the dev servers.

#### Option B: Manual Step-by-Step Setup

**Windows (PowerShell):**
```powershell
# Terminal 1 — Backend
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# Run migrations (only if MIGRATION_DATABASE_URL is set in backend\.env)
Set-Location backend
..\.venv\Scripts\alembic.exe upgrade head
Set-Location ..

.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```

```powershell
# Terminal 2 — Frontend
Set-Location frontend
npm install
npm run dev
```

**macOS & Linux:**
```bash
# Terminal 1 — Backend
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r backend/requirements.txt

# Run migrations (only if MIGRATION_DATABASE_URL is set in backend/.env)
cd backend && ../.venv/bin/alembic upgrade head && cd ..

.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```

```bash
# Terminal 2 — Frontend
cd frontend
npm install
npm run dev
```

### 4 · Open & Stop the App

- **Frontend App:** http://localhost:5173
- **Swagger API Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health

#### Stopping the Servers

Press **`Ctrl + C`** in each terminal window. If a server is still running in the background or a port is stuck:

**Windows (PowerShell):**
```powershell
Get-NetTCPConnection -LocalPort 8000,5173 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force }
```

**macOS:**
```bash
lsof -ti :8000,:5173 | xargs kill
```

**Linux:**
```bash
fuser -k 8000/tcp 5173/tcp
```

#### Windows & macOS Notes

- **Windows PowerShell script policy:** If `.\start_backend.ps1` is blocked by execution policy, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. `start_backend.ps1` automatically tries `py -3` and falls back to `python`.
- **macOS script permissions:** If `./start_backend.sh` or `./start_frontend.sh` says `Permission denied`, run `chmod +x start_backend.sh start_frontend.sh` once.
- **Custom backend port:** Use `.\start_backend.ps1 -Port 8001` on Windows or `./start_backend.sh --port 8001` on macOS/Linux.

---

## Database Design & Security

### Schema Tables

The core schema contains **11 foundational tables** plus extended operational tables added in later migrations:

| Core Table | Purpose |
|---|---|
| `users` | User accounts, password hashes & PIN lock fields |
| `stores` | Registered stores, theme, currency, tax rate, `is_tax_inclusive` & workspace settings |
| `members` | Connects users to stores with roles & custom permissions |
| `invites` | Store staff invitation tokens |
| `products` | Store-scoped product catalog, pricing, variants & stock quantities |
| `invoices` | POS sales & purchase orders, totals, discounts, `tax_rate`, `tax_amount`, `is_tax_inclusive` & status |
| `items` | Individual invoice line items |
| `payments` | eSewa, Khalti & cash payment records |
| `stock_movements` | Inventory audit ledger |
| `restock_batches` | AI restocking batch headers |
| `restock_lines` | Individual items in restocking batches |

Extended tables: `refresh_tokens`, `parties`, `ledger_categories`, `cash_accounts`, `financial_entries`, `stock_counts`, `audit_events`, `registered_devices`, `notification_items`, and `notification_preferences`.

### PostgreSQL Roles & Row-Level Security (RLS)

Database security is enforced in PostgreSQL/Supabase using least-privilege roles and RLS:

- **`pasaley_app`:** Application runtime role (`DATABASE_URL`).
- **`pasaley_provisioner`:** Restricted role for initial store provisioning.
- **Security Functions:** `current_app_user_id()`, `has_store_role()`, `is_active_store_member()`, `provision_initial_store()`, and `rls_auto_enable()`.
- **JWT-Verified Transaction Context:** FastAPI verifies the caller's JWT first, then sets the authenticated user ID in the database transaction via `set_rls_user_context()` in [`backend/app/dependencies.py`](backend/app/dependencies.py).
- **RLS Coverage:** PostgreSQL Row-Level Security is enabled across all **21** application tables (11 core tables, `refresh_tokens`, and 9 extended store-scoped tables).
- **Migrations:** Security and RLS policies are defined in [`6917bb725011_add_database_security_and_rls_policies.py`](backend/migrations/versions/6917bb725011_add_database_security_and_rls_policies.py) and extended through [`f3b9d2c1a4e5_sync_extended_schema_and_supabase_rls.py`](backend/migrations/versions/f3b9d2c1a4e5_sync_extended_schema_and_supabase_rls.py), with the current Alembic head at [`b7e3c1a8d5f2_remove_user_email_verification_columns.py`](backend/migrations/versions/b7e3c1a8d5f2_remove_user_email_verification_columns.py).

---

## Project Structure

```text
5th-sem-project-pos-system/
├── .env.example                 # Environment variable template (copy to backend/.env)
├── .gitignore
├── AGENTS.md                    # Project & worktree test rules
├── database_setup.md            # Step-by-step Supabase & PostgreSQL setup guide
├── start_backend.ps1            # Windows PowerShell backend startup script
├── start_frontend.ps1           # Windows PowerShell frontend startup script
├── start_backend.sh             # macOS / Linux backend startup script
├── start_frontend.sh            # macOS / Linux frontend startup script
│
├── backend/
│   ├── alembic.ini
│   ├── requirements.txt
│   ├── database/
│   │   └── bootstrap_roles.sql  # PostgreSQL roles bootstrap for Supabase
│   ├── migrations/
│   │   ├── env.py
│   │   └── versions/            # Alembic schema & RLS migrations
│   ├── app/
│   │   ├── main.py              # FastAPI app, CORS & lifespan
│   │   ├── config.py            # Pydantic settings (reads backend/.env)
│   │   ├── database.py          # SQLAlchemy engine, session & RLS context helper
│   │   ├── security.py          # JWT, Argon2 hashing, invite tokens
│   │   ├── dependencies.py      # get_current_user, require_permission, RBAC
│   │   ├── models/              # SQLAlchemy ORM models
│   │   ├── schemas/             # Pydantic v2 request/response schemas
│   │   ├── routes/              # auth, stores, products, pos, payments, ai_restock,
│   │   │                        # reports, parties, accounting, operations
│   │   └── services/            # pos_service, payment_service, ai_restock_service, audit_service
│   └── tests/                   # Pytest integration tests
│       ├── conftest.py
│       ├── test_ai_restock.py
│       ├── test_auth.py
│       ├── test_authorization_tenancy.py
│       ├── test_extended_features.py
│       ├── test_payments.py
│       ├── test_pos_concurrency.py
│       ├── test_pos_tax.py
│       ├── test_postgres_rls.py
│       ├── test_product_lifecycle.py
│       ├── test_reports_summary.py
│       ├── test_stock_movements.py
│       └── test_store_settings.py
│
└── frontend/
    ├── index.html
    ├── eslint.config.js         # ESLint flat config (React Hooks + TypeScript)
    ├── vite.config.ts           # Proxies /api and /health to http://127.0.0.1:8000
    ├── vitest.config.ts         # Vitest + jsdom test configuration
    ├── tsconfig.json
    ├── package.json
    └── src/
        ├── main.tsx             # React entry + TanStack Query provider
        ├── App.tsx              # App shell, navigation & routing
        ├── index.css
        ├── test/
        │   └── setup.ts         # Testing Library DOM matchers
        ├── api/
        │   ├── client.ts        # apiFetch (with cookie refresh) & TypeScript types
        │   └── client.test.ts   # API client unit tests
        ├── context/
        │   └── AuthContext.tsx  # JWT session, active store & store switcher
        ├── utils/
        │   ├── theme.ts         # Theme presets, CSS variables & guest theme storage
        │   └── theme.test.ts    # Theme helper unit tests
        └── pages/
            ├── AuthPage.tsx
            ├── AuthPage.test.tsx
            ├── DashboardPage.tsx
            ├── DashboardPage.test.tsx
            ├── PosCheckoutPage.tsx
            ├── PosCheckoutPage.test.tsx
            ├── OrdersHistoryPage.tsx
            ├── InventoryPage.tsx
            ├── InventoryPage.test.tsx
            ├── StockOperationsPage.tsx
            ├── StockOperationsPage.test.tsx
            ├── PartiesPage.tsx
            ├── StaffSettingsPage.tsx
            ├── StaffSettingsPage.test.tsx
            ├── AccountingPage.tsx
            ├── InvoicesReportsPage.tsx
            ├── AiRestockPage.tsx
            ├── ActivitySearchPage.tsx
            ├── SyncDevicesPage.tsx
            ├── SettingsSecurityPage.tsx
            └── SettingsSecurityPage.test.tsx
```

---

## Backend API

Full interactive Swagger UI docs are available at **http://localhost:8000/docs**.

| Route Group | Base Prefix | Capabilities |
|---|---|---|
| Auth | `/api/v1/auth` | Register, login, refresh, logout, `/me`, password change, profile, PIN lock |
| Stores & Staff | `/api/v1/stores` | Create/list/update stores, list/update/remove members, create & accept invites |
| Products & Stock | `/api/v1/stores/{id}/products` | List/create/update/archive/restore/delete products, manual stock adjustments, enriched stock movement history |
| POS Invoices | `/api/v1/stores/{id}/invoices` | Create/list/get/update/finalize/void/return invoices with store/per-cart tax & inclusive mode |
| Payments | `/api/v1/stores/{id}/payments` | Initiate & server-verify eSewa, Khalti, and cash payments |
| AI Restock & Assistant | `/api/v1/stores/{id}/restock`, `/ai` | Propose restock batches, resolve unmatched lines, approve/reject, AI Q&A & extraction |
| Reports | `/api/v1/stores/{id}/reports` | Tax-aware store KPI summary & daily analytics |
| Parties | `/api/v1/stores/{id}/parties` | Manage customers, suppliers & balances |
| Accounting | `/api/v1/stores/{id}/accounting` | Ledger categories, cash/bank accounts, entries, financial statements |
| Operations | `/api/v1/stores/{id}` | Global `/search`, `/audit`, `/devices`, `/notifications` |

---

## Frontend Pages

| Page | Route | Description |
|---|---|---|
| Auth | `/` (signed out) | Login, register, store onboarding & invite acceptance |
| Dashboard | `/dashboard` | Operational KPIs, daily analytics, low-stock alerts, payment breakdown & quick actions |
| POS Checkout | `/` | Product grid, cart builder, store/per-cart tax & inclusive mode, receipts & QR payment modal |
| Orders History | `/orders` | Sales & purchase order history, voids & returns |
| Inventory | `/inventory` | Product catalog, edit modal, archive/restore & conditional permanent delete, variants, downloadable items & CSV import |
| Stock Operations | `/stock` | Stock adjustments, enriched stock movement history tab & physical stock counts |
| Parties | `/parties` | Customers & suppliers management |
| Staff & Stores | `/staff` | Staff invites, role assignment modal (grouped granular permissions, disable/re-enable, owner guard & permanent removal) & multi-store switcher |
| Accounting | `/accounting` | Categories, cash/bank accounts, entries & statements |
| Reports | `/reports` | Tax-aware KPI dashboard & sales reports |
| AI Restock | `/ai-restock` | Natural-language restock parser, approval UI & AI assistant |
| Activity & Search | `/activity` | Audit trail & store search |
| Sync & Devices | `/sync` | Registered POS devices & sync status |
| Settings & Security | `/settings` | Full store profile, tax rate/inclusive mode, theme, PIN application lock & password management |

---

## Payment Flow

```text
Cashier selects items in cart
         │
         ▼
POST /api/v1/stores/{id}/invoices   ← Server validates stock & computes totals
         │
         ▼
POST /api/v1/stores/{id}/payments/initiate  ← Generates provider_ref + QR payload
         │
         ▼
QR code shown in-browser  ← Customer scans with eSewa / Khalti app
         │
         ▼
POST /api/v1/stores/{id}/payments/verify    ← Server checks:
  ├── Amount matches invoice total (no tampering)
  ├── Payment session not expired (15-min window)
  ├── Not already verified (duplicate-callback guard)
  ├── Provider API call (or sandbox simulation when enabled)
  └── PASS → atomically deducts stock → marks invoice "paid"
```

When `PAYMENT_ALLOW_SANDBOX_SIMULATION=true` in `backend/.env`, the UI provides **Confirm**, **Simulate Failed**, and **Simulate Timeout** actions for end-to-end academic demos without live merchant credentials.

---

## AI Restocking Flow

```text
Manager enters natural language:
  "Add 20 Wai Wai Noodles, 15 Dairy Milk and 10 Coke 500ml"
         │
         ▼
Groq Llama-3.3-70b extracts structured JSON:
  [{item_name, quantity, unit_note}, ...]
  (falls back to regex parser if GROQ_API_KEY is not set)
         │
         ▼
RapidFuzz WRatio matches each item to the store's catalog
  (confidence >= 65% → auto-linked, else → "unmatched")
         │
         ▼
Human-in-the-loop review:
  ├── Approve matched lines   → stock updated atomically
  ├── Reject lines            → no stock change
  └── Unmatched lines         → manager manually links to a product
         │
         ▼
Stock movements recorded in audit ledger
```

---

## Environment Variables

Configure these in `backend/.env` (see `.env.example` for the starter template):

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | `development` | Runtime environment (`production` enforces 32+ char `JWT_SECRET_KEY`, `DEBUG=false`, and `PAYMENT_ALLOW_SANDBOX_SIMULATION=false`) |
| `DEBUG` | `true` | Enables debug mode when `true` (must be `false` in production) |
| `DATABASE_URL` | `sqlite:///.../pasaley_dev.db` | Runtime DB URL (`pasaley_app` for PostgreSQL/Supabase) |
| `MIGRATION_DATABASE_URL` | *(none)* | Privileged PostgreSQL URL used by Alembic migrations |
| `JWT_SECRET_KEY` | *(dev default)* | Secret key for signing JWT tokens (change in production) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `120` | Access token lifetime (minutes) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token lifetime (days) |
| `GROQ_API_KEY` | *(empty)* | Groq API key for AI restock & assistant (falls back to regex if unset) |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq model name |
| `ESEWA_PRODUCT_CODE` | `EPAYTEST` | eSewa test merchant code |
| `ESEWA_SECRET_KEY` | *(eSewa test key)* | eSewa sandbox secret |
| `KHALTI_SECRET_KEY` | *(empty)* | Khalti test secret key |
| `PAYMENT_ALLOW_SANDBOX_SIMULATION` | `true` | Enables demo payment verification without live provider calls |

---

## Running Tests & Builds

### Backend Tests (Pytest — `38 passed`)

Includes integration tests and PostgreSQL Row-Level Security (RLS) policy tests (`test_postgres_rls.py`).

**Windows (PowerShell):**
```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest backend\tests -v
```

**macOS / Linux:**
```bash
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -v
```

### Frontend Unit Tests, Lint & Production Build

Run from `frontend/` (same on Windows PowerShell, macOS, and Linux):

```bash
cd frontend
npm test        # Vitest unit & component tests (41 passed, 9 test files)
npm run lint    # ESLint check (0 errors)
npm run build   # TypeScript check & Vite production build
```

---

## Recent Updates

Changes on the `Dhunju` branch:

- **Remove Email Verification Security Code Flow (`650ae02`):** Removed the 6-digit email verification code flow from registration and onboarding (`AuthPage.tsx`, `client.ts`, `User` model, `auth.py`, `b7e3c1a8d5f2_remove_user_email_verification_columns.py`, and auth tests) while keeping the optional post-login PIN App Lock.
- **Worktree RLS Test Fallback (`7c77016`):** Added main-worktree `backend/.env` fallback in `test_postgres_rls.py` and documented the rule in `AGENTS.md`.
- **Staff Disable RLS Visibility, Owner Guard & Permanent Removal (`2f422ce`):** Fixed `shares_store_with_user` and `members_select_active_members` so owners/managers see disabled staff, added `DELETE` grant + `members_delete_owners` RLS policy (`d4f8b2e6a9c1`), and added permanent member removal with owner protection.
- **Grouped Granular Permissions UI (`850403f`):** Grouped and simplified granular staff permissions in `StaffSettingsPage.tsx`.
- **Remove Support & Issue Reporting (`f270c01`):** Removed `support_tickets` and `stores.support_email` (`c2e7a9d4b1f8`) and renamed `SettingsSupportPage` to `SettingsSecurityPage`.
- **Login Theme Picker & Live Preview (`20ceeb0`):** Added login theme picker, live preview, and dynamic CSS accents (`utils/theme.ts`, `theme.test.ts`).
- **Operational Dashboard & Summary Revenue Fix (`421c177`):** Added `/dashboard` (`DashboardPage.tsx`, `DashboardPage.test.tsx`) with operational KPIs, daily analytics, low-stock alerts, payment breakdown, and quick actions; fixed summary revenue filtering (`test_reports_summary.py`); and invalidated analytics cache after POS checkout.
- **POS Tax Calculation, Inclusive Mode & Tax-Aware Reports (`11f8789`):** Added store/per-cart tax rate, tax-inclusive pricing mode, tax-aware receipts, and tax-aware reporting (`a1c4e9b2d7f0_add_tax_fields_to_stores_and_invoices.py`, `test_pos_tax.py`, `PosCheckoutPage.test.tsx`).
- **Enriched Stock Movement History (`7227484`):** Added enriched stock movement history API and Stock Operations UI tab (`test_stock_movements.py`, `StockOperationsPage.test.tsx`).
- **Product Lifecycle Management (`94d319f`):** Added product archive, restore, and conditional permanent delete with `409 Conflict` guard for referenced items (`test_product_lifecycle.py`, `InventoryPage.test.tsx`).
- **Full Store Profile Settings (`7968105`):** Exposed full store profile fields (phone, address, tax rate, currency, theme, photo URL) in settings UI and session summaries (`test_store_settings.py`, `SettingsSupportPage.test.tsx`).
- **Staff Role Assignment & Last-Owner Guard (`b7528ee`):** Added role assignment in the staff edit modal with automatic permission sync and last-owner protection (`test_authorization_tenancy.py`, `StaffSettingsPage.test.tsx`).
- **Default Theme & Auth Polish (`7675024`, `d6ba5fa`, `bd886ea`):** Switched default store theme from orange to pink, polished auth form placeholders, and untracked `tsconfig.tsbuildinfo`.
- **Earlier `Dhunju` Highlights (`44b008c`, `cf4d64a`, `c1e2d08`, `849505f`, `892d650`):** Added `/inventory` edit modal, `HttpOnly` refresh cookie rotation, `Settings.validate_runtime_security()` production guard, manager/owner-only POS price overrides, PostgreSQL RLS tests (`test_postgres_rls.py`), and Vitest/ESLint setup.

---

## Contributors & License

Developed collaboratively as a 5th-semester academic project at **Kathmandu University**.

- **Pujan Shrestha** — Backend · AI Restock · Tests (`Dhunju` branch)
- **Team Members** — Database & RLS Security, Auth, Frontend & Operations

> Developed for academic purposes as part of a Kathmandu University semester project.
