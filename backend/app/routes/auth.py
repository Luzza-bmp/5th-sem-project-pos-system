import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, set_rls_user_context
from app.dependencies import ROLE_PERMISSIONS, get_current_user
from app.models.member import StockMember
from app.models.refresh_token import RefreshToken
from app.models.store import Store
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    EmailVerifyRequest,
    LoginRequest,
    PinSetupRequest,
    PinVerifyRequest,
    ProfileUpdateRequest,
    RefreshRequest,
    RegisterRequest,
    StoreMembershipSummary,
    UserOut,
)
from app.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    normalize_email,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Auth"])
REFRESH_COOKIE_NAME = "pasaley_refresh_token"


def _generate_verification_code() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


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
    perms = set(ROLE_PERMISSIONS.get(member.role, set()))
    if member.custom_permissions_json:
        try:
            custom = json.loads(member.custom_permissions_json)
            if isinstance(custom, list):
                perms.update(str(p) for p in custom)
        except ValueError:
            pass
    return sorted(perms)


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
            support_email=store.support_email,
            address=store.address,
            phone=store.phone,
            business_category=store.business_category,
            tax_rate=store.tax_rate,
            is_tax_inclusive=store.is_tax_inclusive,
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
) -> AuthResponse:
    settings = get_settings()
    token = create_access_token(str(user.id), extra_claims={"email": user.email})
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


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)) -> AuthResponse:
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
        email_verified=False,
        verification_code=_generate_verification_code(),
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return _issue_auth_response(db, user, response=response, include_stores=False)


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

    user.last_login_at = datetime.now(timezone.utc)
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

    expires_at = (
        token_row.expires_at.replace(tzinfo=timezone.utc)
        if token_row.expires_at.tzinfo is None
        else token_row.expires_at
    )
    if expires_at <= now:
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
    db: Session = Depends(get_db),
) -> None:
    _clear_refresh_cookie(response)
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
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user.id,
        RefreshToken.revoked.is_(False),
    ).update({"revoked": True})
    db.commit()
    _clear_refresh_cookie(response)


@router.get("/me", response_model=AuthResponse)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthResponse:
    return _issue_auth_response(db, user, include_refresh=False)


@router.post("/resend-verification")
def resend_verification(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    code = _generate_verification_code()
    user.verification_code = code
    db.commit()
    body: dict[str, str] = {"message": "Verification code sent"}
    if get_settings().debug:
        body["dev_code"] = code
    return body


@router.post("/verify-email", response_model=UserOut)
def verify_email(
    payload: EmailVerifyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    code = payload.code.strip()
    is_debug_bypass = get_settings().debug and code == "123456"
    if not is_debug_bypass and (
        not user.verification_code or not secrets.compare_digest(user.verification_code, code)
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code")
    user.email_verified = True
    user.verification_code = None
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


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


@router.post("/pin", response_model=UserOut)
def configure_pin(
    payload: PinSetupRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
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
):
    if not user.pin_hash:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PIN is not configured")
    if not verify_password(payload.pin.strip(), user.pin_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect PIN")
    return {"verified": True}
