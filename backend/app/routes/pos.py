import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.invoice import Invoice
from app.schemas.pos import InvoiceCreateRequest, InvoiceOut
from app.services.pos_service import create_invoice, finalize_invoice

router = APIRouter(prefix="/stores/{store_id}/invoices", tags=["POS Invoices"])


@router.get("", response_model=list[InvoiceOut])
def list_invoices(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    return (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.store_id == ctx.store.id)
        .order_by(Invoice.created_at.desc())
        .limit(limit)
        .all()
    )


@router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
def create_pos_invoice(
    payload: InvoiceCreateRequest,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    return create_invoice(
        db,
        store_id=ctx.store.id,
        cashier_user_id=ctx.user.id,
        payload=payload,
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
    )
