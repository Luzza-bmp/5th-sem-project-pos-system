from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.schemas.pos import (
    InvoiceOut,
    PaymentInitiateRequest,
    PaymentOut,
    PaymentVerifyRequest,
)
from app.services.payment_service import initiate_payment, verify_payment

router = APIRouter(prefix="/stores/{store_id}/payments", tags=["Payments (eSewa / Khalti Test)"])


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
        payload=payload,
    )
    return PaymentVerifyResponse(
        payment=PaymentOut.model_validate(payment),
        invoice=InvoiceOut.model_validate(invoice),
    )
