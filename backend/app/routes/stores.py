import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db, set_rls_creating_store_context
from app.dependencies import (
    ROLE_PERMISSIONS,
    STAFF_GRANTABLE_PERMISSIONS,
    StoreContext,
    get_current_user,
    parse_custom_permissions_json,
    require_permission,
    resolve_member_permissions,
)
from app.models.invite import Invite
from app.models.member import StockMember
from app.models.store import Store
from app.models.user import User
from app.routes.accounting import seed_store_accounting_defaults
from app.schemas.auth import StoreMembershipSummary
from app.schemas.store import (
    InviteAcceptRequest,
    InviteCreateRequest,
    InviteCreateResponse,
    InviteOut,
    MemberOut,
    MemberRoleUpdateRequest,
    StoreCreateRequest,
    StoreOut,
    StoreUpdateRequest,
)
from app.security import generate_invite_token, hash_token, normalize_email
from app.services.audit_service import log_audit

router = APIRouter(prefix="/stores", tags=["Stores & Staff"])


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _invite_to_out(invite: Invite) -> InviteOut:
    now = datetime.now(timezone.utc)
    if invite.revoked_at is not None:
        invite_status = "revoked"
    elif invite.accepted_at is not None:
        invite_status = "accepted"
    elif now > _ensure_utc(invite.expires_at):
        invite_status = "expired"
    else:
        invite_status = "pending"
    return InviteOut(
        id=invite.id,
        store_id=invite.store_id,
        email=invite.email,
        role=invite.role,
        created_by_user_id=invite.created_by_user_id,
        expires_at=invite.expires_at,
        accepted_at=invite.accepted_at,
        revoked_at=invite.revoked_at,
        created_at=invite.created_at,
        status=invite_status,
    )


def _parse_custom_permissions(member: StockMember) -> list[str]:
    if member.role == "owner":
        return []
    return [
        p
        for p in parse_custom_permissions_json(member.custom_permissions_json)
        if p in STAFF_GRANTABLE_PERMISSIONS
    ]


def _resolve_permissions(member: StockMember) -> list[str]:
    return sorted(resolve_member_permissions(member.role, member.custom_permissions_json))


def _ensure_other_active_owner(
    db: Session,
    store_id: uuid.UUID,
    exclude_member_id: uuid.UUID,
) -> None:
    """Ensure at least one other active owner remains before demoting an owner.

    Locks all active owner rows in deterministic id order (FOR UPDATE on PostgreSQL,
    ignored on SQLite) so concurrent co-owner demotions serialize cleanly without
    deadlocking across PATCH /members and POST /invites/accept.
    """
    active_owners = (
        db.query(StockMember)
        .filter(
            StockMember.store_id == store_id,
            StockMember.role == "owner",
            StockMember.is_active.is_(True),
        )
        .order_by(StockMember.id.asc())
        .with_for_update()
        .all()
    )
    if not any(m.id != exclude_member_id for m in active_owners):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Store must have at least one active owner",
        )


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
            workspace_type=store.workspace_type,
            setup_completed=store.setup_completed,
            store_photo_url=store.store_photo_url,
            address=store.address,
            phone=store.phone,
            business_category=store.business_category,
            tax_rate=store.tax_rate,
            is_tax_inclusive=store.is_tax_inclusive,
            timezone=store.timezone,
            permissions=_resolve_permissions(member),
        )
        for member, store in rows
    ]


