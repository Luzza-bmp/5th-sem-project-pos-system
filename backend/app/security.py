import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import ActionToken, RefreshToken, Store, User
from app.schemas import TokenResponse, UserResponse

bearer_scheme = HTTPBearer()
REFRESH_COOKIE_NAME = "refresh_token"


def unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    password_bytes = plain_password.encode("utf-8")
    return len(password_bytes) <= 72 and bcrypt.checkpw(
        password_bytes, password_hash.encode("utf-8")
    )


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def revoke_all_user_sessions(db: Session, user: User) -> None:
    user.token_version += 1
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False)
    ).update({"revoked": True})


def create_email_otp(db: Session, user_id: uuid.UUID, expire_minutes: int) -> str:
    db.query(ActionToken).filter(
        ActionToken.user_id == user_id,
        ActionToken.purpose == "email_verify",
        ActionToken.used.is_(False),
    ).update({"used": True})

    otp = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        ActionToken(
            user_id=user_id,
            purpose="email_verify",
            token_hash=hash_token(f"{user_id}:{otp}"),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=expire_minutes),
        )
    )
    return otp


def consume_email_otp(db: Session, user_id: uuid.UUID, otp: str) -> ActionToken:
    token_row = (
        db.query(ActionToken)
        .filter(
            ActionToken.user_id == user_id,
            ActionToken.purpose == "email_verify",
            ActionToken.token_hash == hash_token(f"{user_id}:{otp}"),
        )
        .first()
    )
    if token_row is None or token_row.used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used OTP.",
        )
    if as_utc(token_row.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OTP has expired.",
        )
    token_row.used = True
    return token_row


def create_action_token(
    db: Session, user_id: uuid.UUID, purpose: str, expire_minutes: int
) -> str:
    db.query(ActionToken).filter(
        ActionToken.user_id == user_id,
        ActionToken.purpose == purpose,
        ActionToken.used.is_(False),
    ).update({"used": True})

    raw_token = secrets.token_urlsafe(32)
    db.add(
        ActionToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=expire_minutes),
        )
    )
    return raw_token


def consume_action_token(db: Session, raw_token: str, purpose: str) -> ActionToken:
    token_row = (
        db.query(ActionToken)
        .filter(
            ActionToken.token_hash == hash_token(raw_token),
            ActionToken.purpose == purpose,
        )
        .first()
    )
    if token_row is None or token_row.used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used token.",
        )
    if as_utc(token_row.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token has expired.",
        )
    token_row.used = True
    return token_row


def get_user_stores(db: Session, user_id: uuid.UUID) -> list[dict]:
    rows = db.query(Store).filter(Store.owner_id == user_id).order_by(Store.created_at.asc()).all()
    return [
        {
            "store_id": str(s.id),
            "store_name": s.name,
            "theme_color": s.theme_color,
            "currency_code": s.currency_code,
            "role": "owner",
            "business_category": s.business_category,
            "address": s.address,
            "phone": s.phone,
            "setup_completed": s.setup_completed,
        }
        for s in rows
    ]


def issue_tokens(db: Session, user: User, response: Response | None = None) -> TokenResponse:
    now = datetime.now(timezone.utc)
    access_payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "tv": user.token_version,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    access_token = jwt.encode(
        access_payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )

    raw_refresh = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw_refresh),
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    db.commit()

    if response is not None:
        response.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=raw_refresh,
            httponly=True,
            samesite="lax",
            max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            path="/",
        )

    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(user),
        stores=get_user_stores(db, user.id),
    )


def verify_google_id_token(id_token: str) -> dict:
    """Verify a Google ID token via Google's tokeninfo endpoint."""
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured on the server.",
        )

    url = f"https://oauth2.googleapis.com/tokeninfo?{urllib.parse.urlencode({'id_token': id_token})}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError) as exc:
        raise unauthorized("Invalid Google ID token.") from exc

    if info.get("aud") != settings.GOOGLE_CLIENT_ID:
        raise unauthorized("Google token audience mismatch.")
    if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise unauthorized("Invalid Google token issuer.")
    if str(info.get("email_verified")).lower() != "true" or not info.get("email"):
        raise unauthorized("Google account email is not verified.")

    return info


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        if payload.get("type") != "access":
            raise ValueError("Invalid token type")
        user_id = uuid.UUID(payload["sub"])
        token_version = int(payload["tv"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise unauthorized("Invalid or expired access token.") from exc

    user = db.get(User, user_id)
    if user is None or user.token_version != token_version:
        raise unauthorized("Session is no longer valid.")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )
    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email is not verified.",
        )
    return user


def require_roles(*allowed_roles: str):
    """Dependency enforcing role-based access control."""

    def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions.",
            )
        return current_user

    return _role_guard
