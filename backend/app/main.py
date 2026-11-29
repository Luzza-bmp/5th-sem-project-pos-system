from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import Base, engine
import app.models  # noqa: F401
from app.routes import ai_restock, auth, payments, pos, products, reports, stores

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Create tables automatically when running with SQLite dev fallback
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Multi-tenant cloud POS system with eSewa/Khalti payment verification and Groq AI restocking.",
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
app.include_router(reports.router, prefix=settings.api_prefix)
