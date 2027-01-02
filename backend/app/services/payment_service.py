"""Server-side payment initiation and verification (Khalti + cash)."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.schemas.pos import PaymentInitiateRequest, PaymentVerifyRequest
from app.services.pos_service import finalize_invoice

KHALTI_HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _npr_to_paisa(amount: Decimal) -> int:
    """Convert an NPR amount to integer paisa using exact Decimal arithmetic."""
    try:
        quantized = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        paisa = (quantized * Decimal("100")).to_integral_exact()
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid payment amount",
        ) from exc
    if paisa < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment amount cannot be negative",
        )
    return int(paisa)


def _validate_khalti_payment_url(raw_url: Any) -> str:
    if not isinstance(raw_url, str):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti response missing valid payment_url",
        )
    cleaned = raw_url.strip()
    if not cleaned or len(cleaned) > 2048:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti response missing valid payment_url",
        )
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti returned an invalid payment_url",
        )
    return cleaned


def _parse_khalti_expiry(raw_expiry: Any, fallback: datetime) -> datetime:
    if not isinstance(raw_expiry, str) or not raw_expiry.strip():
        return fallback
    candidate = raw_expiry.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return fallback
    parsed_utc = _ensure_utc(parsed)
    return parsed_utc if parsed_utc > datetime.now(timezone.utc) else fallback


def _extract_safe_khalti_error(resp: httpx.Response, secret_key: str) -> str:
    detail: str | None = None
    try:
        body = resp.json()
        if isinstance(body, dict):
            raw_detail = body.get("detail") or body.get("message") or body.get("error_key")
            if isinstance(raw_detail, str) and raw_detail.strip():
                detail = raw_detail.strip()
    except (ValueError, json.JSONDecodeError):
        detail = None

    if detail:
        if secret_key:
            detail = detail.replace(secret_key, "[REDACTED]")
        detail = detail[:240]
        return f"Khalti payment initiation rejected ({resp.status_code}): {detail}"
    return f"Khalti payment initiation failed ({resp.status_code})"


def _initiate_khalti_epayment(
    settings: Settings,
    *,
    invoice: Invoice,
    amount_paisa: int,
    purchase_order_id: str,
    default_expires_at: datetime,
) -> tuple[str, str, datetime, str]:
    """Call Khalti ePayment initiate API and return (pidx, payment_url, expires_at, sanitized_raw_response)."""
    body: dict[str, Any] = {
        "return_url": settings.khalti_return_url,
        "website_url": settings.khalti_website_url,
        "amount": amount_paisa,
        "purchase_order_id": purchase_order_id,
        "purchase_order_name": f"Invoice {invoice.invoice_number}",
    }
    customer_name = (invoice.customer_name or "").strip()
    if customer_name:
        body["customer_info"] = {"name": customer_name}

    headers = {
        "Authorization": f"Key {settings.khalti_secret_key}",
        "Content-Type": "application/json",
    }

    try:
        resp = httpx.post(
            settings.khalti_initiate_url,
            headers=headers,
            json=body,
            timeout=KHALTI_HTTP_TIMEOUT,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Khalti payment initiation timed out; please retry",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach Khalti payment gateway",
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_extract_safe_khalti_error(resp, settings.khalti_secret_key),
        )

    try:
        data = resp.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti returned an invalid JSON response",
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti returned an unexpected response format",
        )

    raw_pidx = data.get("pidx")
    if not isinstance(raw_pidx, str) or not raw_pidx.strip() or len(raw_pidx.strip()) > 255:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti response missing valid pidx",
        )
    pidx = raw_pidx.strip()
    payment_url = _validate_khalti_payment_url(data.get("payment_url"))
    expires_at = _parse_khalti_expiry(data.get("expires_at"), default_expires_at)

    sanitized_response: dict[str, Any] = {
        "provider": "khalti",
        "environment": settings.khalti_env,
        "pidx": pidx,
        "payment_url": payment_url,
        "purchase_order_id": purchase_order_id,
        "amount_paisa": amount_paisa,
    }
    if isinstance(data.get("expires_at"), str) and data["expires_at"].strip():
        sanitized_response["expires_at"] = data["expires_at"].strip()
    if isinstance(data.get("expires_in"), (int, float)) and not isinstance(data.get("expires_in"), bool):
        sanitized_response["expires_in"] = data["expires_in"]

    return pidx, payment_url, expires_at, json.dumps(sanitized_response)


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
    if invoice.status not in {"draft", "pending", "pending_payment"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice in status '{invoice.status}' cannot initiate payment",
        )

    settings = get_settings()
    default_expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    expires_at = default_expires_at
    checkout_url: str | None = None
    qr_payload: str | None = None
    raw_response: str | None = None

    use_real_khalti = payload.provider == "khalti_test" and not settings.payment_allow_sandbox_simulation
    if use_real_khalti:
        try:
            settings.validate_khalti_config()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Khalti payment configuration is incomplete or invalid",
            ) from exc

        amount_paisa = _npr_to_paisa(invoice.total)
        if amount_paisa <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Khalti payment amount must be greater than zero",
            )

        purchase_order_id = f"{invoice.invoice_number}-{uuid.uuid4().hex[:8].upper()}"
        provider_ref, checkout_url, expires_at, raw_response = _initiate_khalti_epayment(
            settings,
            invoice=invoice,
            amount_paisa=amount_paisa,
            purchase_order_id=purchase_order_id,
            default_expires_at=default_expires_at,
        )
        qr_payload = checkout_url
    else:
        provider_ref = f"{payload.provider.upper()}-{uuid.uuid4().hex[:12].upper()}"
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
        checkout_url=checkout_url,
        qr_payload=qr_payload,
        raw_response=raw_response,
        expires_at=expires_at,
    )
    is_postgres = db.bind is not None and db.bind.dialect.name == "postgresql"
    try:
        db.add(payment)
        db.flush()
        if is_postgres:
            # Transition invoice status via SECURITY DEFINER so cashiers do not need broad UPDATE RLS on invoices.
            db.execute(
                text("SELECT public.mark_invoice_pending_payment(:store_id, :invoice_id)"),
                {"store_id": store_id, "invoice_id": invoice.id},
            )
            db.expire(invoice, ["status", "updated_at"])
        else:
            invoice.status = "pending_payment"
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
        if sqlstate == "42501":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied for invoice payment initiation") from exc
        if sqlstate == "P0002":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found") from exc
        if sqlstate == "P0001":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invoice cannot transition to pending_payment") from exc
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(payment)
    return payment


def _sanitize_khalti_lookup_response(
    data: dict[str, Any],
    *,
    environment: str,
    stored_pidx: str,
    expected_amount_paisa: int,
) -> str:
    sanitized: dict[str, Any] = {
        "provider": "khalti",
        "environment": environment,
        "stored_pidx": stored_pidx,
        "expected_amount_paisa": expected_amount_paisa,
    }
    for key in ("pidx", "status", "transaction_id"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            sanitized[key] = val.strip()[:255]
    for key in ("total_amount", "fee"):
        val = data.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            sanitized[key] = val
    if isinstance(data.get("refunded"), bool):
        sanitized["refunded"] = data["refunded"]
    return json.dumps(sanitized)


def _lookup_khalti_epayment(
    settings: Settings,
    *,
    payment: Payment,
) -> tuple[str, str]:
    """
    Call Khalti's official lookup API using the stored pidx (Payment.provider_ref).

    Returns (outcome, sanitized_raw_response) where outcome is one of:
    - "completed": verified Completed, pidx matches, and total_amount matches expected paisa.
    - "pending": Khalti reports Pending or Initiated (caller should keep payment initiated).
    - "expired": Khalti reports Expired.
    - "canceled": Khalti reports User canceled.
    """
    stored_pidx = (payment.provider_ref or "").strip()
    if not stored_pidx:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payment is missing a stored Khalti pidx reference",
        )

    expected_amount_paisa = _npr_to_paisa(payment.amount)
    headers = {
        "Authorization": f"Key {settings.khalti_secret_key}",
        "Content-Type": "application/json",
    }

    try:
        resp = httpx.post(
            settings.khalti_lookup_url,
            headers=headers,
            json={"pidx": stored_pidx},
            timeout=KHALTI_HTTP_TIMEOUT,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Khalti verification timed out; please retry",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach Khalti payment gateway",
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_extract_safe_khalti_error(resp, settings.khalti_secret_key),
        )

    try:
        data = resp.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti lookup returned an invalid JSON response",
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti lookup returned an unexpected response format",
        )

    sanitized_raw = _sanitize_khalti_lookup_response(
        data,
        environment=settings.khalti_env,
        stored_pidx=stored_pidx,
        expected_amount_paisa=expected_amount_paisa,
    )

    resp_pidx = data.get("pidx")
    if not isinstance(resp_pidx, str) or resp_pidx.strip() != stored_pidx:
        payment.raw_response = sanitized_raw
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti lookup response pidx does not match stored payment reference",
        )

    raw_status = data.get("status")
    if not isinstance(raw_status, str) or not raw_status.strip():
        payment.raw_response = sanitized_raw
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Khalti lookup response missing payment status",
        )

    normalized_status = raw_status.strip().lower()
    if normalized_status == "completed":
        total_amount = data.get("total_amount")
        if (
            not isinstance(total_amount, int)
            or isinstance(total_amount, bool)
            or total_amount != expected_amount_paisa
        ):
            payment.raw_response = sanitized_raw
            payment.status = "failed"
            return "amount_mismatch", sanitized_raw
        return "completed", sanitized_raw

    if normalized_status in {"pending", "initiated"}:
        return "pending", sanitized_raw

    if normalized_status == "expired":
        return "expired", sanitized_raw

    if normalized_status == "user canceled":
        return "canceled", sanitized_raw

    payment.raw_response = sanitized_raw
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"Khalti returned unsupported payment status '{raw_status.strip()}'",
    )


def _verify_with_provider(payment: Payment, req: PaymentVerifyRequest) -> tuple[bool, str]:
    """Verify transaction status with Khalti test API or deterministic sandbox."""
    settings = get_settings()
    outcome = req.simulate_outcome or "success"

    if payment.provider == "cash":
        return outcome == "success", json.dumps({"provider": "cash", "verified": True})

    if outcome == "failed":
        return False, json.dumps({"status": "FAILED", "reason": "Provider declined transaction"})

    if outcome == "timeout":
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

    # Live Khalti sandbox HTTP verification when real test key & token are supplied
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
    actor_name: str | None = None,
    payload: PaymentVerifyRequest,
) -> tuple[Payment, Invoice]:
    payment = (
        db.query(Payment)
        .filter(Payment.provider_ref == payload.provider_ref, Payment.store_id == store_id)
        .with_for_update()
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

    if payment.provider not in ("khalti_test", "cash"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported payment provider: {payment.provider}",
        )

    if payment.status == "expired":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment session has expired",
        )

    if payment.status not in {"initiated", "pending"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Payment in status '{payment.status}' cannot be verified",
        )

    now = datetime.now(timezone.utc)
    if payment.expires_at is not None and now > _ensure_utc(payment.expires_at):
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
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    if invoice.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cancelled invoice cannot be paid")
    if invoice.status == "paid":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invoice is already paid")
    if invoice.status not in {"draft", "pending", "pending_payment"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice in status '{invoice.status}' cannot be finalized",
        )

    settings = get_settings()
    use_real_khalti = payment.provider == "khalti_test" and not settings.payment_allow_sandbox_simulation

    if use_real_khalti:
        if payload.simulate_outcome is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Simulation outcomes are disabled when real Khalti payments are enabled",
            )
        try:
            settings.validate_khalti_config()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Khalti payment configuration is incomplete or invalid",
            ) from exc

        outcome, raw_response = _lookup_khalti_epayment(settings, payment=payment)
        payment.raw_response = raw_response

        if outcome == "pending":
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Khalti payment is still pending; please retry verification",
            )
        if outcome == "expired":
            payment.status = "expired"
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Khalti payment has expired",
            )
        if outcome == "canceled":
            payment.status = "failed"
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail="Khalti payment was canceled by user",
            )
        if outcome == "amount_mismatch":
            payment.status = "failed"
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Khalti verified amount does not match invoice payment amount",
            )
    else:
        verified, raw_response = _verify_with_provider(payment, payload)
        payment.raw_response = raw_response
        if not verified:
            payment.status = "failed"
            db.commit()
            raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail="Provider rejected payment")

    is_postgres = db.bind is not None and db.bind.dialect.name == "postgresql"
    if is_postgres:
        db.flush()
        try:
            db.execute(
                text("SELECT public.mark_payment_verified(:store_id, :payment_id, :raw_response)"),
                {"store_id": store_id, "payment_id": payment.id, "raw_response": raw_response},
            )
        except DBAPIError as exc:
            db.rollback()
            sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
            if sqlstate == "42501":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied for payment verification",
                ) from exc
            if sqlstate == "P0002":
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Payment or invoice not found",
                ) from exc
            if sqlstate == "P0003":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Payment amount does not cover invoice total",
                ) from exc
            if sqlstate == "P0001":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Payment or invoice is not eligible for verification",
                ) from exc
            raise
        db.expire(payment, ["status", "verified_at", "raw_response"])
    else:
        payment.status = "verified"
        payment.verified_at = now
        db.flush()

    invoice = finalize_invoice(
        db,
        store_id=store_id,
        invoice_id=payment.invoice_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        commit=False,
    )
    db.commit()
    db.refresh(payment)
    db.refresh(invoice)
    return payment, invoice


def check_payment_status(
    db: Session,
    *,
    store_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_name: str | None = None,
    payment_id: uuid.UUID,
) -> tuple[str, Payment, Invoice | None, str | None]:
    """
    Poll/check a payment through the single authoritative verify_payment() path.

    Returns (check_status, payment, finalized_invoice_or_none, detail).
    """
    payment = (
        db.query(Payment)
        .filter(Payment.id == payment_id, Payment.store_id == store_id)
        .with_for_update()
        .first()
    )
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")

    if payment.status == "verified":
        invoice = (
            db.query(Invoice)
            .filter(Invoice.id == payment.invoice_id, Invoice.store_id == store_id)
            .first()
        )
        if invoice is not None and invoice.status == "paid":
            return "verified", payment, invoice, "Payment verified and invoice finalized"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payment is verified but invoice is not finalized",
        )

    if payment.status in {"failed", "expired", "refunded"}:
        return payment.status, payment, None, f"Payment {payment.status}"

    if not payment.provider_ref:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payment is missing provider reference",
        )

    try:
        verified_payment, finalized_invoice = verify_payment(
            db,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_name=actor_name,
            payload=PaymentVerifyRequest(
                provider_ref=payment.provider_ref,
                paid_amount=payment.amount,
            ),
        )
        return "verified", verified_payment, finalized_invoice, "Payment verified and invoice finalized"
    except HTTPException as exc:
        if exc.status_code in {502, 504}:
            raise

        db.expire(payment)
        refreshed = (
            db.query(Payment)
            .filter(Payment.id == payment_id, Payment.store_id == store_id)
            .one()
        )
        if refreshed.status in {"expired", "failed"}:
            return refreshed.status, refreshed, None, str(exc.detail)
        if exc.status_code == status.HTTP_409_CONFLICT and refreshed.status in {"initiated", "pending"}:
            return "pending", refreshed, None, str(exc.detail)
        raise
