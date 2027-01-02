"""Shared SQL-aggregated reporting, profit-and-loss, timezone, and payment helpers."""

import uuid
from datetime import datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, case, func, literal
from sqlalchemy.orm import Session

from app.models.accounting import FinancialEntry
from app.models.invoice import Invoice
from app.models.item import InvoiceItem
from app.models.payment import Payment
from app.models.product import Product

_NEPAL_FALLBACK_TZ = timezone(timedelta(hours=5, minutes=45))


def normalize_payment_method(raw: str | None) -> str:
    """Normalize payment provider / method strings across invoices and payments."""
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return "cash"
    if cleaned in {"khalti_test", "khalti"}:
        return "khalti"
    return cleaned


def resolve_store_timezone(tz_name: str | None) -> tzinfo:
    """Resolve an IANA timezone name with safe Asia/Kathmandu fallback."""
    cleaned = (tz_name or "").strip() or "Asia/Kathmandu"
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        if cleaned == "Asia/Kathmandu":
            return _NEPAL_FALLBACK_TZ
        return timezone.utc


def _effective_payment_method_expr():
    """SQL expression preferring the latest verified Payment.payment_method over Invoice.payment_method."""
    verified_method_sq = (
        Payment.__table__.select()
        .with_only_columns(Payment.payment_method)
        .where(
            Payment.invoice_id == Invoice.id,
            Payment.store_id == Invoice.store_id,
            Payment.status == "verified",
        )
        .order_by(Payment.verified_at.desc().nulls_last(), Payment.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    raw_method = func.lower(
        func.trim(
            func.coalesce(verified_method_sq, Invoice.payment_method, literal("cash"))
        )
    )
    return case(
        (raw_method.in_(["khalti_test", "khalti"]), literal("khalti")),
        (raw_method == "", literal("cash")),
        else_=raw_method,
    )


def _to_decimal(value: object) -> Decimal:
    if value is None:
        return Decimal("0.00")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def compute_profit_summary(
    db: Session,
    store_id: uuid.UUID,
    start_dt: datetime | None = None,
    end_dt: datetime | None = None,
) -> dict[str, object]:
    """Compute reconciled accrual P&L metrics using SQL aggregations.

    Shared by both /reports/analytics and /accounting/statement so net_profit,
    COGS, ex-tax sales, and ex-tax purchases never diverge.
    """
    inv_filters = [Invoice.store_id == store_id]
    if start_dt is not None:
        inv_filters.append(Invoice.created_at >= start_dt)
    if end_dt is not None:
        inv_filters.append(Invoice.created_at <= end_dt)

    is_paid_sale = and_(Invoice.status == "paid", Invoice.order_type == "sale")
    is_paid_purchase = and_(Invoice.status == "paid", Invoice.order_type == "purchase")

    inv_row = (
        db.query(
            func.coalesce(func.sum(case((is_paid_sale, Invoice.total), else_=0)), 0).label("gross_sales"),
            func.coalesce(func.sum(case((is_paid_sale, Invoice.tax_amount), else_=0)), 0).label("sales_tax"),
            func.coalesce(
                func.sum(case((is_paid_sale, Invoice.total - Invoice.tax_amount), else_=0)),
                0,
            ).label("net_sales_ex_tax"),
            func.coalesce(func.sum(case((is_paid_sale, Invoice.discount), else_=0)), 0).label("total_discounts"),
            func.coalesce(func.sum(case((is_paid_purchase, Invoice.total), else_=0)), 0).label("pos_purchases_gross"),
            func.coalesce(
                func.sum(case((is_paid_purchase, Invoice.tax_amount), else_=0)),
                0,
            ).label("purchase_tax_paid"),
            func.coalesce(
                func.sum(case((is_paid_purchase, Invoice.total - Invoice.tax_amount), else_=0)),
                0,
            ).label("pos_purchases_net"),
            func.count(Invoice.id).label("total_orders"),
            func.coalesce(func.sum(case((is_paid_sale, 1), else_=0)), 0).label("paid_orders"),
            func.coalesce(func.sum(case((Invoice.status == "cancelled", 1), else_=0)), 0).label("cancelled_orders"),
            func.coalesce(func.sum(case((Invoice.status == "refunded", 1), else_=0)), 0).label("returned_orders"),
        )
        .filter(*inv_filters)
        .one()
    )

    unit_cost_expr = func.coalesce(InvoiceItem.cost_price_snapshot, Product.cost_price, 0)
    cogs_raw = (
        db.query(func.coalesce(func.sum(unit_cost_expr * InvoiceItem.qty), 0))
        .select_from(InvoiceItem)
        .join(
            Invoice,
            and_(
                Invoice.id == InvoiceItem.invoice_id,
                Invoice.store_id == InvoiceItem.store_id,
            ),
        )
        .outerjoin(
            Product,
            and_(
                Product.id == InvoiceItem.product_id,
                Product.store_id == InvoiceItem.store_id,
            ),
        )
        .filter(*inv_filters, Invoice.status == "paid", Invoice.order_type == "sale")
        .scalar()
    )

    entry_filters = [FinancialEntry.store_id == store_id]
    if start_dt is not None:
        entry_filters.append(FinancialEntry.entry_date >= start_dt)
    if end_dt is not None:
        entry_filters.append(FinancialEntry.entry_date <= end_dt)

    entry_rows = (
        db.query(
            FinancialEntry.entry_type,
            func.coalesce(func.sum(FinancialEntry.amount), 0),
        )
        .filter(*entry_filters)
        .group_by(FinancialEntry.entry_type)
        .all()
    )
    entry_totals = {etype: _to_decimal(total) for etype, total in entry_rows}

    gross_sales = _to_decimal(inv_row.gross_sales)
    sales_tax = _to_decimal(inv_row.sales_tax)
    net_sales_ex_tax = _to_decimal(inv_row.net_sales_ex_tax)
    total_discounts = _to_decimal(inv_row.total_discounts)
    pos_purchases_gross = _to_decimal(inv_row.pos_purchases_gross)
    purchase_tax_paid = _to_decimal(inv_row.purchase_tax_paid)
    pos_purchases_net = _to_decimal(inv_row.pos_purchases_net)
    cogs = _to_decimal(cogs_raw)
    other_income = entry_totals.get("income", Decimal("0.00"))
    operating_expenses = entry_totals.get("expense", Decimal("0.00"))

    gross_profit = net_sales_ex_tax - cogs
    net_profit = gross_profit + other_income - operating_expenses

    return {
        "gross_sales": gross_sales,
        "sales_tax": sales_tax,
        "net_sales_ex_tax": net_sales_ex_tax,
        "total_discounts": total_discounts,
        "pos_purchases_gross": pos_purchases_gross,
        "purchase_tax_paid": purchase_tax_paid,
        "pos_purchases_net": pos_purchases_net,
        "cogs": cogs,
        "gross_profit": gross_profit,
        "other_income": other_income,
        "operating_expenses": operating_expenses,
        "net_profit": net_profit,
        "total_orders": int(inv_row.total_orders or 0),
        "paid_orders": int(inv_row.paid_orders or 0),
        "cancelled_orders": int(inv_row.cancelled_orders or 0),
        "returned_orders": int(inv_row.returned_orders or 0),
    }


def compute_payment_breakdown(
    db: Session,
    store_id: uuid.UUID,
    start_dt: datetime,
    end_dt: datetime,
) -> list[tuple[str, Decimal]]:
    method_expr = _effective_payment_method_expr().label("method")
    rows = (
        db.query(
            method_expr,
            func.coalesce(func.sum(Invoice.total), 0).label("amount"),
        )
        .filter(
            Invoice.store_id == store_id,
            Invoice.status == "paid",
            Invoice.order_type == "sale",
            Invoice.created_at >= start_dt,
            Invoice.created_at <= end_dt,
        )
        .group_by(method_expr)
        .order_by(method_expr.asc())
        .all()
    )
    return [(str(method), _to_decimal(amount)) for method, amount in rows]


def compute_daily_trends(
    db: Session,
    store_id: uuid.UUID,
    start_dt: datetime,
    end_dt: datetime,
    tz_name: str | None,
) -> list[dict[str, object]]:
    store_tz = resolve_store_timezone(tz_name)
    rows = (
        db.query(Invoice.created_at, Invoice.total)
        .filter(
            Invoice.store_id == store_id,
            Invoice.status == "paid",
            Invoice.order_type == "sale",
            Invoice.created_at >= start_dt,
            Invoice.created_at <= end_dt,
        )
        .order_by(Invoice.created_at.asc())
        .all()
    )
    trend_map: dict[str, dict[str, object]] = {}
    for created_at, total in rows:
        dt = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
        day_key = dt.astimezone(store_tz).strftime("%Y-%m-%d")
        bucket = trend_map.setdefault(day_key, {"date": day_key, "sales": Decimal("0.00"), "orders": 0})
        bucket["sales"] = bucket["sales"] + _to_decimal(total)  # type: ignore[operator]
        bucket["orders"] = int(bucket["orders"]) + 1  # type: ignore[arg-type]
    return list(trend_map.values())


def compute_inventory_metrics(
    db: Session,
    store_id: uuid.UUID,
) -> tuple[Decimal, list[dict[str, object]], int]:
    inventory_value_raw = (
        db.query(
            func.coalesce(
                func.sum(func.coalesce(Product.cost_price, 0) * Product.stock_qty),
                0,
            )
        )
        .filter(Product.store_id == store_id, Product.is_active.is_(True))
        .scalar()
    )
    low_stock_rows = (
        db.query(Product.id, Product.name, Product.stock_qty, Product.low_stock_threshold)
        .filter(
            Product.store_id == store_id,
            Product.is_active.is_(True),
            Product.stock_qty <= Product.low_stock_threshold,
        )
        .order_by(Product.stock_qty.asc(), Product.name.asc())
        .all()
    )
    low_stock_items = [
        {
            "id": str(row.id),
            "name": row.name,
            "stock_qty": int(row.stock_qty),
            "low_stock_threshold": int(row.low_stock_threshold),
        }
        for row in low_stock_rows
    ]
    out_of_stock_count = sum(1 for item in low_stock_items if item["stock_qty"] == 0)
    return _to_decimal(inventory_value_raw), low_stock_items, out_of_stock_count


def fetch_recent_orders(
    db: Session,
    store_id: uuid.UUID,
    start_dt: datetime,
    end_dt: datetime,
    limit: int = 25,
) -> list[dict[str, object]]:
    method_expr = _effective_payment_method_expr().label("effective_method")
    rows = (
        db.query(
            Invoice.id,
            Invoice.invoice_number,
            Invoice.order_type,
            Invoice.customer_name,
            Invoice.status,
            method_expr,
            Invoice.tax_rate,
            Invoice.tax_amount,
            Invoice.total,
            Invoice.created_at,
        )
        .filter(
            Invoice.store_id == store_id,
            Invoice.created_at >= start_dt,
            Invoice.created_at <= end_dt,
        )
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": str(r.id),
            "invoice_number": r.invoice_number,
            "order_type": r.order_type,
            "customer_name": r.customer_name or "Walk-in",
            "status": r.status,
            "payment_method": str(r.effective_method),
            "tax_rate": _to_decimal(r.tax_rate),
            "tax_amount": _to_decimal(r.tax_amount),
            "total": _to_decimal(r.total),
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def fetch_export_invoices_with_method(
    db: Session,
    store_id: uuid.UUID,
    start_dt: datetime,
    end_dt: datetime,
):
    method_expr = _effective_payment_method_expr().label("effective_method")
    return (
        db.query(Invoice, method_expr)
        .filter(
            Invoice.store_id == store_id,
            Invoice.created_at >= start_dt,
            Invoice.created_at <= end_dt,
        )
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .all()
    )
