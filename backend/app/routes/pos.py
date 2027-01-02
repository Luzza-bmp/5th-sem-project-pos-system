import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.dependencies import StoreContext, require_permission, resolve_member_permissions
from app.models.invoice import Invoice
from app.schemas.common import PG_INT32_MAX, escape_like_pattern
from app.schemas.pos import (
    InvoiceCreateRequest,
    InvoiceOut,
    InvoiceReturnRequest,
    InvoiceUpdateRequest,
)
from app.services.pos_service import (
    cancel_draft_invoice,
    create_invoice,
    finalize_invoice,
    update_invoice,
    void_or_return_invoice,
)

router = APIRouter(prefix="/stores/{store_id}/invoices", tags=["POS Invoices"])


@router.get("", response_model=list[InvoiceOut])
def list_invoices(
    q: str | None = Query(default=None, max_length=100),
    status_filter: Literal["draft", "pending_payment", "pending", "paid", "cancelled", "refunded"] | None = Query(
        default=None,
        alias="status",
    ),
    order_type: Literal["sale", "purchase"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=PG_INT32_MAX),
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Invoice)
        .options(selectinload(Invoice.items), selectinload(Invoice.payments))
        .filter(Invoice.store_id == ctx.store.id)
    )
    if status_filter == "pending_payment":
        query = query.filter(Invoice.status.in_(("pending_payment", "pending")))
    elif status_filter is not None:
        query = query.filter(Invoice.status == status_filter)
    if order_type is not None:
        query = query.filter(Invoice.order_type == order_type)
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip())}%"
        query = query.filter(
            or_(
                Invoice.invoice_number.ilike(pattern, escape="\\"),
                Invoice.customer_name.ilike(pattern, escape="\\"),
            )
        )
    return (
        query.order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
def create_pos_invoice(
    payload: InvoiceCreateRequest,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    allowed_perms = resolve_member_permissions(
        ctx.membership.role,
        ctx.membership.custom_permissions_json,
    )
    is_manager_or_owner = ctx.membership.role in {"owner", "manager"}
    return create_invoice(
        db,
        store_id=ctx.store.id,
        cashier_user_id=ctx.user.id,
        payload=payload,
        allow_price_override=is_manager_or_owner,
        allow_purchase_orders="product:write" in allowed_perms,
        allow_tax_override=is_manager_or_owner or "orders:manage" in allowed_perms,
        allow_discount_override=is_manager_or_owner or "orders:manage" in allowed_perms,
    )


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(
    invoice_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    invoice = (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.id == invoice_id, Invoice.store_id == ctx.store.id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    return invoice


@router.post("/{invoice_id}/finalize", response_model=InvoiceOut)
def finalize_pos_invoice(
    invoice_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    return finalize_invoice(
        db,
        store_id=ctx.store.id,
        invoice_id=invoice_id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
    )


@router.patch("/{invoice_id}", response_model=InvoiceOut)
def edit_pos_invoice(
    invoice_id: uuid.UUID,
    payload: InvoiceUpdateRequest,
    ctx: StoreContext = Depends(require_permission("orders:manage")),
    db: Session = Depends(get_db),
):
    return update_invoice(
        db,
        store_id=ctx.store.id,
        invoice_id=invoice_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
    )


@router.post("/{invoice_id}/cancel-draft", response_model=InvoiceOut)
def cancel_pos_draft_invoice(
    invoice_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    return cancel_draft_invoice(
        db,
        store_id=ctx.store.id,
        invoice_id=invoice_id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
    )


@router.post("/{invoice_id}/void", response_model=InvoiceOut)
def void_pos_invoice(
    invoice_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("orders:manage")),
    db: Session = Depends(get_db),
):
    return void_or_return_invoice(
        db,
        store_id=ctx.store.id,
        invoice_id=invoice_id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        target_status="cancelled",
        reason="Order voided",
    )


@router.post("/{invoice_id}/return", response_model=InvoiceOut)
def return_pos_invoice(
    invoice_id: uuid.UUID,
    payload: InvoiceReturnRequest,
    ctx: StoreContext = Depends(require_permission("orders:manage")),
    db: Session = Depends(get_db),
):
    return void_or_return_invoice(
        db,
        store_id=ctx.store.id,
        invoice_id=invoice_id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        target_status="refunded",
        reason=payload.reason,
    )
