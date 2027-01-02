"""Point-of-Sale invoice calculation, atomic stock deduction, and idempotent finalization."""

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException, status
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.accounting import CashAccount
from app.models.invoice import Invoice
from app.models.item import InvoiceItem
from app.models.party import Party
from app.models.payment import Payment
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.models.store import Store
from app.schemas.common import PG_INT32_MAX
from app.schemas.pos import InvoiceCreateRequest, InvoiceUpdateRequest
from app.services.audit_service import create_notification, log_audit, resolve_actor_name
from app.services.reporting_service import normalize_payment_method
from app.services.stock_service import increment_product_stock

MAX_NUMERIC_12_2 = Decimal("9999999999.99")


def _adjust_cash_account_sqlite(db: Session, store_id: uuid.UUID, delta: Decimal) -> None:
    """Adjust the store's default cash account on SQLite (PostgreSQL uses SECURITY DEFINER)."""
    if delta == Decimal("0.00"):
        return
    accounts = (
        db.query(CashAccount)
        .filter(CashAccount.store_id == store_id)
        .order_by(CashAccount.created_at.asc(), CashAccount.id.asc())
        .all()
    )
    if not accounts:
        return
    target = (
        next((a for a in accounts if a.account_type == "cash" and a.is_default), None)
        or next((a for a in accounts if a.account_type == "cash"), None)
        or next((a for a in accounts if a.is_default), None)
        or accounts[0]
    )
    new_balance = Decimal(str(target.balance)) + delta
    _validate_numeric_12_2(new_balance, "Cash account balance")
    target.balance = new_balance


def _validate_numeric_12_2(value: Decimal, field_label: str) -> None:
    if value > MAX_NUMERIC_12_2 or value < -MAX_NUMERIC_12_2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_label} exceeds maximum supported amount ({MAX_NUMERIC_12_2})",
        )


def _is_invoice_number_collision(exc: IntegrityError) -> bool:
    orig = exc.orig
    diag = getattr(orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None)
    if constraint_name == "uq_invoice_store_number":
        return True
    msg = str(orig).lower()
    return (
        "uq_invoice_store_number" in msg
        or "invoices.store_id, invoices.invoice_number" in msg
    )


def _generate_fallback_invoice_number(order_type: str = "sale") -> str:
    prefix = "PUR" if order_type == "purchase" else "INV"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:8].upper()
    return f"{prefix}-{stamp}-{suffix}"


def _reload_invoice_with_relations(db: Session, store_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
    return (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.id == invoice_id, Invoice.store_id == store_id)
        .one()
    )


