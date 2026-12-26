import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.email import send_password_reset_email, send_verification_email
from app.models import RefreshToken, Store, User
from app.schemas import (
    ChangePasswordRequest,
    CreateStoreRequest,
    EmailRequest,
    GoogleLoginRequest,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    ResetPasswordRequest,
    SignupRequest,
    SignupResponse,
    TokenResponse,
    UpdateUserAccessRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.security import (
    REFRESH_COOKIE_NAME,
    as_utc,
    bearer_scheme,
    consume_action_token,
    consume_email_otp,
    create_action_token,
    create_email_otp,
    get_current_user,
    get_user_stores,
    hash_password,
    hash_token,
    issue_tokens,
    require_roles,
    revoke_all_user_sessions,
    unauthorized,
    verify_google_id_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
stores_router = APIRouter(prefix="/stores", tags=["Stores"])


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
@router.post("/register", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> SignupResponse:
    user = User(
        full_name=payload.full_name,
        email=payload.email.strip().lower(),
        password_hash=hash_password(payload.password),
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

    otp = create_email_otp(db, user.id, settings.EMAIL_VERIFY_EXPIRE_MINUTES)
    db.commit()
    db.refresh(user)
    send_verification_email(user.email, otp)
    return SignupResponse(
        message="Account created. Enter the 6-digit OTP sent to your email.",
        user=UserResponse.model_validate(user),
    )


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(
    payload: VerifyEmailRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid email or OTP.",
        )
    consume_email_otp(db, user.id, payload.otp)
    user.is_verified = True
    db.commit()
    return MessageResponse(message="Email verified successfully.")


@router.post("/resend-verification", response_model=MessageResponse)
def resend_verification(
    payload: EmailRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is not None and user.is_active and not user.is_verified:
        otp = create_email_otp(db, user.id, settings.EMAIL_VERIFY_EXPIRE_MINUTES)
        db.commit()
        send_verification_email(user.email, otp)
    return MessageResponse(
        message="If an unverified account exists for that email, a new 6-digit OTP has been sent."
    )


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise unauthorized("Invalid email or password.")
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
    return issue_tokens(db, user, response=response)


@router.post("/google", response_model=TokenResponse)
def google_login(
    payload: GoogleLoginRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    import secrets

    info = verify_google_id_token(payload.credential)
    email = str(info["email"]).strip().lower()
    full_name = str(info.get("name") or email.split("@")[0]).strip()[:120]
    now = datetime.now(timezone.utc)

    user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = User(
            full_name=full_name,
            email=email,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            is_verified=True,
            last_login_at=now,
        )
        db.add(user)
    else:
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is deactivated.",
            )
        user.is_verified = True
        user.last_login_at = now

    db.commit()
    db.refresh(user)
    return issue_tokens(db, user, response=response)


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> TokenResponse:
    raw_refresh = (
        payload.refresh_token if payload and payload.refresh_token else None
    ) or request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_refresh:
        raise unauthorized("Missing refresh token.")

    token_row = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == hash_token(raw_refresh))
        .first()
    )
    if token_row is None or token_row.revoked:
        raise unauthorized("Invalid or revoked refresh token.")
    if as_utc(token_row.expires_at) <= datetime.now(timezone.utc):
        raise unauthorized("Refresh token has expired.")

    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active or not user.is_verified:
        raise unauthorized("User account unavailable.")

    token_row.revoked = True
    return issue_tokens(db, user, response=response)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> None:
    raw_refresh = (
        payload.refresh_token if payload and payload.refresh_token else None
    ) or request.cookies.get(REFRESH_COOKIE_NAME)
    if raw_refresh:
        token_row = (
            db.query(RefreshToken)
            .filter(RefreshToken.token_hash == hash_token(raw_refresh))
            .first()
        )
        if token_row is not None and not token_row.revoked:
            token_row.revoked = True
            db.commit()
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Revoke all refresh tokens and invalidate all active access tokens."""
    revoke_all_user_sessions(db, current_user)
    db.commit()
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(
    payload: EmailRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if user is not None and user.is_active:
        raw_token = create_action_token(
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
    token_row = consume_action_token(db, payload.token, "password_reset")
    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User account unavailable.",
        )

    user.password_hash = hash_password(payload.new_password)
    revoke_all_user_sessions(db, user)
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
    if not verify_password(payload.current_password, current_user.password_hash):
        raise unauthorized("Current password is incorrect.")

    current_user.password_hash = hash_password(payload.new_password)
    revoke_all_user_sessions(db, current_user)
    db.commit()


@router.get("/me", response_model=TokenResponse)
def me(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenResponse:
    return TokenResponse(
        access_token=credentials.credentials,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(current_user),
        stores=get_user_stores(db, current_user.id),
    )


@stores_router.post("", status_code=status.HTTP_201_CREATED)
def create_store(
    payload: CreateStoreRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    store = Store(
        owner_id=current_user.id,
        name=payload.name.strip(),
        business_category=payload.business_category,
        currency_code=payload.currency_code,
        address=payload.address,
        phone=payload.phone,
        theme_color=payload.theme_color,
        setup_completed=payload.setup_completed,
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    return {
        "store_id": str(store.id),
        "store_name": store.name,
        "theme_color": store.theme_color,
        "currency_code": store.currency_code,
        "role": "owner",
        "business_category": store.business_category,
        "address": store.address,
        "phone": store.phone,
        "setup_completed": store.setup_completed,
    }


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
            revoke_all_user_sessions(db, user)
    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)
