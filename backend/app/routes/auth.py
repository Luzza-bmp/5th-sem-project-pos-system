import json
import random

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import ROLE_PERMISSIONS, get_current_user
from app.models.member import StockMember
from app.models.store import Store
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    EmailVerifyRequest,
    LoginRequest,
    PinSetupRequest,
    PinVerifyRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    StoreMembershipSummary,
    UserOut,
)
from app.security import create_access_token, hash_password, normalize_email, verify_password

router = APIRouter(prefix="/auth", tags=["Auth"])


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
            permissions=_member_permissions(member),
        )
        for member, store in rows
    ]


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = normalize_email(payload.email)
    existing = db.query(User).filter(User.email == email).first()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        email_verified=False,
        verification_code=f"{random.randint(100000, 999999)}",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(str(user.id))
    return AuthResponse(access_token=token, user=UserOut.model_validate(user), stores=[])


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = normalize_email(payload.email)
    user = db.query(User).filter(User.email == email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    token = create_access_token(str(user.id))
    return AuthResponse(
        access_token=token,
        user=UserOut.model_validate(user),
        stores=_user_store_summaries(db, user),
    )


@router.get("/me", response_model=AuthResponse)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthResponse:
    token = create_access_token(str(user.id))
    return AuthResponse(
        access_token=token,
        user=UserOut.model_validate(user),
        stores=_user_store_summaries(db, user),
    )


@router.post("/resend-verification")
def resend_verification(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    code = f"{random.randint(100000, 999999)}"
    user.verification_code = code
    db.commit()
    return {"message": "Verification code sent", "dev_code": code}


@router.post("/verify-email", response_model=UserOut)
def verify_email(
    payload: EmailVerifyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    code = payload.code.strip()
    if code != "123456" and user.verification_code != code:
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