def _compute_tax_and_total(
    subtotal: Decimal,
    discount: Decimal,
    tax_rate: Decimal,
    is_tax_inclusive: bool,
) -> tuple[Decimal, Decimal]:
    """Compute aggregate bill-level tax amount and total after discount."""
    taxable_base = (subtotal - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if taxable_base <= Decimal("0.00") or tax_rate <= Decimal("0.00"):
        return Decimal("0.00"), max(Decimal("0.00"), taxable_base)

    if is_tax_inclusive:
        pre_tax = (taxable_base / (Decimal("1") + tax_rate / Decimal("100"))).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        tax_amount = (taxable_base - pre_tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return tax_amount, taxable_base

    tax_amount = (taxable_base * tax_rate / Decimal("100")).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    total = (taxable_base + tax_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return tax_amount, total


def _generate_invoice_number(db: Session, store_id: uuid.UUID, order_type: str = "sale") -> str:
    prefix = "PUR" if order_type == "purchase" else "INV"
    count = db.query(Invoice).filter(Invoice.store_id == store_id, Invoice.order_type == order_type).count()
    candidate = f"{prefix}-{count + 1:05d}"
    exists = (
        db.query(Invoice)
        .filter(Invoice.store_id == store_id, Invoice.invoice_number == candidate)
        .first()
    )
    if exists is None:
        return candidate
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:4].upper()
    return f"{prefix}-{stamp}-{suffix}"


def create_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    cashier_user_id: uuid.UUID,
    payload: InvoiceCreateRequest,
    allow_price_override: bool = False,
    allow_purchase_orders: bool = False,
    allow_tax_override: bool = False,
    allow_discount_override: bool = False,
) -> Invoice:
    if not payload.items and not payload.custom_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invoice must contain at least one catalog or custom item",
        )

    if payload.order_type == "purchase" and not allow_purchase_orders:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to create purchase orders (requires product:write)",
        )

    if payload.tax_rate is not None and not allow_tax_override:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers and owners can override tax rates",
        )

    if payload.discount > Decimal("0.00") and not allow_discount_override:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers and owners can apply discounts",
        )

    if not allow_price_override:
        if any(item.unit_price is not None for item in payload.items):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only managers and owners can override catalog item prices",
            )
        if payload.custom_items:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only managers and owners can add custom items to an invoice",
            )

    if payload.party_id is not None:
        party = (
            db.query(Party)
            .filter(Party.id == payload.party_id, Party.store_id == store_id)
            .first()
        )
        if party is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Party not found in this store",
            )

    # Fetch active products and aggregate lines by (product_id, effective_price) so distinct
    # unit_price overrides for the same product are preserved as separate line items.
    requested_product_ids = list(dict.fromkeys(item.product_id for item in payload.items))
    product_map: dict[uuid.UUID, Product] = {}
    if requested_product_ids:
        products = (
            db.query(Product)
            .filter(
                Product.store_id == store_id,
                Product.id.in_(requested_product_ids),
                Product.is_active.is_(True),
            )
            .all()
        )
        product_map = {p.id: p for p in products}

        if len(product_map) != len(requested_product_ids):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more products were not found in this store",
            )

    total_qty_by_product: dict[uuid.UUID, int] = {}
    qty_by_line: dict[tuple[uuid.UUID, Decimal], int] = {}
    for item in payload.items:
        product = product_map[item.product_id]
        total_qty_by_product[item.product_id] = total_qty_by_product.get(item.product_id, 0) + item.qty
        if item.unit_price is not None:
            effective_price = Decimal(str(item.unit_price)).quantize(Decimal("0.01"))
        elif payload.order_type == "purchase" and product.cost_price is not None and product.cost_price > 0:
            effective_price = Decimal(str(product.cost_price)).quantize(Decimal("0.01"))
        else:
            effective_price = Decimal(str(product.unit_price)).quantize(Decimal("0.01"))
        line_key = (item.product_id, effective_price)
        qty_by_line[line_key] = qty_by_line.get(line_key, 0) + item.qty

    if payload.order_type == "sale":
        for product_id, total_qty in total_qty_by_product.items():
            product = product_map[product_id]
            if product.stock_qty < total_qty:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Insufficient stock for '{product.name}' (available: {product.stock_qty}, requested: {total_qty})",
                )
    elif payload.order_type == "purchase":
        for product_id, total_qty in total_qty_by_product.items():
            product = product_map[product_id]
            if product.stock_qty > PG_INT32_MAX - total_qty:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Purchase quantity for '{product.name}' would exceed maximum allowed stock ({PG_INT32_MAX})",
                )

    subtotal = Decimal("0.00")
    invoice_items: list[InvoiceItem] = []

    for (product_id, effective_price), qty in qty_by_line.items():
        product = product_map[product_id]
        line_total = (effective_price * qty).quantize(Decimal("0.01"))
        _validate_numeric_12_2(line_total, "Line total")
        subtotal += line_total
        invoice_items.append(
            InvoiceItem(
                product_id=product.id,
                product_name_snapshot=product.name,
                unit_type_snapshot=product.unit_type,
                cost_price_snapshot=product.cost_price if product.cost_price is not None else Decimal("0.00"),
                qty=qty,
                unit_price=effective_price,
                line_total=line_total,
            )
        )

    custom_items_serialized = []
    for ci in payload.custom_items:
        line_total = (ci.unit_price * ci.qty).quantize(Decimal("0.01"))
        _validate_numeric_12_2(line_total, "Custom item line total")
        subtotal += line_total
        custom_items_serialized.append(
            {
                "name": ci.name.strip(),
                "qty": ci.qty,
                "unit_price": str(ci.unit_price),
                "line_total": str(line_total),
            }
        )

    _validate_numeric_12_2(subtotal, "Invoice subtotal")

    if payload.discount > subtotal:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Discount cannot exceed invoice subtotal",
        )

    store = db.get(Store, store_id)
    if payload.tax_rate is not None:
        effective_tax_rate = payload.tax_rate
    elif payload.order_type == "sale":
        effective_tax_rate = store.tax_rate if store is not None else Decimal("0.00")
    else:
        effective_tax_rate = Decimal("0.00")

    effective_tax_rate = effective_tax_rate.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    effective_is_tax_inclusive = bool(store.is_tax_inclusive) if store is not None else False
    tax_amount, total = _compute_tax_and_total(
        subtotal,
        payload.discount,
        effective_tax_rate,
        effective_is_tax_inclusive,
    )
    _validate_numeric_12_2(tax_amount, "Tax amount")
    _validate_numeric_12_2(total, "Invoice total")

    is_postgres = db.bind is not None and db.bind.dialect.name == "postgresql"
    if is_postgres:
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"inv_num:{store_id}:{payload.order_type}"},
        )

    invoice: Invoice | None = None
    for attempt in range(5):
        invoice_number = (
            _generate_invoice_number(db, store_id, payload.order_type)
            if attempt == 0
            else _generate_fallback_invoice_number(payload.order_type)
        )
        candidate = Invoice(
            store_id=store_id,
            cashier_user_id=cashier_user_id,
            invoice_number=invoice_number,
            customer_name=payload.customer_name.strip() if payload.customer_name else None,
            status="draft",
            order_type=payload.order_type,
            payment_method=payload.payment_method,
            party_id=payload.party_id,
            notes=payload.notes,
            custom_items_json=json.dumps(custom_items_serialized) if custom_items_serialized else None,
            subtotal=subtotal,
            discount=payload.discount,
            tax_rate=effective_tax_rate,
            tax_amount=tax_amount,
            is_tax_inclusive=effective_is_tax_inclusive,
            total=total,
            items=[
                InvoiceItem(
                    product_id=it.product_id,
                    product_name_snapshot=it.product_name_snapshot,
                    unit_type_snapshot=it.unit_type_snapshot,
                    cost_price_snapshot=it.cost_price_snapshot,
                    qty=it.qty,
                    unit_price=it.unit_price,
                    line_total=it.line_total,
                )
                for it in invoice_items
            ],
        )
        try:
            with db.begin_nested():
                db.add(candidate)
                db.flush()
            invoice = candidate
            break
        except IntegrityError as exc:
            if _is_invoice_number_collision(exc) and attempt < 4:
                continue
            raise

    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not allocate a unique invoice number; please retry",
        )

    db.commit()
    return _reload_invoice_with_relations(db, store_id, invoice.id)


