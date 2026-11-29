from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Pasaley POS"
    app_env: str = "development"
    debug: bool = True
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # PostgreSQL (Supabase/local) primary; SQLite fallback for local dev without a DB server
    database_url: str = f"sqlite:///{ROOT_DIR / 'pasaley_dev.db'}"

    # Auth / JWT
    jwt_secret_key: str = "pasaley-dev-secret-change-in-production-32chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120

    # Groq AI
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Payment Providers (Test / Sandbox)
    esewa_product_code: str = "EPAYTEST"
    esewa_secret_key: str = "8gBm/:&EnhH.1/q"
    esewa_verify_url: str = "https://rc.esewa.com.np/api/epay/transaction/status/"
    khalti_secret_key: str = ""
    khalti_verify_url: str = "https://a.khalti.com/api/v2/epayment/lookup/"
    payment_allow_sandbox_simulation: bool = True

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