@router.post("", response_model=StoreOut, status_code=status.HTTP_201_CREATED)
def create_store(
    payload: StoreCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Store:
    store_id = uuid.uuid4()
    set_rls_creating_store_context(db, store_id)
    try:
        store = Store(
            id=store_id,
            name=payload.name.strip(),
            theme_color=payload.theme_color.upper(),
            currency_code=payload.currency_code.upper(),
            address=(payload.address.strip() or None) if isinstance(payload.address, str) else None,
            phone=(payload.phone.strip() or None) if isinstance(payload.phone, str) else None,
            business_category=(payload.business_category.strip() or None) if isinstance(payload.business_category, str) else None,
            store_photo_url=(payload.store_photo_url.strip() or None) if isinstance(payload.store_photo_url, str) else None,
            setup_completed=payload.setup_completed,
            timezone=payload.timezone,
        )
        db.add(store)
        db.flush()

        db.add(StockMember(user_id=user.id, store_id=store.id, role="owner", is_active=True))
        # Flush the owner membership before seeding cash accounts under PostgreSQL RLS (autoflush=False).
        db.flush()
        seed_store_accounting_defaults(db, store.id)
        log_audit(
            db,
            store_id=store.id,
            actor_user_id=user.id,
            actor_name=user.full_name or user.email,
            action="store.create",
            entity_type="store",
            entity_id=str(store.id),
            summary=f"Created workspace '{store.name}'",
        )
        db.commit()
    finally:
        set_rls_creating_store_context(db, None)

    db.refresh(store)
    return store


@router.get("/{store_id}", response_model=StoreOut)
def get_store(
    ctx: StoreContext = Depends(require_permission("reports:read")),
) -> Store:
    return ctx.store


@router.patch("/{store_id}", response_model=StoreOut)
def update_store(
    payload: StoreUpdateRequest,
    ctx: StoreContext = Depends(require_permission("store:manage")),
    db: Session = Depends(get_db),
) -> Store:
    store = ctx.store
    fields_set = payload.model_fields_set
    if payload.name is not None:
        store.name = payload.name.strip()
    if payload.theme_color is not None:
        store.theme_color = payload.theme_color.upper()
    if payload.currency_code is not None:
        store.currency_code = payload.currency_code.upper()
    for nullable_field in ("address", "phone", "business_category", "store_photo_url"):
        if nullable_field in fields_set:
            val = getattr(payload, nullable_field)
            setattr(store, nullable_field, (val.strip() or None) if isinstance(val, str) else None)
    if payload.tax_rate is not None:
        store.tax_rate = payload.tax_rate
    if payload.is_tax_inclusive is not None:
        store.is_tax_inclusive = payload.is_tax_inclusive
    if payload.setup_completed is not None:
        store.setup_completed = payload.setup_completed
    if payload.timezone is not None:
        store.timezone = payload.timezone

    log_audit(
        db,
        store_id=store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="store.update",
        entity_type="store",
        entity_id=str(store.id),
        summary=f"Updated settings for '{store.name}'",
    )
    db.commit()
    db.refresh(store)
    return store


@router.get("/{store_id}/members", response_model=list[MemberOut])
def list_store_members(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    query = (
        db.query(StockMember, User)
        .join(User, User.id == StockMember.user_id)
        .filter(StockMember.store_id == ctx.store.id)
    )
    if ctx.membership.role not in ("owner", "manager"):
        query = query.filter(StockMember.is_active.is_(True))
    rows = query.order_by(StockMember.created_at.asc()).all()
    can_view_salary = "staff:manage" in resolve_member_permissions(
        ctx.membership.role, ctx.membership.custom_permissions_json
    )
    return [
        MemberOut(
            id=member.id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=member.role,
            is_active=member.is_active,
            permissions=_resolve_permissions(member),
            custom_permissions=_parse_custom_permissions(member),
            salary_amount=member.salary_amount if can_view_salary else None,
            salary_cycle=member.salary_cycle if can_view_salary else None,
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

    user = db.get(User, member.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if ctx.membership.role != "owner":
        if member.role == "owner" or payload.role == "owner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only a store owner can assign the owner role or modify owner accounts",
            )
        if member.user_id == ctx.user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You cannot modify your own role or permissions",
            )

    if member.user_id == ctx.user.id and payload.is_active is False:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot deactivate your own account")

    effective_is_active = member.is_active if payload.is_active is None else payload.is_active
    if (member.role == "owner" or payload.role == "owner") and not effective_is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Owner accounts cannot be disabled")

    if member.role == "owner" and payload.role != "owner":
        _ensure_other_active_owner(db, ctx.store.id, member.id)

    member.role = payload.role
    if payload.is_active is not None:
        member.is_active = payload.is_active
    if payload.role == "owner":
        member.custom_permissions_json = json.dumps([])
    elif payload.custom_permissions is not None:
        base_perms = ROLE_PERMISSIONS.get(payload.role, set())
        extra_perms = sorted({p for p in payload.custom_permissions if p not in base_perms})
        member.custom_permissions_json = json.dumps(extra_perms)
    if payload.salary_amount is not None:
        member.salary_amount = payload.salary_amount
    if payload.salary_cycle is not None:
        member.salary_cycle = payload.salary_cycle

    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="staff.update",
        entity_type="member",
        entity_id=str(member.id),
        summary=(
            f"Updated staff member {user.full_name} ({user.email}) "
            f"role={member.role}, active={member.is_active}, salary={member.salary_amount}"
        ),
    )
    db.commit()
    db.refresh(member)

    return MemberOut(
        id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=member.role,
        is_active=member.is_active,
        permissions=_resolve_permissions(member),
        custom_permissions=_parse_custom_permissions(member),
        salary_amount=member.salary_amount,
        salary_cycle=member.salary_cycle,
        created_at=member.created_at,
    )


@router.delete("/{store_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    member_id: uuid.UUID,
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

    if member.user_id == ctx.user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Owner cannot remove self")

    if member.role == "owner":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Owner accounts cannot be removed")

    user = db.get(User, member.user_id)
    target_label = f"{user.full_name} ({user.email})" if user else str(member.user_id)
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="staff.remove",
        entity_type="member",
        entity_id=str(member.id),
        summary=f"Permanently removed staff member {target_label} (role={member.role})",
    )
    db.delete(member)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{store_id}/invites", response_model=list[InviteOut])
def list_invites(
    ctx: StoreContext = Depends(require_permission("staff:invite")),
    db: Session = Depends(get_db),
):
    invites = (
        db.query(Invite)
        .filter(Invite.store_id == ctx.store.id)
        .order_by(Invite.created_at.desc())
        .all()
    )
    return [_invite_to_out(inv) for inv in invites]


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
    db.flush()
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="invite.create",
        entity_type="invite",
        entity_id=str(invite.id),
        summary=f"Created {invite.role} invitation for {invite.email}",
    )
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


@router.post("/{store_id}/invites/{invite_id}/revoke", response_model=InviteOut)
def revoke_invite(
    invite_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("staff:invite")),
    db: Session = Depends(get_db),
):
    invite = (
        db.query(Invite)
        .filter(Invite.id == invite_id, Invite.store_id == ctx.store.id)
        .first()
    )
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found")

    if invite.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot revoke an already accepted invitation",
        )
    if invite.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Invitation has already been revoked",
        )

    invite.revoked_at = datetime.now(timezone.utc)
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="invite.revoke",
        entity_type="invite",
        entity_id=str(invite.id),
        summary=f"Revoked {invite.role} invitation for {invite.email}",
    )
    db.commit()
    db.refresh(invite)
    return _invite_to_out(invite)