def finalize_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    invoice_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_name: str | None = None,
    commit: bool = True,
) -> Invoice:
    # Lock the invoice row without joinedload so PostgreSQL FOR UPDATE never fails on outer joins.
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.store_id == store_id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    # Idempotency guard: finalizing an already-paid invoice never deducts stock twice
    if invoice.status == "paid":
        return _reload_invoice_with_relations(db, store_id, invoice.id)

    if invoice.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cancelled invoice cannot be finalized")

    if invoice.status == "refunded":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Refunded invoice cannot be finalized")

    if invoice.status not in {"draft", "pending", "pending_payment"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice in status '{invoice.status}' cannot be finalized",
        )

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

    is_postgres = db.bind is not None and db.bind.dialect.name == "postgresql"
    items = (
        db.query(InvoiceItem)
        .filter(InvoiceItem.invoice_id == invoice.id, InvoiceItem.store_id == store_id)
        .all()
    )
    sorted_items = sorted(items, key=lambda i: str(i.product_id))

    # Atomic stock adjustment per item (safe against concurrent checkouts on both Postgres & SQLite)
    try:
        if is_postgres:
            db.flush()
            try:
                db.execute(
                    text("SELECT public.finalize_verified_invoice(:store_id, :invoice_id)"),
                    {"store_id": store_id, "invoice_id": invoice.id},
                )
            except DBAPIError as exc:
                sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
                if sqlstate == "42501":
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Access denied for invoice finalization",
                    ) from exc
                if sqlstate == "P0002":
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Invoice or product not found",
                    ) from exc
                if sqlstate == "P0003":
                    raise HTTPException(
                        status_code=status.HTTP_402_PAYMENT_REQUIRED,
                        detail="Payment must be verified by the server before finalizing stock",
                    ) from exc
                if sqlstate == "P0004":
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Insufficient stock during checkout",
                    ) from exc
                if sqlstate == "P0001":
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Invoice cannot be finalized in its current status",
                    ) from exc
                if sqlstate == "P0005":
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Resulting cash account balance exceeds maximum allowed precision",
                    ) from exc
                if sqlstate in {"P0006", "22003"}:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Purchase quantity would exceed maximum allowed stock quantity",
                    ) from exc
                raise

            db.expire(invoice, ["status", "payment_method", "finalized_at", "updated_at"])
            notified_product_ids: set[uuid.UUID] = set()
            for item in sorted_items:
                if invoice.order_type != "purchase" and item.product_id not in notified_product_ids:
                    updated_product = db.get(Product, item.product_id)
                    if updated_product is not None:
                        db.expire(updated_product, ["stock_qty"])
                        if updated_product.stock_qty <= updated_product.low_stock_threshold:
                            notified_product_ids.add(item.product_id)
                            create_notification(
                                db,
                                store_id=store_id,
                                category="stock",
                                title="Low Stock Alert" if updated_product.stock_qty > 0 else "Out of Stock Alert",
                                message=f"{updated_product.name} is at {updated_product.stock_qty} {updated_product.unit_type}.",
                            )
        else:
            if invoice.order_type not in {"sale", "purchase"}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Unsupported invoice order_type '{invoice.order_type}'",
                )
            low_stock_candidates: set[uuid.UUID] = set()
            for item in sorted_items:
                if invoice.order_type == "purchase":
                    new_balance = increment_product_stock(
                        db,
                        store_id=store_id,
                        product_id=item.product_id,
                        qty=item.qty,
                        product_name=item.product_name_snapshot,
                    )
                    db.add(
                        StockMovement(
                            store_id=store_id,
                            product_id=item.product_id,
                            actor_user_id=actor_user_id,
                            movement_type="restock",
                            delta_qty=item.qty,
                            balance_after=new_balance,
                            reference_type="invoice",
                            reference_id=invoice.id,
                            note=f"Purchase {invoice.invoice_number}",
                        )
                    )
                else:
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
                    db.expire(updated_product, ["stock_qty"])
                    db.add(
                        StockMovement(
                            store_id=store_id,
                            product_id=item.product_id,
                            actor_user_id=actor_user_id,
                            movement_type="sale",
                            delta_qty=-item.qty,
                            balance_after=updated_product.stock_qty,
                            reference_type="invoice",
                            reference_id=invoice.id,
                            note=f"Sale {invoice.invoice_number}",
                        )
                    )
                    low_stock_candidates.add(item.product_id)

            for pid in sorted(low_stock_candidates, key=str):
                updated_product = db.get(Product, pid)
                if updated_product is not None:
                    db.expire(updated_product, ["stock_qty"])
                    if updated_product.stock_qty <= updated_product.low_stock_threshold:
                        create_notification(
                            db,
                            store_id=store_id,
                            category="stock",
                            title="Low Stock Alert" if updated_product.stock_qty > 0 else "Out of Stock Alert",
                            message=f"{updated_product.name} is at {updated_product.stock_qty} {updated_product.unit_type}.",
                        )

            normalized_method = normalize_payment_method(verified_payment.payment_method)
            invoice.payment_method = normalized_method
            if normalized_method == "cash":
                cash_delta = invoice.total if invoice.order_type == "sale" else -invoice.total
                _adjust_cash_account_sqlite(db, store_id, cash_delta)
            invoice.status = "paid"
            invoice.finalized_at = datetime.now(timezone.utc)

        create_notification(
            db,
            store_id=store_id,
            category="transaction",
            title=f"{'Purchase' if invoice.order_type == 'purchase' else 'Sale'} Completed",
            message=f"{invoice.invoice_number} finalized for {invoice.total}.",
        )
        log_audit(
            db,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_name=resolve_actor_name(db, actor_user_id, actor_name),
            action=f"invoice.finalize.{invoice.order_type}",
            entity_type="invoice",
            entity_id=str(invoice.id),
            summary=f"Finalized {invoice.invoice_number} ({invoice.total})",
        )
        if commit:
            db.commit()
        else:
            db.flush()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to finalize invoice atomically",
        ) from exc

    return _reload_invoice_with_relations(db, store_id, invoice.id)



