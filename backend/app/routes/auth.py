import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, set_rls_user_context
from app.dependencies import bearer_scheme, get_current_user, resolve_member_permissions
from app.email import send_password_reset_email, send_verification_email
from app.models.action_token import ActionToken
from app.models.member import StockMember
from app.models.refresh_token import RefreshToken
from app.models.revoked_token import RevokedToken
from app.models.store import Store
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    EmailRequest,
    GoogleLoginRequest,
    LoginRequest,
    MessageResponse,
    PinSetupRequest,
    PinVerifyRequest,
    ProfileUpdateRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    StoreMembershipSummary,
    UserOut,
    VerifyEmailRequest,
)
from app.security import (
    compute_pin_lockout_seconds,
    create_access_token,
    decode_access_token_unverified_exp,
    generate_refresh_token,
    hash_password,
    hash_token,
    normalize_email,
    verify_google_id_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Auth"])
REFRESH_COOKIE_NAME = "pasaley_refresh_token"


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _refresh_cookie_path() -> str:
    return f"{get_settings().api_prefix}/auth"


def _set_refresh_cookie(response: Response, raw_refresh: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_refresh,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
        path=_refresh_cookie_path(),
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=_refresh_cookie_path(),
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
    )


def _member_permissions(member: StockMember) -> list[str]:
    return sorted(resolve_member_permissions(member.role, member.custom_permissions_json))


def _user_store_summaries(db: Session, user: User) -> list[StoreMembershipSummary]:
    rows = (
        db.query(StockMember, Store)
        .join(Store, Store.id == StockMember.store_id)
        .filter(StockMember.user_id == user.id, StockMember.is_active.is_(True))
        .all()
    )
    return [
        StoreMembershipSummary(
            store_id=store.id,
            store_name=store.name,
            theme_color=store.theme_color,
            currency_code=store.currency_code,
            role=member.role,
            workspace_type=store.workspace_type,
            setup_completed=store.setup_completed,
            store_photo_url=store.store_photo_url,
            address=store.address,
            phone=store.phone,
            business_category=store.business_category,
            tax_rate=store.tax_rate,
            is_tax_inclusive=store.is_tax_inclusive,
            timezone=store.timezone,
            permissions=_member_permissions(member),
        )
        for member, store in rows
    ]


def _issue_auth_response(
    db: Session,
    user: User,
    *,
    response: Response | None = None,
    include_refresh: bool = True,
    include_stores: bool = True,
    message: str | None = None,
) -> AuthResponse:
    settings = get_settings()
    token = create_access_token(
        str(user.id),
        extra_claims={"email": user.email, "tv": user.token_version},
    )
    raw_refresh: str | None = None
    if include_refresh:
        now = datetime.now(timezone.utc)
        raw_refresh = generate_refresh_token()
        db.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_token(raw_refresh),
                expires_at=now + timedelta(days=settings.refresh_token_expire_days),
            )
        )
        db.commit()
        if response is not None:
            _set_refresh_cookie(response, raw_refresh)

    return AuthResponse(
        access_token=token,
        refresh_token=raw_refresh,
        expires_in=settings.access_token_expire_minutes * 60,
        message=message,
        user=UserOut.model_validate(user),
        stores=_user_store_summaries(db, user) if include_stores else [],
    )


def _lookup_user_id_by_email(db: Session, email: str) -> uuid.UUID | None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT public.lookup_user_id_by_email(:email)"),
            {"email": email},
        ).scalar()
        return uuid.UUID(str(result)) if result is not None else None
    return db.query(User.id).filter(User.email == email).scalar()


def _lookup_refresh_token_user_id(db: Session, token_hash: str) -> uuid.UUID | None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT public.lookup_refresh_token_user_id(:token_hash)"),
            {"token_hash": token_hash},
        ).scalar()
        return uuid.UUID(str(result)) if result is not None else None
    return db.query(RefreshToken.user_id).filter(RefreshToken.token_hash == token_hash).scalar()


def _lookup_action_token_user_id(db: Session, token_hash: str, purpose: str) -> uuid.UUID | None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        result = db.execute(
            text("SELECT public.lookup_action_token_user_id(:token_hash, :purpose)"),
            {"token_hash": token_hash, "purpose": purpose},
        ).scalar()
        return uuid.UUID(str(result)) if result is not None else None
    return (
        db.query(ActionToken.user_id)
        .filter(ActionToken.token_hash == token_hash, ActionToken.purpose == purpose)
        .scalar()
    )


def _create_email_otp(db: Session, user_id: uuid.UUID, expire_minutes: int) -> str:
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


def _consume_email_otp(db: Session, user_id: uuid.UUID, otp: str) -> ActionToken:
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
    if _as_utc(token_row.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OTP has expired.",
        )
    token_row.used = True
    return token_row


