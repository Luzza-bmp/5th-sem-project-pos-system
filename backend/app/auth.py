import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.email import send_password_reset_email, send_verification_email
from app.models import ActionToken, RefreshToken, User

router = APIRouter(prefix="/auth", tags=["Authentication"])
bearer_scheme = HTTPBearer()
ALLOWED_ROLES = ("user", "cashier", "manager", "admin", "owner")


def _validate_password_strength(password: str) -> str:
    if len(password.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes.")
    if not any(c.isupper() for c in password):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not any(c.islower() for c in password):
        raise ValueError("Password must contain at least one lowercase letter.")
    if not any(c.isdigit() for c in password):
        raise ValueError("Password must contain at least one digit.")
    return password


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class SignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class EmailRequest(BaseModel):
    email: EmailStr


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=16)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class UpdateUserAccessRequest(BaseModel):
    role: Literal["user", "cashier", "manager", "admin", "owner"] | None = None
    is_active: bool | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: EmailStr
    role: str
    is_active: bool
    is_verified: bool
    last_login_at: datetime | None
    created_at: datetime


class SignupResponse(BaseModel):
    message: str
    user: UserResponse


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(plain_password: str, password_hash: str) -> bool:
    password_bytes = plain_password.encode("utf-8")
    return len(password_bytes) <= 72 and bcrypt.checkpw(
        password_bytes, password_hash.encode("utf-8")
    )


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _revoke_all_user_sessions(db: Session, user: User) -> None:
    user.token_version += 1
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False)
    ).update({"revoked": True})


def _create_action_token(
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
            token_hash=_hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=expire_minutes),
        )
    )
    return raw_token


def _consume_action_token(db: Session, raw_token: str, purpose: str) -> ActionToken:
    token_row = (
        db.query(ActionToken)
        .filter(
            ActionToken.token_hash == _hash_token(raw_token),
            ActionToken.purpose == purpose,
        )
        .first()
    )
    if token_row is None or token_row.used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used token.",
        )
    if _as_utc(token_row.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token has expired.",
        )
    token_row.used = True
    return token_row


def _issue_tokens(db: Session, user: User) -> TokenResponse:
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
            token_hash=_hash_token(raw_refresh),
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(user),
    )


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
        raise _unauthorized("Invalid or expired access token.") from exc

    user = db.get(User, user_id)
    if user is None or user.token_version != token_version:
        raise _unauthorized("Session is no longer valid.")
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


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> SignupResponse:
    user = User(
        full_name=payload.full_name,
        email=payload.email.strip().lower(),
        password_hash=_hash_password(payload.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    raw_token = _create_action_token(
        db, user.id, "email_verify", settings.EMAIL_VERIFY_EXPIRE_MINUTES
    )
    db.commit()
    db.refresh(user)
    send_verification_email(user.email, raw_token)
    return SignupResponse(
        message="Account created. Please verify your email before logging in.",
        user=UserResponse.model_validate(user),
    )


@router.post("/verify-email", response_model=MessageResponse)
def verify_email_post(
    payload: VerifyEmailRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    return _verify_email_token(payload.token, db)


@router.get("/verify-email", response_model=MessageResponse)
def verify_email_get(
    token: str = Query(..., min_length=16), db: Session = Depends(get_db)
) -> MessageResponse:
    return _verify_email_token(token, db)


def _verify_email_token(raw_token: str, db: Session) -> MessageResponse:
    token_row = _consume_action_token(db, raw_token, "email_verify")
    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User account unavailable.",
        )
    user.is_verified = True
    db.commit()
    return MessageResponse(message="Email verified successfully.")


@router.post("/resend-verification", response_model=MessageResponse)
def resend_verification(
    payload: EmailRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is not None and user.is_active and not user.is_verified:
        raw_token = _create_action_token(
            db, user.id, "email_verify", settings.EMAIL_VERIFY_EXPIRE_MINUTES
        )
        db.commit()
        send_verification_email(user.email, raw_token)
    return MessageResponse(
        message="If an unverified account exists for that email, a verification email has been sent."
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is None or not _verify_password(payload.password, user.password_hash):
        raise _unauthorized("Invalid email or password.")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )
    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified. Please verify your email or request a new link.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return _issue_tokens(db, user)


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    token_row = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == _hash_token(payload.refresh_token))
        .first()
    )
    if token_row is None or token_row.revoked:
        raise _unauthorized("Invalid or revoked refresh token.")
    if _as_utc(token_row.expires_at) <= datetime.now(timezone.utc):
        raise _unauthorized("Refresh token has expired.")

    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active or not user.is_verified:
        raise _unauthorized("User account unavailable.")

    token_row.revoked = True
    return _issue_tokens(db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: RefreshRequest, db: Session = Depends(get_db)) -> None:
    token_row = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == _hash_token(payload.refresh_token))
        .first()
    )
    if token_row is not None and not token_row.revoked:
        token_row.revoked = True
        db.commit()


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Revoke all refresh tokens and invalidate all active access tokens."""
    _revoke_all_user_sessions(db, current_user)
    db.commit()


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(
    payload: EmailRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is not None and user.is_active:
        raw_token = _create_action_token(
            db, user.id, "password_reset", settings.PASSWORD_RESET_EXPIRE_MINUTES
        )
        db.commit()
        send_password_reset_email(user.email, raw_token)
    return MessageResponse(
        message="If that email exists, a password reset link has been sent."
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    token_row = _consume_action_token(db, payload.token, "password_reset")
    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User account unavailable.",
        )

    user.password_hash = _hash_password(payload.new_password)
    _revoke_all_user_sessions(db, user)
    db.commit()
    return MessageResponse(
        message="Password reset successfully. Please log in with your new password."
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    if not _verify_password(payload.current_password, current_user.password_hash):
        raise _unauthorized("Current password is incorrect.")

    current_user.password_hash = _hash_password(payload.new_password)
    _revoke_all_user_sessions(db, current_user)
    db.commit()


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.get("/admin/users", response_model=list[UserResponse])
def list_users(
    _: User = Depends(require_roles("admin", "owner")),
    db: Session = Depends(get_db),
) -> list[UserResponse]:
    users = db.query(User).order_by(User.created_at.desc()).all()
    return [UserResponse.model_validate(u) for u in users]


@router.patch("/admin/users/{user_id}", response_model=UserResponse)
def update_user_access(
    user_id: uuid.UUID,
    payload: UpdateUserAccessRequest,
    _: User = Depends(require_roles("admin", "owner")),
    db: Session = Depends(get_db),
) -> UserResponse:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
        if not payload.is_active:
            _revoke_all_user_sessions(db, user)
    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)