@router.post("/invites/accept", response_model=StoreMembershipSummary)
def accept_invite(
    payload: InviteAcceptRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token_digest = hash_token(payload.token)
    invite = db.query(Invite).filter(Invite.token_hash == token_digest).with_for_update().first()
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
        if existing_member.role == "owner" and invite.role != "owner":
            _ensure_other_active_owner(db, invite.store_id, existing_member.id)
        if existing_member.role != invite.role:
            existing_member.custom_permissions_json = json.dumps([])
        existing_member.role = invite.role
        existing_member.is_active = True
        member = existing_member
    else:
        member = StockMember(
            user_id=user.id,
            store_id=invite.store_id,
            role=invite.role,
            is_active=True,
        )
        db.add(member)

    try:
        db.flush()
        invite.accepted_at = datetime.now(timezone.utc)
        # Flush membership before log_audit so PostgreSQL audit_events_insert_members RLS passes.
        log_audit(
            db,
            store_id=invite.store_id,
            actor_user_id=user.id,
            actor_name=user.full_name or user.email,
            action="invite.accept",
            entity_type="invite",
            entity_id=str(invite.id),
            summary=f"{user.full_name or user.email} accepted {invite.role} invitation",
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        refreshed_invite = db.query(Invite).filter(Invite.token_hash == token_digest).first()
        if refreshed_invite is not None and refreshed_invite.accepted_at is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invitation already accepted")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Membership was updated concurrently; please retry",
        )
    db.refresh(member)

    store = db.get(Store, invite.store_id)
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Store not found for this invitation",
        )
    return StoreMembershipSummary(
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
        permissions=_resolve_permissions(member),
    )