def _create_action_token(
    db: Session,
    user_id: uuid.UUID,
    purpose: str,
    expire_minutes: int,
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


def _consume_action_token(db: Session, raw_token: str, purpose: str) -> tuple[uuid.UUID, ActionToken]:
    digest = hash_token(raw_token)
    uid = _lookup_action_token_user_id(db, digest, purpose)
    if uid is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used token.",
        )

    set_rls_user_context(db, uid)
    token_row = (
        db.query(ActionToken)
        .filter(ActionToken.token_hash == digest, ActionToken.purpose == purpose)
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
    return uid, token_row


def _revoke_all_refresh_tokens(db: Session, user_id: uuid.UUID) -> None:
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id,
        RefreshToken.revoked.is_(False),
    ).update({"revoked": True})


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)) -> AuthResponse:
    settings = get_settings()
    email = normalize_email(payload.email)
    if _lookup_user_id_by_email(db, email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")

    user_id = uuid.uuid4()
    set_rls_user_context(db, user_id)

    user = User(
        id=user_id,
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        is_verified=False,
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.flush()

    otp = _create_email_otp(db, user.id, settings.email_verify_expire_minutes)
    auth_resp = _issue_auth_response(
        db,
        user,
        response=response,
        include_stores=False,
        message="Account created. Enter the 6-digit OTP sent to your email.",
    )
    send_verification_email(user.email, otp)
    return auth_resp


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)) -> MessageResponse:
    email = normalize_email(payload.email)
    uid = _lookup_user_id_by_email(db, email)
    if uid is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid email or OTP.",
        )

    set_rls_user_context(db, uid)
    user = db.get(User, uid)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid email or OTP.",
        )

    _consume_email_otp(db, user.id, payload.otp)
    user.is_verified = True
    db.commit()
    return MessageResponse(message="Email verified successfully.")


@router.post("/resend-verification", response_model=MessageResponse)
def resend_verification(payload: EmailRequest, db: Session = Depends(get_db)) -> MessageResponse:
    settings = get_settings()
    email = normalize_email(payload.email)
    uid = _lookup_user_id_by_email(db, email)

    if uid is not None:
        set_rls_user_context(db, uid)
        user = db.get(User, uid)
        if user is not None and user.is_active and not user.is_verified:
            otp = _create_email_otp(db, user.id, settings.email_verify_expire_minutes)
            db.commit()
            send_verification_email(user.email, otp)

    return MessageResponse(
        message="If an unverified account exists for that email, a new 6-digit OTP has been sent."
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)) -> AuthResponse:
    email = normalize_email(payload.email)
    uid = _lookup_user_id_by_email(db, email)
    if uid is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    set_rls_user_context(db, uid)
    user = db.get(User, uid)
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified. Please verify your email or request a new OTP.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return _issue_auth_response(db, user, response=response)


@router.post("/google", response_model=AuthResponse)
def google_login(
    payload: GoogleLoginRequest, response: Response, db: Session = Depends(get_db)
) -> AuthResponse:
    info = verify_google_id_token(payload.credential)
    email = normalize_email(str(info["email"]))
    full_name = str(info.get("name") or email.split("@")[0]).strip()[:120]
    now = datetime.now(timezone.utc)

    uid = _lookup_user_id_by_email(db, email)
    if uid is None:
        user_id = uuid.uuid4()
        set_rls_user_context(db, user_id)
        user = User(
            id=user_id,
            full_name=full_name,
            email=email,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            is_verified=True,
            last_login_at=now,
        )
        db.add(user)
    else:
        set_rls_user_context(db, uid)
        user = db.get(User, uid)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is disabled",
            )
        user.is_verified = True
        user.last_login_at = now

    db.commit()
    db.refresh(user)
    return _issue_auth_response(db, user, response=response)