def update_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    invoice_id: uuid.UUID,
    payload: InvoiceUpdateRequest,
    actor_user_id: uuid.UUID,
    actor_name: str | None = None,
) -> Invoice:
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.store_id == store_id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    if invoice.status in {"cancelled", "refunded"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot edit a voided or returned order")

    if "discount" in payload.model_fields_set and payload.discount is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Discount cannot be null")

    if payload.discount is not None:
        if invoice.status in {"paid", "pending", "pending_payment"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot modify financial fields on a paid or pending-payment invoice",
            )
        if payload.discount > invoice.subtotal:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Discount cannot exceed subtotal")
        tax_amount, total = _compute_tax_and_total(
            invoice.subtotal,
            payload.discount,
            invoice.tax_rate,
            invoice.is_tax_inclusive,
        )
        _validate_numeric_12_2(tax_amount, "Tax amount")
        _validate_numeric_12_2(total, "Invoice total")
        invoice.discount = payload.discount
        invoice.tax_amount = tax_amount
        invoice.total = total

    if "customer_name" in payload.model_fields_set:
        invoice.customer_name = (
            payload.customer_name.strip() or None
            if payload.customer_name is not None
            else None
        )
    if "notes" in payload.model_fields_set:
        invoice.notes = (
            payload.notes.strip() or None
            if payload.notes is not None
            else None
        )

    log_audit(
        db,
        store_id=store_id,
        actor_user_id=actor_user_id,
        actor_name=resolve_actor_name(db, actor_user_id, actor_name),
        action="invoice.edit",
        entity_type="invoice",
        entity_id=str(invoice.id),
        summary=f"Edited order {invoice.invoice_number}",
    )
    db.commit()
    return _reload_invoice_with_relations(db, store_id, invoice.id)


def void_or_return_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    invoice_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_name: str | None = None,
    target_status: str,
    reason: str | None = None,
) -> Invoice:
    if target_status not in {"cancelled", "refunded"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported target status '{target_status}'",
        )

    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.store_id == store_id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    if invoice.status == target_status:
        return _reload_invoice_with_relations(db, store_id, invoice.id)

    if invoice.status in {"cancelled", "refunded"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition invoice from '{invoice.status}' to '{target_status}'",
        )
    if target_status == "refunded" and invoice.status != "paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only paid invoices can be returned/refunded",
        )

    was_paid = invoice.status == "paid"
    is_postgres = db.bind is not None and db.bind.dialect.name == "postgresql"
    try:
        if was_paid:
            if is_postgres:
                try:
                    db.execute(
                        text("SELECT public.reverse_invoice_cash_account(:store_id, :invoice_id)"),
                        {"store_id": store_id, "invoice_id": invoice.id},
                    )
                except DBAPIError as exc:
                    sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
                    if sqlstate == "42501":
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="Access denied for cash account reversal",
                        ) from exc
                    if sqlstate == "P0005":
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Resulting cash account balance exceeds maximum allowed precision",
                        ) from exc
                    raise
            else:
                verified_payment = (
                    db.query(Payment)
                    .filter(
                        Payment.invoice_id == invoice.id,
                        Payment.store_id == store_id,
                        Payment.status == "verified",
                    )
                    .order_by(Payment.verified_at.desc(), Payment.created_at.desc())
                    .first()
                )
                effective_method = normalize_payment_method(
                    verified_payment.payment_method if verified_payment is not None else invoice.payment_method
                )
                if effective_method == "cash":
                    reversal_delta = -invoice.total if invoice.order_type == "sale" else invoice.total
                    _adjust_cash_account_sqlite(db, store_id, reversal_delta)

            if is_postgres:
                try:
                    db.execute(
                        text("SELECT public.reverse_invoice_payments(:store_id, :invoice_id)"),
                        {"store_id": store_id, "invoice_id": invoice.id},
                    )
                except DBAPIError as exc:
                    sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
                    if sqlstate == "42501":
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="Access denied for payment reversal",
                        ) from exc
                    if sqlstate == "P0002":
                        raise HTTPException(
                            status_code=status.HTTP_404_NOT_FOUND,
                            detail="Invoice not found",
                        ) from exc
                    raise
            else:
                paid_payments = (
                    db.query(Payment)
                    .filter(Payment.invoice_id == invoice.id, Payment.store_id == store_id)
                    .with_for_update()
                    .all()
                )
                for payment in paid_payments:
                    if payment.status == "verified":
                        payment.status = "refunded"
                    elif payment.status in {"pending", "initiated"}:
                        payment.status = "failed"

            items = (
                db.query(InvoiceItem)
                .filter(InvoiceItem.invoice_id == invoice.id, InvoiceItem.store_id == store_id)
                .all()
            )
            for item in sorted(items, key=lambda i: str(i.product_id)):
                if invoice.order_type == "purchase":
                    delta = -item.qty
                    result = db.execute(
                        update(Product)
                        .where(
                            Product.id == item.product_id,
                            Product.store_id == store_id,
                            Product.stock_qty >= item.qty,
                        )
                        .values(stock_qty=Product.stock_qty - item.qty)
                    )
                    if result.rowcount != 1:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Insufficient stock to reverse purchase for '{item.product_name_snapshot}'",
                        )
                    updated_product = db.get(Product, item.product_id)
                    assert updated_product is not None
                    db.expire(updated_product, ["stock_qty"])
                    new_balance = updated_product.stock_qty
                else:
                    delta = item.qty
                    new_balance = increment_product_stock(
                        db,
                        store_id=store_id,
                        product_id=item.product_id,
                        qty=item.qty,
                        product_name=item.product_name_snapshot,
                    )

                db.add(
                    StockMovement(
                        store_id=store_id,
                        product_id=item.product_id,
                        actor_user_id=actor_user_id,
                        movement_type="return" if target_status == "refunded" else "adjustment",
                        delta_qty=delta,
                        balance_after=new_balance,
                        reference_type="invoice",
                        reference_id=invoice.id,
                        note=f"{target_status.title()} {invoice.invoice_number}: {reason or ''}".strip(),
                    )
                )
        else:
            payments = (
                db.query(Payment)
                .filter(Payment.invoice_id == invoice.id, Payment.store_id == store_id)
                .with_for_update()
                .all()
            )
            if any(p.status == "verified" for p in payments):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot void an unpaid invoice with a verified payment",
                )
            for payment in payments:
                if payment.status in {"pending", "initiated"}:
                    payment.status = "failed"
                    payment.raw_response = json.dumps({"reason": "order_voided"})

        invoice.status = target_status
        if reason:
            invoice.return_reason = reason
        log_audit(
            db,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_name=resolve_actor_name(db, actor_user_id, actor_name),
            action=f"invoice.{target_status}",
            entity_type="invoice",
            entity_id=str(invoice.id),
            summary=f"{target_status.title()} {invoice.invoice_number}" + (f" ({reason})" if reason else ""),
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update invoice status atomically",
        ) from exc

    return _reload_invoice_with_relations(db, store_id, invoice.id)


