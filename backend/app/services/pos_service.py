"""Point-of-Sale invoice calculation, atomic stock deduction, and idempotent finalization."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import Session, joinedload

from app.models.invoice import Invoice
from app.models.item import InvoiceItem
from app.models.payment import Payment
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.schemas.pos import InvoiceCreateRequest


def _generate_invoice_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:6].upper()
    return f"INV-{stamp}-{suffix}"


def create_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    cashier_user_id: uuid.UUID,
    payload: InvoiceCreateRequest,
) -> Invoice:
    # Aggregate requested quantities per product_id in case the cart lists duplicates
    qty_by_product: dict[uuid.UUID, int] = {}
    for item in payload.items:
        qty_by_product[item.product_id] = qty_by_product.get(item.product_id, 0) + item.qty

    products = (
        db.query(Product)
        .filter(
            Product.store_id == store_id,
            Product.id.in_(list(qty_by_product.keys())),
            Product.is_active.is_(True),
        )
        .all()
    )
    product_map = {p.id: p for p in products}

    if len(product_map) != len(qty_by_product):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more products were not found in this store",
        )

    subtotal = Decimal("0.00")
    invoice_items: list[InvoiceItem] = []

    for product_id, qty in qty_by_product.items():
        product = product_map[product_id]
        if product.stock_qty < qty:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Insufficient stock for '{product.name}' (available: {product.stock_qty}, requested: {qty})",
            )
        line_total = (product.unit_price * qty).quantize(Decimal("0.01"))
        subtotal += line_total
        invoice_items.append(
            InvoiceItem(
                product_id=product.id,
                product_name_snapshot=product.name,
                unit_type_snapshot=product.unit_type,
                qty=qty,
                unit_price=product.unit_price,
                line_total=line_total,
            )
        )

    if payload.discount > subtotal:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Discount cannot exceed invoice subtotal",
        )

    total = (subtotal - payload.discount).quantize(Decimal("0.01"))
    invoice = Invoice(
        store_id=store_id,
        cashier_user_id=cashier_user_id,
        invoice_number=_generate_invoice_number(),
        customer_name=payload.customer_name.strip() if payload.customer_name else None,
        status="draft",
        subtotal=subtotal,
        discount=payload.discount,
        total=total,
        items=invoice_items,
    )
    db.add(invoice)
    db.commit()
    return (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.id == invoice.id)
        .one()
    )


def finalize_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    invoice_id: uuid.UUID,
    actor_user_id: uuid.UUID,
) -> Invoice:
    invoice = (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.id == invoice_id, Invoice.store_id == store_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    # Idempotency guard: finalizing an already-paid invoice never deducts stock twice
    if invoice.status == "paid":
        return invoice

    if invoice.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cancelled invoice cannot be finalized")

    verified_payment = (
        db.query(Payment)
        .filter(
            Payment.invoice_id == invoice.id,
            Payment.store_id == store_id,
            Payment.status == "verified",
        )
        .first()
    )
    if verified_payment is None:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Payment must be verified by the server before finalizing stock",
        )

    # Atomic stock deduction per item (safe against concurrent checkouts on both Postgres & SQLite)
    try:
        for item in sorted(invoice.items, key=lambda i: str(i.product_id)):
            stmt = (
                update(Product)
                .where(
                    Product.id == item.product_id,
                    Product.store_id == store_id,
                    Product.stock_qty >= item.qty,
                )
                .values(stock_qty=Product.stock_qty - item.qty)
            )
            result = db.execute(stmt)
            if result.rowcount != 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Insufficient stock for '{item.product_name_snapshot}' during checkout",
                )

            updated_product = db.get(Product, item.product_id)
            assert updated_product is not None
            db.add(
                StockMovement(
                    store_id=store_id,
                    product_id=item.product_id,
                    actor_user_id=actor_user_id,
                    movement_type="sale",
                    delta_qty=-item.qty,
                    balance_after=updated_product.stock_qty,
                    reference_type="invoice",
                    reference_id=str(invoice.id),
                    note=f"Sale {invoice.invoice_number}",
                )
            )

        invoice.status = "paid"
        invoice.finalized_at = datetime.now(timezone.utc)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to finalize invoice atomically",
        ) from exc

    return (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.id == invoice.id)
        .one()
    )
