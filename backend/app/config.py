from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_JWT_SECRET_KEY = "pasaley-dev-secret-change-in-production-32chars"


class Settings(BaseSettings):
    app_name: str = "Pasaley POS"
    app_env: str = "development"
    debug: bool = True
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = f"sqlite:///{ROOT_DIR / 'pasaley_dev.db'}"
    migration_database_url: str | None = None

    jwt_secret_key: str = DEFAULT_JWT_SECRET_KEY
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    refresh_token_expire_days: int = 7

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    esewa_product_code: str = "EPAYTEST"
    esewa_secret_key: str = "8gBm/:&EnhH.1/q"
    esewa_verify_url: str = "https://rc.esewa.com.np/api/epay/transaction/status/"
    khalti_secret_key: str = ""
    khalti_verify_url: str = "https://a.khalti.com/api/v2/epayment/lookup/"
    payment_allow_sandbox_simulation: bool = True

    email_verify_expire_minutes: int = 60
    password_reset_expire_minutes: int = 30
    app_base_url: str = "http://127.0.0.1:8000"

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str = "no-reply@pasaley.local"
    smtp_use_tls: bool = True

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def validate_runtime_security(self) -> None:
        if self.app_env.strip().lower() != "production":
            return

        errors: list[str] = []
        secret = self.jwt_secret_key.strip()
        if (
            not secret
            or secret == DEFAULT_JWT_SECRET_KEY
            or "CHANGE_ME" in secret.upper()
            or len(secret) < 32
        ):
            errors.append("JWT_SECRET_KEY must be set to a strong random secret (at least 32 characters) in production")
        if self.payment_allow_sandbox_simulation:
            errors.append("PAYMENT_ALLOW_SANDBOX_SIMULATION must be false in production")
        if self.debug:
            errors.append("DEBUG must be false in production")

        if errors:
            raise ValueError("Unsafe production configuration: " + "; ".join(errors))

    @model_validator(mode="after")
    def _check_production_security(self) -> "Settings":
        self.validate_runtime_security()
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