def cancel_draft_invoice(
    db: Session,
    *,
    store_id: uuid.UUID,
    invoice_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_name: str | None = None,
) -> Invoice:
    """Cancel an unpaid draft/pending invoice created by the same cashier during checkout."""
    # Lock the invoice row before checking status/payments to serialize against concurrent verify_payment.
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.store_id == store_id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    if invoice.cashier_user_id != actor_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the cashier who created this draft can cancel it",
        )
    if invoice.status != "cancelled":
        if invoice.status not in {"draft", "pending", "pending_payment"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only unpaid draft or pending invoices can be cancelled during checkout",
            )
        payments = (
            db.query(Payment)
            .filter(Payment.invoice_id == invoice.id, Payment.store_id == store_id)
            .with_for_update()
            .all()
        )
        if any(p.status == "verified" for p in payments):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot cancel an invoice with a verified payment",
            )
        for payment in payments:
            if payment.status in {"pending", "initiated"}:
                payment.status = "failed"
                payment.raw_response = json.dumps({"reason": "draft_cancelled"})

        invoice.status = "cancelled"
        invoice.return_reason = "Checkout draft cancelled"
        log_audit(
            db,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_name=resolve_actor_name(db, actor_user_id, actor_name),
            action="invoice.cancelled",
            entity_type="invoice",
            entity_id=str(invoice.id),
            summary=f"Cancelled draft {invoice.invoice_number}",
        )
        db.commit()

    return (
        db.query(Invoice)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
        .filter(Invoice.id == invoice.id, Invoice.store_id == store_id)
        .one()
    )