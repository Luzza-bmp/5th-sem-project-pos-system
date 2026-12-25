"""Server-side payment initiation and verification (eSewa & Khalti test mode + cash)."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.schemas.pos import PaymentInitiateRequest, PaymentVerifyRequest
from app.services.pos_service import finalize_invoice


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def initiate_payment(
    db: Session,
    *,
    store_id: uuid.UUID,
    payload: PaymentInitiateRequest,
) -> Payment:
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == payload.invoice_id, Invoice.store_id == store_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    if invoice.status == "paid":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invoice is already paid")
    if invoice.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invoice is cancelled")

    provider_ref = f"{payload.provider.upper()}-{uuid.uuid4().hex[:12].upper()}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)

    qr_payload: str | None = None
    if payload.provider != "cash":
        qr_data = {
            "provider": payload.provider,
            "merchant": "PASALEY_TEST",
            "invoice_number": invoice.invoice_number,
            "provider_ref": provider_ref,
            "amount": str(invoice.total),
            "currency": "NPR",
            "expires_at": expires_at.isoformat(),
        }
        qr_payload = json.dumps(qr_data)

    payment = Payment(
        store_id=store_id,
        invoice_id=invoice.id,
        provider=payload.provider,
        provider_ref=provider_ref,
        amount=invoice.total,
        status="initiated",
        qr_payload=qr_payload,
        expires_at=expires_at,
    )
    invoice.status = "pending_payment"
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def _verify_with_provider(payment: Payment, req: PaymentVerifyRequest) -> tuple[bool, str]:
    """Verify transaction status with eSewa/Khalti test API or deterministic sandbox."""
    settings = get_settings()

    if payment.provider == "cash":
        return req.simulate_outcome == "success", json.dumps({"provider": "cash", "verified": True})

    if req.simulate_outcome == "failed":
        return False, json.dumps({"status": "FAILED", "reason": "Provider declined transaction"})

    if req.simulate_outcome == "timeout":
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Payment provider verification timed out; please retry",
        )

    if payment.amount.quantize(Decimal("0.01")) == Decimal("0.00"):
        return True, json.dumps(
            {
                "mode": "zero_total",
                "provider": payment.provider,
                "provider_ref": payment.provider_ref,
                "status": "COMPLETE",
            }
        )

    # Live eSewa / Khalti sandbox HTTP verification when real test keys & token are supplied
    if (
        payment.provider == "khalti_test"
        and settings.khalti_secret_key
        and req.provider_token
        and not settings.payment_allow_sandbox_simulation
    ):
        try:
            resp = httpx.post(
                settings.khalti_verify_url,
                headers={"Authorization": f"Key {settings.khalti_secret_key}"},
                json={"pidx": req.provider_token},
                timeout=8.0,
            )
            data = resp.json()
            ok = resp.status_code == 200 and data.get("status") == "Completed"
            return ok, json.dumps(data)
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=504, detail="Khalti verification timed out") from exc

    if (
        payment.provider == "esewa_test"
        and req.provider_token
        and not settings.payment_allow_sandbox_simulation
    ):
        try:
            resp = httpx.get(
                settings.esewa_verify_url,
                params={
                    "product_code": settings.esewa_product_code,
                    "total_amount": str(payment.amount),
                    "transaction_uuid": payment.provider_ref,
                },
                timeout=8.0,
            )
            data = resp.json()
            ok = resp.status_code == 200 and data.get("status") == "COMPLETE"
            return ok, json.dumps(data)
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=504, detail="eSewa verification timed out") from exc

    # Deterministic test-sandbox verification for local/academic prototype
    return True, json.dumps(
        {
            "mode": "sandbox_test",
            "provider": payment.provider,
            "provider_ref": payment.provider_ref,
            "status": "COMPLETE",
        }
    )


def verify_payment(
    db: Session,
    *,
    store_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: PaymentVerifyRequest,
) -> tuple[Payment, Invoice]:
    payment = (
        db.query(Payment)
        .filter(Payment.provider_ref == payload.provider_ref, Payment.store_id == store_id)
        .first()
    )
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment reference not found")

    if payment.status == "verified":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate callback rejected: payment is already verified",
        )

    if payment.status == "failed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payment has already failed; initiate a new payment attempt",
        )

    now = datetime.now(timezone.utc)
    if now > _ensure_utc(payment.expires_at):
        payment.status = "expired"
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payment session has expired")

    if payload.paid_amount.quantize(Decimal("0.01")) != payment.amount.quantize(Decimal("0.01")):
        payment.status = "failed"
        payment.raw_response = json.dumps(
            {"error": "amount_mismatch", "expected": str(payment.amount), "received": str(payload.paid_amount)}
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Amount mismatch: expected {payment.amount}, got {payload.paid_amount}",
        )

    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == payment.invoice_id, Invoice.store_id == store_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    if invoice.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cancelled invoice cannot be paid")

    verified, raw_response = _verify_with_provider(payment, payload)
    payment.raw_response = raw_response
    if not verified:
        payment.status = "failed"
        db.commit()
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail="Provider rejected payment")

    payment.status = "verified"
    payment.verified_at = now
    db.commit()

    invoice = finalize_invoice(
        db,
        store_id=store_id,
        invoice_id=payment.invoice_id,
        actor_user_id=actor_user_id,
    )
    db.refresh(payment)
    return payment, invoice
