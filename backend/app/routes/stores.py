import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, get_current_user, require_permission
from app.models.invite import Invite
from app.models.member import StockMember
from app.models.store import Store
from app.models.user import User
from app.schemas.auth import StoreMembershipSummary
from app.schemas.store import (
    InviteAcceptRequest,
    InviteCreateRequest,
    InviteCreateResponse,
    MemberOut,
    MemberRoleUpdateRequest,
    StoreCreateRequest,
    StoreOut,
)
from app.security import generate_invite_token, hash_token, normalize_email

router = APIRouter(prefix="/stores", tags=["Stores & Staff"])


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@router.get("", response_model=list[StoreMembershipSummary])
def list_my_stores(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(StockMember, Store)
        .join(Store, Store.id == StockMember.store_id)
        .filter(StockMember.user_id == user.id, StockMember.is_active.is_(True))
        .order_by(Store.created_at.asc())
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


@router.post("", response_model=StoreOut, status_code=status.HTTP_201_CREATED)
def create_store(
    payload: StoreCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Store:
    store = Store(
        name=payload.name.strip(),
        theme_color=payload.theme_color.upper(),
        currency_code=payload.currency_code.upper(),
        address=payload.address,
        phone=payload.phone,
    )
    db.add(store)
    db.flush()

    db.add(StockMember(user_id=user.id, store_id=store.id, role="owner", is_active=True))
    db.commit()
    db.refresh(store)
    return store


@router.get("/{store_id}/members", response_model=list[MemberOut])
def list_store_members(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(StockMember, User)
        .join(User, User.id == StockMember.user_id)
        .filter(StockMember.store_id == ctx.store.id)
        .order_by(StockMember.created_at.asc())
        .all()
    )
    return [
        MemberOut(
            id=member.id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=member.role,
            is_active=member.is_active,
            created_at=member.created_at,
        )
        for member, user in rows
    ]


@router.patch("/{store_id}/members/{member_id}", response_model=MemberOut)
def update_member_role(
    member_id: uuid.UUID,
    payload: MemberRoleUpdateRequest,
    ctx: StoreContext = Depends(require_permission("staff:manage")),
    db: Session = Depends(get_db),
):
    member = (
        db.query(StockMember)
        .filter(StockMember.id == member_id, StockMember.store_id == ctx.store.id)
        .first()
    )
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")

    if member.user_id == ctx.user.id and not payload.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Owner cannot deactivate self")

    member.role = payload.role
    member.is_active = payload.is_active
    db.commit()
    db.refresh(member)

    user = db.get(User, member.user_id)
    assert user is not None
    return MemberOut(
        id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=member.role,
        is_active=member.is_active,
        created_at=member.created_at,
    )


@router.post("/{store_id}/invites", response_model=InviteCreateResponse, status_code=status.HTTP_201_CREATED)
def create_invite(
    payload: InviteCreateRequest,
    ctx: StoreContext = Depends(require_permission("staff:invite")),
    db: Session = Depends(get_db),
):
    raw_token = generate_invite_token()
    invite = Invite(
        store_id=ctx.store.id,
        email=normalize_email(payload.email),
        role=payload.role,
        token_hash=hash_token(raw_token),
        created_by_user_id=ctx.user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=payload.expires_hours),
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)

    return InviteCreateResponse(
        id=invite.id,
        store_id=invite.store_id,
        email=invite.email,
        role=invite.role,
        invite_token=raw_token,
        expires_at=invite.expires_at,
    )


@router.post("/invites/accept", response_model=StoreMembershipSummary)
def accept_invite(
    payload: InviteAcceptRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token_digest = hash_token(payload.token)
    invite = db.query(Invite).filter(Invite.token_hash == token_digest).first()
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid invitation token")

    if invite.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Invitation has been revoked")

    if invite.accepted_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invitation already accepted")

    if datetime.now(timezone.utc) > _ensure_utc(invite.expires_at):
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Invitation has expired")

    if normalize_email(user.email) != normalize_email(invite.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invitation was issued for a different email address",
        )

    existing_member = (
        db.query(StockMember)
        .filter(StockMember.user_id == user.id, StockMember.store_id == invite.store_id)
        .first()
    )
    if existing_member is not None:
        existing_member.role = invite.role
        existing_member.is_active = True
    else:
        db.add(
            StockMember(
                user_id=user.id,
                store_id=invite.store_id,
                role=invite.role,
                is_active=True,
            )
        )

    invite.accepted_at = datetime.now(timezone.utc)
    db.commit()

    store = db.get(Store, invite.store_id)
    assert store is not None
    return StoreMembershipSummary(
        store_id=store.id,
        store_name=store.name,
        theme_color=store.theme_color,
        currency_code=store.currency_code,
        role=invite.role,
    )
