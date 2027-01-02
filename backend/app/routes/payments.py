import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.payment import Payment
from app.schemas.pos import (
    InvoiceOut,
    PaymentCheckResponse,
    PaymentInitiateRequest,
    PaymentOut,
    PaymentVerifyRequest,
)
from app.services.payment_service import (
    check_payment_status,
    initiate_payment,
    verify_payment,
)

router = APIRouter(prefix="/stores/{store_id}/payments", tags=["Payments (Khalti Test / Cash)"])


class PaymentVerifyResponse(BaseModel):
    payment: PaymentOut
    invoice: InvoiceOut


@router.post("/initiate", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
def initiate_store_payment(
    payload: PaymentInitiateRequest,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    return initiate_payment(db, store_id=ctx.store.id, payload=payload)


@router.post("/verify", response_model=PaymentVerifyResponse)
def verify_store_payment(
    payload: PaymentVerifyRequest,
    ctx: StoreContext = Depends(require_permission("payment:verify")),
    db: Session = Depends(get_db),
):
    payment, invoice = verify_payment(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        payload=payload,
    )
    return PaymentVerifyResponse(
        payment=PaymentOut.model_validate(payment),
        invoice=InvoiceOut.model_validate(invoice),
    )


@router.post("/{payment_id}/check", response_model=PaymentCheckResponse)
def check_store_payment_status(
    payment_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("payment:verify")),
    db: Session = Depends(get_db),
):
    """Verify/poll a payment through the single authoritative verify_payment() flow."""
    check_status, payment, invoice, detail = check_payment_status(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        payment_id=payment_id,
    )
    return PaymentCheckResponse(
        status=check_status,
        payment=PaymentOut.model_validate(payment),
        invoice=InvoiceOut.model_validate(invoice) if invoice is not None else None,
        detail=detail,
    )


@router.get("/{payment_id}", response_model=PaymentOut)
def get_store_payment_status(
    payment_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    """Read-only payment status lookup for the active store."""
    payment = (
        db.query(Payment)
        .filter(Payment.id == payment_id, Payment.store_id == ctx.store.id)
        .first()
    )
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    return PaymentOut.model_validate(payment)