@router.post("/refresh", response_model=AuthResponse)
def refresh_tokens(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> AuthResponse:
    raw_refresh = (payload.refresh_token if payload and payload.refresh_token else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    if not raw_refresh:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    digest = hash_token(raw_refresh)
    uid = _lookup_refresh_token_user_id(db, digest)
    if uid is None:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    set_rls_user_context(db, uid)
    token_row = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == digest)
        .first()
    )
    now = datetime.now(timezone.utc)
    if token_row is None or token_row.revoked:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    if _as_utc(token_row.expires_at) <= now:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has expired")

    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account unavailable")

    token_row.revoked = True
    return _issue_auth_response(db, user, response=response)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = Body(default=None),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> None:
    _clear_refresh_cookie(response)
    if credentials and credentials.credentials:
        try:
            token_payload = decode_access_token_unverified_exp(credentials.credentials)
            jti = token_payload.get("jti")
            sub = token_payload.get("sub")
            exp_ts = token_payload.get("exp")
            if jti and sub:
                token_uid = uuid.UUID(str(sub))
                set_rls_user_context(db, token_uid)
                now = datetime.now(timezone.utc)
                db.query(RevokedToken).filter(
                    RevokedToken.user_id == token_uid,
                    RevokedToken.expires_at <= now,
                ).delete()
                if db.query(RevokedToken.jti).filter(RevokedToken.jti == str(jti)).first() is None:
                    exp_dt = (
                        datetime.fromtimestamp(int(exp_ts), tz=timezone.utc)
                        if exp_ts is not None
                        else now + timedelta(minutes=get_settings().access_token_expire_minutes)
                    )
                    db.add(
                        RevokedToken(
                            jti=str(jti),
                            user_id=token_uid,
                            expires_at=exp_dt,
                        )
                    )
                db.commit()
        except IntegrityError:
            db.rollback()
        except (jwt.PyJWTError, ValueError):
            pass

    raw_refresh = (payload.refresh_token if payload and payload.refresh_token else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    if not raw_refresh:
        return None

    digest = hash_token(raw_refresh)
    uid = _lookup_refresh_token_user_id(db, digest)
    if uid is None:
        return None

    set_rls_user_context(db, uid)
    token_row = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == digest)
        .first()
    )
    if token_row is not None and not token_row.revoked:
        token_row.revoked = True
        db.commit()


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Revoke all active refresh and access tokens for the authenticated user."""
    user.token_version += 1
    _revoke_all_refresh_tokens(db, user.id)
    db.commit()
    _clear_refresh_cookie(response)


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(payload: EmailRequest, db: Session = Depends(get_db)) -> MessageResponse:
    settings = get_settings()
    email = normalize_email(payload.email)
    uid = _lookup_user_id_by_email(db, email)

    if uid is not None:
        set_rls_user_context(db, uid)
        user = db.get(User, uid)
        if user is not None and user.is_active:
            raw_token = _create_action_token(
                db, user.id, "password_reset", settings.password_reset_expire_minutes
            )
            db.commit()
            send_password_reset_email(user.email, raw_token)

    return MessageResponse(
        message="If that email exists, a password reset link has been sent."
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)) -> MessageResponse:
    uid, _ = _consume_action_token(db, payload.token, "password_reset")
    user = db.get(User, uid)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User account unavailable.",
        )

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    _revoke_all_refresh_tokens(db, user.id)
    db.commit()
    return MessageResponse(
        message="Password reset successfully. Please log in with your new password."
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    _revoke_all_refresh_tokens(db, user.id)
    db.commit()
    _clear_refresh_cookie(response)


@router.get("/me", response_model=AuthResponse)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthResponse:
    return _issue_auth_response(db, user, include_refresh=False)


@router.patch("/profile", response_model=UserOut)
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    user.full_name = payload.full_name.strip()
    user.phone = payload.phone.strip() if payload.phone else None
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


def _verify_pin_with_lockout(db: Session, user: User, candidate_pin: str) -> None:
    """Verify a user's PIN with durable exponential-backoff lockout starting at 3 failures."""
    if not user.pin_hash:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PIN is not configured")

    now = datetime.now(timezone.utc)
    if user.pin_locked_until is not None:
        locked_until = _as_utc(user.pin_locked_until)
        if locked_until > now:
            remaining = max(1, math.ceil((locked_until - now).total_seconds()))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many incorrect PIN attempts. Try again in {remaining}s.",
                headers={"Retry-After": str(remaining)},
            )

    if verify_password(candidate_pin, user.pin_hash):
        if user.pin_failed_attempts != 0 or user.pin_locked_until is not None:
            user.pin_failed_attempts = 0
            user.pin_locked_until = None
            db.commit()
        return

    db.execute(
        update(User)
        .where(User.id == user.id)
        .values(pin_failed_attempts=User.pin_failed_attempts + 1)
    )
    db.refresh(user)
    lockout_seconds = compute_pin_lockout_seconds(user.pin_failed_attempts)
    if lockout_seconds is not None:
        user.pin_locked_until = now + timedelta(seconds=lockout_seconds)
    db.commit()
    if lockout_seconds is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many incorrect PIN attempts. Try again in {lockout_seconds}s.",
            headers={"Retry-After": str(lockout_seconds)},
        )
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect PIN")


@router.post("/pin", response_model=UserOut)
def configure_pin(
    payload: PinSetupRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    if payload.current_password:
        if not verify_password(payload.current_password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
        user.pin_failed_attempts = 0
        user.pin_locked_until = None
    elif user.pin_hash and payload.current_pin:
        _verify_pin_with_lockout(db, user, payload.current_pin.strip())
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Current password is required to configure or disable PIN",
        )

    if payload.pin:
        user.pin_hash = hash_password(payload.pin.strip())
    user.app_lock_enabled = payload.app_lock_enabled and bool(user.pin_hash)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.post("/pin/verify")
def verify_pin(
    payload: PinVerifyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _verify_pin_with_lockout(db, user, payload.pin.strip())
    return {"verified": True}
