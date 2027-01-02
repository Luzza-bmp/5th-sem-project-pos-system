import hashlib
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import jwt
from fastapi import HTTPException, status
from pwdlib import PasswordHash

from app.config import get_settings

password_hash = PasswordHash.recommended()

_SAFE_DATA_IMAGE_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_MAX_HTTP_URL_LENGTH = 2048
_MAX_DATA_IMAGE_URL_LENGTH = 2_800_000
_PIN_FIRST_LOCKOUT_FAILURE = 3
_PIN_INITIAL_LOCKOUT_SECONDS = 30
_PIN_MAX_LOCKOUT_EXPONENT = 5
_PIN_MAX_LOCKOUT_SECONDS = 900


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash.verify(plain_password, hashed_password)


def validate_password_strength(password: str) -> str:
    """Enforce password complexity and bcrypt-compatible 72-byte ceiling."""
    if len(password.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes.")
    if not any(c.isupper() for c in password):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not any(c.islower() for c in password):
        raise ValueError("Password must contain at least one lowercase letter.")
    if not any(c.isdigit() for c in password):
        raise ValueError("Password must contain at least one digit.")
    return password


def generate_invite_token() -> str:
    return secrets.token_urlsafe(32)


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    subject: str,
    extra_claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload: dict[str, Any] = {
        "sub": subject,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])

def decode_access_token_unverified_exp(token: str) -> dict[str, Any]:
    """Decode and verify token signature while ignoring expiration (for logout revocation)."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"verify_exp": False},
    )


def validate_http_url(
    value: str | None,
    field_name: str = "url",
    max_length: int = _MAX_HTTP_URL_LENGTH,
) -> str | None:
    """Validate that a URL is blank/None or uses http:// or https:// with a valid host."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} must be at most {max_length} characters")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{field_name} must be a valid http:// or https:// URL")
    return cleaned


def verify_google_id_token(id_token: str) -> dict[str, Any]:
    """Verify a Google ID token via Google's tokeninfo endpoint."""
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured on the server.",
        )

    url = f"https://oauth2.googleapis.com/tokeninfo?{urllib.parse.urlencode({'id_token': id_token})}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google ID token.",
        ) from exc

    if info.get("aud") != settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google token audience mismatch.",
        )
    if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token issuer.",
        )
    if str(info.get("email_verified")).lower() != "true" or not info.get("email"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google account email is not verified.",
        )

    return info


def validate_photo_url(value: str | None, field_name: str = "photo_url") -> str | None:
    """Validate product photo_url allowing http(s):// or safe raster base64 data:image/*."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.lower().startswith("data:"):
        if len(cleaned) > _MAX_DATA_IMAGE_URL_LENGTH:
            raise ValueError(f"{field_name} data URL exceeds maximum allowed size")
        if not _SAFE_DATA_IMAGE_RE.match(cleaned):
            raise ValueError(
                f"{field_name} data URL must be a base64-encoded PNG, JPEG, WEBP, or GIF image"
            )
        return cleaned
    return validate_http_url(cleaned, field_name=field_name)


def compute_pin_lockout_seconds(failed_attempts: int) -> int | None:
    """Exponential backoff starting on the 3rd failure: 30s -> 60s -> 120s -> 240s -> 480s -> 900s."""
    if failed_attempts < _PIN_FIRST_LOCKOUT_FAILURE:
        return None
    exponent = min(max(failed_attempts - _PIN_FIRST_LOCKOUT_FAILURE, 0), _PIN_MAX_LOCKOUT_EXPONENT)
    return min(_PIN_INITIAL_LOCKOUT_SECONDS * (1 << exponent), _PIN_MAX_LOCKOUT_SECONDS)
