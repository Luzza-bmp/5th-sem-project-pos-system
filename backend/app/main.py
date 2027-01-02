from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.database import Base, engine
import app.models  # noqa: F401
from app.routes import accounting, ai_restock, auth, operations, parties, payments, pos, products, reports, stores

settings = get_settings()


def _sync_sqlite_columns() -> None:
    """Add new nullable/defaulted columns to existing SQLite tables in dev mode."""
    alterations = [
        ("users", "is_verified", "BOOLEAN NOT NULL DEFAULT 1"),
        ("users", "phone", "VARCHAR(30)"),
        ("users", "pin_hash", "VARCHAR(255)"),
        ("users", "app_lock_enabled", "BOOLEAN NOT NULL DEFAULT 0"),
        ("users", "token_version", "INTEGER NOT NULL DEFAULT 0"),
        ("users", "pin_failed_attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("users", "pin_locked_until", "DATETIME"),
        ("users", "last_login_at", "DATETIME"),
        ("stores", "workspace_type", "VARCHAR(30) NOT NULL DEFAULT 'store'"),
        ("stores", "setup_completed", "BOOLEAN NOT NULL DEFAULT 1"),
        ("stores", "store_photo_url", "TEXT"),
        ("stores", "business_category", "VARCHAR(100)"),
        ("stores", "tax_rate", "NUMERIC(5,2) NOT NULL DEFAULT 0.00"),
        ("stores", "is_tax_inclusive", "BOOLEAN NOT NULL DEFAULT 0"),
        ("stores", "timezone", "VARCHAR(64) NOT NULL DEFAULT 'Asia/Kathmandu'"),
        ("items", "cost_price_snapshot", "NUMERIC(12,2)"),
        ("members", "custom_permissions_json", "TEXT"),
        ("members", "salary_amount", "NUMERIC(12,2) NOT NULL DEFAULT 0.00"),
        ("members", "salary_cycle", "VARCHAR(30) NOT NULL DEFAULT 'monthly'"),
        ("products", "mrp", "NUMERIC(12,2)"),
        ("products", "photo_url", "TEXT"),
        ("products", "variants_json", "TEXT"),
        ("products", "metadata_json", "TEXT"),
        ("products", "is_downloadable", "BOOLEAN NOT NULL DEFAULT 0"),
        ("products", "download_url", "TEXT"),
        ("invoices", "order_type", "VARCHAR(20) NOT NULL DEFAULT 'sale'"),
        ("invoices", "payment_method", "VARCHAR(30) NOT NULL DEFAULT 'cash'"),
        ("invoices", "party_id", "CHAR(32)"),
        ("invoices", "notes", "TEXT"),
        ("invoices", "return_reason", "TEXT"),
        ("invoices", "custom_items_json", "TEXT"),
        ("invoices", "tax_rate", "NUMERIC(5,2) NOT NULL DEFAULT 0.00"),
        ("invoices", "tax_amount", "NUMERIC(12,2) NOT NULL DEFAULT 0.00"),
        ("invoices", "is_tax_inclusive", "BOOLEAN NOT NULL DEFAULT 0"),
    ]
    with engine.begin() as conn:
        for table, column, col_def in alterations:
            cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
            if cols and column not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_settings().validate_runtime_security()
    # Create tables automatically when running with SQLite dev fallback
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
        _sync_sqlite_columns()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Multi-tenant cloud POS system with Khalti & Cash payment verification and Groq AI restocking.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "ok",
        "app": settings.app_name,
        "database_backend": "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
    }


app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(stores.router, prefix=settings.api_prefix)
app.include_router(products.router, prefix=settings.api_prefix)
app.include_router(pos.router, prefix=settings.api_prefix)
app.include_router(payments.router, prefix=settings.api_prefix)
app.include_router(ai_restock.router, prefix=settings.api_prefix)
app.include_router(ai_restock.assistant_router, prefix=settings.api_prefix)
app.include_router(reports.router, prefix=settings.api_prefix)
app.include_router(parties.router, prefix=settings.api_prefix)
app.include_router(accounting.router, prefix=settings.api_prefix)
app.include_router(operations.router, prefix=settings.api_prefix)
