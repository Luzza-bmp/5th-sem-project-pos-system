from functools import lru_cache
from pathlib import Path
from typing import List, Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_JWT_SECRET_KEY = "pasaley-dev-secret-change-in-production-32chars"

KHALTI_SANDBOX_INITIATE_URL = "https://dev.khalti.com/api/v2/epayment/initiate/"
KHALTI_SANDBOX_LOOKUP_URL = "https://dev.khalti.com/api/v2/epayment/lookup/"
KHALTI_PRODUCTION_INITIATE_URL = "https://khalti.com/api/v2/epayment/initiate/"
KHALTI_PRODUCTION_LOOKUP_URL = "https://khalti.com/api/v2/epayment/lookup/"
_KHALTI_SANDBOX_HOSTS = frozenset({"dev.khalti.com", "a.khalti.com"})
_KHALTI_PRODUCTION_HOSTS = frozenset({"khalti.com", "www.khalti.com"})


def _is_valid_url(url: str, *, require_https: bool = False) -> bool:
    parsed = urlparse(url)
    allowed_schemes = ("https",) if require_https else ("http", "https")
    return parsed.scheme.lower() in allowed_schemes and bool(parsed.netloc)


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
    khalti_env: Literal["sandbox", "production"] = "sandbox"
    khalti_secret_key: str = ""
    khalti_initiate_url: str = ""
    khalti_verify_url: str = Field(
        default="",
        validation_alias=AliasChoices("khalti_verify_url", "khalti_lookup_url"),
    )
    khalti_return_url: str = "http://localhost:5173/pos"
    khalti_website_url: str = "http://localhost:5173"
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

    google_client_id: str | None = None

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @field_validator("khalti_env", mode="before")
    @classmethod
    def _normalize_khalti_env(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @property
    def khalti_lookup_url(self) -> str:
        return self.khalti_verify_url

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def _resolve_and_validate_khalti_env(self) -> None:
        self.khalti_secret_key = self.khalti_secret_key.strip()
        self.khalti_initiate_url = self.khalti_initiate_url.strip()
        self.khalti_verify_url = self.khalti_verify_url.strip()
        self.khalti_return_url = self.khalti_return_url.strip()
        self.khalti_website_url = self.khalti_website_url.strip()

        if not self.khalti_initiate_url:
            self.khalti_initiate_url = (
                KHALTI_PRODUCTION_INITIATE_URL
                if self.khalti_env == "production"
                else KHALTI_SANDBOX_INITIATE_URL
            )
        if not self.khalti_verify_url:
            self.khalti_verify_url = (
                KHALTI_PRODUCTION_LOOKUP_URL
                if self.khalti_env == "production"
                else KHALTI_SANDBOX_LOOKUP_URL
            )

        errors: list[str] = []
        for field_name, url in (
            ("KHALTI_INITIATE_URL", self.khalti_initiate_url),
            ("KHALTI_LOOKUP_URL", self.khalti_verify_url),
        ):
            if not _is_valid_url(url, require_https=True):
                errors.append(f"{field_name} must be a valid https:// URL")
                continue
            hostname = (urlparse(url).hostname or "").lower()
            if self.khalti_env == "sandbox" and hostname in _KHALTI_PRODUCTION_HOSTS:
                errors.append(f"{field_name} cannot use a production Khalti host when KHALTI_ENV=sandbox")
            if self.khalti_env == "production" and hostname in _KHALTI_SANDBOX_HOSTS:
                errors.append(f"{field_name} cannot use a sandbox Khalti host when KHALTI_ENV=production")

        if self.khalti_secret_key:
            key_lower = self.khalti_secret_key.lower()
            if self.khalti_env == "sandbox" and key_lower.startswith(("live_secret_key_", "live_")):
                errors.append("Live Khalti secret key cannot be used when KHALTI_ENV=sandbox")
            if self.khalti_env == "production" and key_lower.startswith(("test_secret_key_", "test_")):
                errors.append("Sandbox/test Khalti secret key cannot be used when KHALTI_ENV=production")

        if errors:
            raise ValueError("Invalid Khalti configuration: " + "; ".join(errors))

    def validate_khalti_config(self) -> None:
        self._resolve_and_validate_khalti_env()

        errors: list[str] = []
        if not self.khalti_secret_key:
            errors.append("KHALTI_SECRET_KEY must be configured when real Khalti payments are enabled")

        require_https_callbacks = self.khalti_env == "production"
        for field_name, url in (
            ("KHALTI_RETURN_URL", self.khalti_return_url),
            ("KHALTI_WEBSITE_URL", self.khalti_website_url),
        ):
            if not url or not _is_valid_url(url, require_https=require_https_callbacks):
                scheme_hint = "https://" if require_https_callbacks else "http:// or https://"
                errors.append(f"{field_name} must be a valid {scheme_hint} URL")

        if errors:
            raise ValueError("Invalid Khalti configuration: " + "; ".join(errors))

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
        self._resolve_and_validate_khalti_env()
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
