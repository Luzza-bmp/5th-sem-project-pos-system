# Pasaley — Multi-Tenant Cloud POS System

<img src="https://img.shields.io/badge/FastAPI-0.165-009688?style=flat-square&logo=fastapi" /> <img src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react" /> <img src="https://img.shields.io/badge/TypeScript-5.6-3178C6?style=flat-square&logo=typescript" /> <img src="https://img.shields.io/badge/SQLite%20%2F%20PostgreSQL-ready-blue?style=flat-square" /> <img src="https://img.shields.io/badge/tests-6%20passing-brightgreen?style=flat-square" />

> **5th Semester Project** — Point-of-Sale system with multi-tenant store isolation, eSewa/Khalti QR payment verification, and Groq AI–powered inventory restocking.  
> **Branch:** `Dhunju` · **Proposal:** `pujan5thsemedit.pdf` · **Inspiration:** Business Pal (StorePal, Kotlin Multiplatform)

---

## Table of Contents

- [What's Built](#whats-built)
- [Architecture](#architecture)
- [Quick Start (No Database Required)](#quick-start-no-database-required)
- [Project Structure](#project-structure)
- [Backend API](#backend-api)
- [Frontend Pages](#frontend-pages)
- [Payment Flow](#payment-flow)
- [AI Restocking Flow](#ai-restocking-flow)
- [Running Tests](#running-tests)
- [Database](#database)
- [Environment Variables](#environment-variables)
- [Contributors](#contributors)

---

## What's Built

| Feature | Status |
|---|---|
| Multi-tenant store registration & isolation | ✅ |
| JWT auth (register / login / /me refresh) | ✅ |
| Role-based access control (owner / manager / cashier) | ✅ |
| Staff invite token system | ✅ |
| Product & inventory management | ✅ |
| Stock movement audit ledger | ✅ |
| POS checkout with server-side totals | ✅ |
| eSewa test-mode QR payment | ✅ |
| Khalti test-mode QR payment | ✅ |
| Cash payment | ✅ |
| Server-side payment verification (amount check, expiry, duplicate-callback guard) | ✅ |
| Atomic stock deduction on checkout | ✅ |
| Idempotent invoice finalization | ✅ |
| Groq AI + RapidFuzz restock parser | ✅ |
| Human-in-the-loop restock approval | ✅ |
| Store summary / sales reports | ✅ |
| Alembic migrations (PostgreSQL primary) | ✅ |
| SQLite dev fallback (zero-setup local run) | ✅ |
| React + TypeScript + Vite UI | ✅ |
| 6 backend integration tests (100% pass) | ✅ |

---

## Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│                        React / Vite SPA                            │
│  Auth · POS Checkout · Inventory · AI Restock · Reports · Staff    │
│  Vite dev-proxy  →  http://localhost:5173/api → http://localhost:8000
└──────────────────────────────┬─────────────────────────────────────┘
                               │ HTTP / JSON
┌──────────────────────────────▼─────────────────────────────────────┐
│                   FastAPI Backend (Python 3.15)                     │
│  /api/v1/auth    /stores   /products   /invoices                    │
│  /payments       /restock  /reports                                 │
│                                                                     │
│  ┌─────────────┐  ┌──────────────────┐  ┌──────────────────────┐  │
│  │  JWT Auth   │  │  RBAC Middleware  │  │  Pydantic Schemas    │  │
│  └─────────────┘  └──────────────────┘  └──────────────────────┘  │
│  ┌─────────────┐  ┌──────────────────┐  ┌──────────────────────┐  │
│  │  SQLAlchemy │  │  Payment Service │  │  Groq + RapidFuzz    │  │
│  │  ORM        │  │  (eSewa/Khalti)  │  │  AI Restock          │  │
│  └──────┬──────┘  └──────────────────┘  └──────────────────────┘  │
└─────────┼──────────────────────────────────────────────────────────┘
          │
  ┌───────▼───────┐          ┌──────────────────────┐
  │  SQLite (dev) │   OR     │  PostgreSQL/Supabase  │
  │  Auto-created │          │  (production / cloud) │
  └───────────────┘          └──────────────────────┘
```

**Multi-tenancy is enforced at the query layer** — every product, invoice, payment, and restock batch is scoped to `store_id`. Cross-store access is blocked by RBAC middleware before any query runs.

---

## Quick Start (No Database Required)

> SQLite is used automatically when no PostgreSQL URL is configured. The database file `pasaley_dev.db` is created on first run.

### 1 · Backend

```bash
# From the project root
cp .env.example .env          # Uses SQLite by default
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd backend && ../.venv/bin/alembic upgrade head && cd ..
.venv/bin/uvicorn app.main:app --app-dir backend --reload
# → API: http://localhost:8000
# → Swagger docs: http://localhost:8000/docs
```

Or just run the helper script:

```bash
bash start_backend.sh
```

### 2 · Frontend (new terminal)

```bash
cd frontend
npm install
npm run dev
# → http://localhost:5173
```

Or:

```bash
bash start_frontend.sh
```

### 3 · Open the app

Navigate to **http://localhost:5173** in your browser.  
Register an account → create a store → start selling.

---

## Project Structure

```
5th-sem-project-pos-system/
├── .env.example               # All environment variable documentation
├── .gitignore
├── start_backend.sh           # One-command backend startup
├── start_frontend.sh          # One-command frontend startup
│
├── backend/
│   ├── alembic.ini
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py            # FastAPI app + CORS + lifespan
│   │   ├── config.py          # Pydantic settings (12-factor env)
│   │   ├── database.py        # SQLAlchemy engine + session
│   │   ├── security.py        # JWT, Argon2 hashing, invite tokens
│   │   ├── dependencies.py    # get_current_user, require_permission, RBAC
│   │   ├── models/            # SQLAlchemy ORM models
│   │   │   ├── user.py
│   │   │   ├── store.py
│   │   │   ├── member.py
│   │   │   ├── invite.py
│   │   │   ├── product.py
│   │   │   ├── invoice.py
│   │   │   ├── item.py        # InvoiceItem
│   │   │   ├── payment.py
│   │   │   ├── stock_movement.py
│   │   │   └── restock.py     # RestockBatch, RestockLine
│   │   ├── schemas/           # Pydantic v2 request/response schemas
│   │   │   ├── auth.py
│   │   │   ├── store.py
│   │   │   ├── pos.py
│   │   │   └── ai.py
│   │   ├── routes/            # FastAPI routers
│   │   │   ├── auth.py        # /auth/register, /auth/login, /auth/me
│   │   │   ├── stores.py      # /stores CRUD + invites + members
│   │   │   ├── products.py    # /stores/{id}/products + stock adjust
│   │   │   ├── pos.py         # /stores/{id}/invoices
│   │   │   ├── payments.py    # /stores/{id}/payments/initiate,verify
│   │   │   ├── ai_restock.py  # /stores/{id}/restock/propose,review
│   │   │   └── reports.py     # /stores/{id}/reports/summary
│   │   └── services/
│   │       ├── pos_service.py         # Invoice creation + atomic finalization
│   │       ├── payment_service.py     # eSewa/Khalti verify + sandbox mode
│   │       └── ai_restock_service.py  # Groq extraction + fuzzy match + approval
│   ├── migrations/            # Alembic migration scripts
│   └── tests/
│       ├── conftest.py        # In-memory SQLite test fixtures
│       ├── test_auth.py
│       ├── test_authorization_tenancy.py
│       ├── test_pos_concurrency.py
│       ├── test_payments.py
│       └── test_ai_restock.py
│
└── frontend/
    ├── index.html
    ├── vite.config.ts
    ├── tsconfig.json
    ├── package.json
    └── src/
        ├── main.tsx           # React entry + TanStack Query provider
        ├── App.tsx            # App shell, sidebar, routing
        ├── index.css          # Design system (CSS variables + components)
        ├── api/
        │   └── client.ts      # apiFetch, TypeScript interfaces, auth helpers
        ├── context/
        │   └── AuthContext.tsx # JWT session, active store, multi-store switcher
        └── pages/
            ├── AuthPage.tsx           # Login + register + store onboarding
            ├── PosCheckoutPage.tsx    # Cart builder + QR payment modal
            ├── InventoryPage.tsx      # Product catalog + stock ledger
            ├── AiRestockPage.tsx      # Groq AI restock proposal + review UI
            ├── InvoicesReportsPage.tsx # Sales reports + invoice history
            └── StaffSettingsPage.tsx  # Staff invites + multi-store management
```

---

## Backend API

The full interactive API docs are at **http://localhost:8000/docs** (Swagger UI).

| Method | Endpoint | Description | Min Role |
|--------|----------|-------------|----------|
| POST | `/api/v1/auth/register` | Register new user | Public |
| POST | `/api/v1/auth/login` | Log in | Public |
| GET | `/api/v1/auth/me` | Refresh session + store list | Auth |
| GET | `/api/v1/stores` | List my stores | Auth |
| POST | `/api/v1/stores` | Create store | Auth |
| GET | `/api/v1/stores/{id}/members` | List store members | Cashier+ |
| POST | `/api/v1/stores/{id}/invites` | Generate invite token | Owner |
| POST | `/api/v1/stores/invites/accept` | Accept invite | Auth |
| GET | `/api/v1/stores/{id}/products` | List/search products | Cashier+ |
| POST | `/api/v1/stores/{id}/products` | Add product | Manager+ |
| PATCH | `/api/v1/stores/{id}/products/{pid}` | Update product | Manager+ |
| POST | `/api/v1/stores/{id}/products/{pid}/adjust-stock` | Manual stock adjustment | Manager+ |
| GET | `/api/v1/stores/{id}/products/movements` | Stock movement ledger | Cashier+ |
| POST | `/api/v1/stores/{id}/invoices` | Create POS invoice | Cashier+ |
| GET | `/api/v1/stores/{id}/invoices` | Invoice history | Cashier+ |
| POST | `/api/v1/stores/{id}/payments/initiate` | Initiate eSewa/Khalti/Cash payment | Cashier+ |
| POST | `/api/v1/stores/{id}/payments/verify` | Server-verify payment + finalize stock | Cashier+ |
| POST | `/api/v1/stores/{id}/restock/propose` | AI-generate restock proposal | Manager+ |
| POST | `/api/v1/stores/{id}/restock/batches/{bid}/review` | Approve / reject restock lines | Manager+ |
| GET | `/api/v1/stores/{id}/reports/summary` | Store KPI summary | Cashier+ |

---

## Frontend Pages

| Page | Route | Description |
|------|-------|-------------|
| Auth | `/` (unauthenticated) | Login, register, store create, invite accept |
| POS Checkout | `/` | Searchable product grid, cart, QR payment modal |
| Inventory | `/inventory` | Add products, stock adjustment, movement ledger tab |
| AI Restock | `/ai-restock` | Natural language restock input, Groq parser, approve/reject UI |
| Invoices & Reports | `/reports` | KPI dashboard cards, paginated invoice history |
| Stores & Staff | `/staff` | Invite staff, multi-store switcher, member management |

---

## Payment Flow

```
Cashier selects items in cart
         │
         ▼
POST /invoices   ← Server validates stock availability, computes totals
         │
         ▼
POST /payments/initiate  ← Generates provider_ref + QR JSON payload
         │
         ▼
 QR code shown in-browser  ← Customer scans with eSewa / Khalti app
         │
         ▼
POST /payments/verify    ← Server checks:
   ├── Amount matches invoice total (no tampering)
   ├── Payment session not expired (15-min window)
   ├── Not already verified (duplicate-callback guard)
   ├── Provider API call (or sandbox simulation for academic demo)
   └── PASS → atomically deducts stock → marks invoice "paid"
```

**Test/sandbox mode** (`PAYMENT_ALLOW_SANDBOX_SIMULATION=true` in `.env`):  
The UI exposes **Confirm**, **Simulate Failed**, and **Simulate Timeout** buttons so the full flow can be demonstrated without real eSewa/Khalti credentials.

---

## AI Restocking Flow

```
Manager types in natural language:
  "Add 20 Wai Wai Noodles, 15 Dairy Milk and 10 Coke 500ml"
         │
         ▼
 Groq Llama-3.3-70b extracts structured JSON:
   [{item_name, quantity, unit_note}, ...]
   (falls back to regex parser if GROQ_API_KEY not set)
         │
         ▼
 RapidFuzz WRatio matches each item to store's own product catalog
  (match confidence ≥ 65% → auto-linked, else → "unmatched")
         │
         ▼
 Human-in-the-loop review:
  ├── Approve matched lines   → stock updated atomically
  ├── Reject lines           → no stock change
  └── Unmatched lines        → manager manually links to a product
         │
         ▼
 Stock movements recorded in audit ledger
```

---

## Running Tests

```bash
# Backend (6 tests, in-memory SQLite, no DB server needed)
.venv/bin/pytest backend/tests -v

# Frontend TypeScript type check
cd frontend && npm run build
```

Expected output:
```
backend/tests/test_ai_restock.py                          PASSED
backend/tests/test_auth.py::test_register...              PASSED
backend/tests/test_auth.py::test_login...                 PASSED
backend/tests/test_authorization_tenancy.py               PASSED
backend/tests/test_payments.py                            PASSED
backend/tests/test_pos_concurrency.py                     PASSED
======================== 6 passed in ~1s ========================
```

---

## Database

### Local development (SQLite — zero setup)

The default `.env` uses `sqlite:///./pasaley_dev.db`. Alembic migrations apply automatically on startup.

### Production (PostgreSQL / Supabase)

```env
DATABASE_URL=postgresql+psycopg://postgres:password@localhost:5432/pasaley
```

Then run migrations:
```bash
cd backend && ../.venv/bin/alembic upgrade head
```

---

## Environment Variables

Copy `.env.example` to `.env` and edit as needed:

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `sqlite:///./pasaley_dev.db` | SQLAlchemy connection string |
| `JWT_SECRET_KEY` | (dev default) | Change this in production! |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `120` | JWT token lifetime |
| `GROQ_API_KEY` | *(empty)* | Groq API key for AI restock parser; falls back to regex if unset |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq model name |
| `ESEWA_PRODUCT_CODE` | `EPAYTEST` | eSewa test merchant code |
| `ESEWA_SECRET_KEY` | (eSewa test key) | eSewa sandbox secret |
| `KHALTI_SECRET_KEY` | *(empty)* | Khalti test secret key |
| `PAYMENT_ALLOW_SANDBOX_SIMULATION` | `true` | Enables demo payment verification without real provider calls |

---

## Contributors

| Name | Role | Branch |
|------|------|--------|
| Pujan Shrestha | Backend · AI Restock · Tests | `Dhunju` |
| *(Team members)* | *(to be added)* | |

---

> **Inspired by** [Business Pal (StorePal)](https://github.com/maxeq/storepal) — a production Kotlin Multiplatform POS system. Architecture patterns (multi-tenancy, human-in-the-loop AI, audit ledger, payment sandbox) are adapted for a web-first Python + React stack.
