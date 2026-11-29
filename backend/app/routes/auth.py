from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.member import StockMember
from app.models.store import Store
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    StoreMembershipSummary,
    UserOut,
)
from app.security import create_access_token, hash_password, normalize_email, verify_password

router = APIRouter(prefix="/auth", tags=["Auth"])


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
