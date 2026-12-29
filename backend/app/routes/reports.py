import csv
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.accounting import FinancialEntry
from app.models.invoice import Invoice
from app.models.product import Product
from app.models.restock import RestockBatch

router = APIRouter(prefix="/stores/{store_id}/reports", tags=["Store Reports"])


class StoreSummaryOut(BaseModel):
    store_name: str
    currency_code: str
    total_products: int
    low_stock_count: int
    paid_invoices_count: int
    total_revenue: Decimal
    pending_restock_batches: int


@router.get("/summary", response_model=StoreSummaryOut)
def get_store_summary(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    total_products = (
        db.query(func.count(Product.id))
        .filter(Product.store_id == ctx.store.id, Product.is_active.is_(True))
        .scalar()
        or 0
    )
    low_stock_count = (
        db.query(func.count(Product.id))
        .filter(
            Product.store_id == ctx.store.id,
            Product.is_active.is_(True),
            Product.stock_qty <= Product.low_stock_threshold,
        )
        .scalar()
        or 0
    )
    paid_invoices_count = (
        db.query(func.count(Invoice.id))
        .filter(
            Invoice.store_id == ctx.store.id,
            Invoice.status == "paid",
            Invoice.order_type == "sale",
        )
        .scalar()
        or 0
    )
    total_revenue = (
        db.query(func.coalesce(func.sum(Invoice.total), 0))
        .filter(
            Invoice.store_id == ctx.store.id,
            Invoice.status == "paid",
            Invoice.order_type == "sale",
        )
        .scalar()
        or Decimal("0.00")
    )
    pending_restock_batches = (
        db.query(func.count(RestockBatch.id))
        .filter(
            RestockBatch.store_id == ctx.store.id,
            RestockBatch.status.in_(["pending_review", "partially_approved"]),
        )
        .scalar()
        or 0
    )
    return StoreSummaryOut(
        store_name=ctx.store.name,
        currency_code=ctx.store.currency_code,
        total_products=total_products,
        low_stock_count=low_stock_count,
        paid_invoices_count=paid_invoices_count,
        total_revenue=Decimal(str(total_revenue)).quantize(Decimal("0.01")),
        pending_restock_batches=pending_restock_batches,
    )


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _parse_iso_datetime(raw: str, *, end_of_day: bool = False) -> datetime:
    value = raw.strip()
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid date format. Expected ISO date (YYYY-MM-DD).",
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    if end_of_day and "T" not in value and " " not in value:
        dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    return dt


def _resolve_range(
    period: Literal["daily", "weekly", "monthly", "yearly", "custom"],
    start_date: str | None,
    end_date: str | None,
) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    if period == "custom":
        start_clean = start_date.strip() if start_date else ""
        end_clean = end_date.strip() if end_date else ""
        if not start_clean or not end_clean:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Both start_date and end_date are required for custom period.",
            )
        s = _parse_iso_datetime(start_clean)
        e = _parse_iso_datetime(end_clean, end_of_day=True)
        if s > e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="start_date must be on or before end_date.",
            )
        end_of_today = now.replace(hour=23, minute=59, second=59, microsecond=999999)
        if s > end_of_today:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="start_date cannot be in the future.",
            )
        e = min(e, end_of_today)
        return s, e
    if period == "daily":
        return now.replace(hour=0, minute=0, second=0, microsecond=0), now
    if period == "weekly":
        return now - timedelta(days=7), now
    if period == "yearly":
        return now - timedelta(days=365), now
    return now - timedelta(days=30), now


@router.get("/analytics")
def get_analytics_report(
    period: Literal["daily", "weekly", "monthly", "yearly", "custom"] = Query(default="monthly"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_range(period, start_date, end_date)
    invoices = (
        db.query(Invoice)
        .options(joinedload(Invoice.items))
        .filter(
            Invoice.store_id == ctx.store.id,
            Invoice.created_at >= start_dt,
            Invoice.created_at <= end_dt,
        )
        .order_by(Invoice.created_at.asc())
        .all()
    )

    all_products = db.query(Product).filter(Product.store_id == ctx.store.id).all()
    products = [p for p in all_products if p.is_active]
    product_cost_map = {
        p.id: (p.cost_price if p.cost_price is not None else Decimal("0.00")) for p in all_products
    }

    paid_sales = [i for i in invoices if i.status == "paid" and i.order_type == "sale"]
    paid_purchases = [i for i in invoices if i.status == "paid" and i.order_type == "purchase"]

    total_sales = sum((Decimal(str(i.total)) for i in paid_sales), Decimal("0.00"))
    total_tax = sum((Decimal(str(i.tax_amount)) for i in paid_sales), Decimal("0.00"))
    net_sales_ex_tax = sum((Decimal(str(i.total)) - Decimal(str(i.tax_amount)) for i in paid_sales), Decimal("0.00"))
    total_purchases = sum((Decimal(str(i.total)) for i in paid_purchases), Decimal("0.00"))
    total_discounts = sum((Decimal(str(i.discount)) for i in paid_sales), Decimal("0.00"))

    cogs = Decimal("0.00")
    for inv in paid_sales:
        for it in inv.items:
            unit_cost = product_cost_map.get(it.product_id) or Decimal("0.00")
            cogs += Decimal(str(unit_cost)) * it.qty

    entries = (
        db.query(FinancialEntry)
        .filter(
            FinancialEntry.store_id == ctx.store.id,
            FinancialEntry.entry_date >= start_dt,
            FinancialEntry.entry_date <= end_dt,
        )
        .all()
    )
    other_income = sum((Decimal(str(e.amount)) for e in entries if e.entry_type == "income"), Decimal("0.00"))
    operating_expenses = sum((Decimal(str(e.amount)) for e in entries if e.entry_type == "expense"), Decimal("0.00"))

    gross_profit = net_sales_ex_tax - cogs
    net_profit = gross_profit + other_income - operating_expenses

    # Daily trend buckets
    trend_map: dict[str, dict[str, object]] = {}
    for inv in paid_sales:
        day_key = inv.created_at.strftime("%Y-%m-%d")
        bucket = trend_map.setdefault(day_key, {"date": day_key, "sales": Decimal("0.00"), "orders": 0})
        bucket["sales"] = bucket["sales"] + Decimal(str(inv.total))  # type: ignore[operator]
        bucket["orders"] = int(bucket["orders"]) + 1  # type: ignore[arg-type]

    # Payment breakdown
    payment_breakdown: dict[str, Decimal] = {}
    for inv in paid_sales:
        method = inv.payment_method or "cash"
        payment_breakdown[method] = payment_breakdown.get(method, Decimal("0.00")) + Decimal(str(inv.total))

    low_stock_items = [
        {"id": str(p.id), "name": p.name, "stock_qty": p.stock_qty, "low_stock_threshold": p.low_stock_threshold}
        for p in products
        if p.stock_qty <= p.low_stock_threshold
    ]
    out_of_stock_items = [p for p in low_stock_items if p["stock_qty"] == 0]
    inventory_value = sum(
        (Decimal(str(p.cost_price or Decimal("0.00"))) * p.stock_qty for p in products),
        Decimal("0.00"),
    )

    avg_order_value = (total_sales / len(paid_sales)) if paid_sales else Decimal("0.00")

    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "currency_code": ctx.store.currency_code,
        "kpis": {
            "total_sales": _money(total_sales),
            "total_tax": _money(total_tax),
            "total_purchases": _money(total_purchases),
            "total_orders": len(invoices),
            "paid_orders": len(paid_sales),
            "cancelled_orders": len([i for i in invoices if i.status == "cancelled"]),
            "returned_orders": len([i for i in invoices if i.status == "refunded"]),
            "total_discounts": _money(total_discounts),
            "average_order_value": _money(avg_order_value),
            "inventory_value": _money(inventory_value),
            "low_stock_count": len(low_stock_items),
            "out_of_stock_count": len(out_of_stock_items),
        },
        "profit_breakdown": {
            "gross_sales": _money(total_sales),
            "total_tax": _money(total_tax),
            "net_sales_ex_tax": _money(net_sales_ex_tax),
            "cogs": _money(cogs),
            "gross_profit": _money(gross_profit),
            "other_income": _money(other_income),
            "operating_expenses": _money(operating_expenses),
            "net_profit": _money(net_profit),
        },
        "trends": [
            {"date": b["date"], "sales": _money(b["sales"]), "orders": b["orders"]}  # type: ignore[arg-type]
            for b in trend_map.values()
        ],
        "payment_breakdown": [{"method": k, "amount": _money(v)} for k, v in payment_breakdown.items()],
        "low_stock_items": low_stock_items,
        "recent_orders": [
            {
                "id": str(i.id),
                "invoice_number": i.invoice_number,
                "order_type": i.order_type,
                "customer_name": i.customer_name or "Walk-in",
                "status": i.status,
                "payment_method": i.payment_method,
                "tax_rate": _money(Decimal(str(i.tax_rate))),
                "tax_amount": _money(Decimal(str(i.tax_amount))),
                "total": _money(Decimal(str(i.total))),
                "created_at": i.created_at.isoformat(),
            }
            for i in reversed(invoices[-25:])
        ],
    }


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: str | None) -> str:
    if not value:
        return ""
    stripped = value.lstrip(" \t\r\n")
    if value.startswith(_CSV_FORMULA_PREFIXES) or stripped.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


@router.get("/export/csv")
def export_report_csv(
    period: Literal["daily", "weekly", "monthly", "yearly", "custom"] = Query(default="monthly"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_range(period, start_date, end_date)
    invoices = (
        db.query(Invoice)
        .filter(Invoice.store_id == ctx.store.id, Invoice.created_at >= start_dt, Invoice.created_at <= end_dt)
        .order_by(Invoice.created_at.desc())
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Invoice Number", "Type", "Customer", "Status", "Payment Method", "Subtotal", "Discount", "Tax Rate (%)", "Tax Amount", "Total", "Created At"])
    for inv in invoices:
        writer.writerow([
            _csv_safe(inv.invoice_number),
            _csv_safe(inv.order_type),
            _csv_safe(inv.customer_name or "Walk-in"),
            _csv_safe(inv.status),
            _csv_safe(inv.payment_method),
            _csv_safe(str(inv.subtotal)),
            _csv_safe(str(inv.discount)),
            _csv_safe(str(inv.tax_rate)),
            _csv_safe(str(inv.tax_amount)),
            _csv_safe(str(inv.total)),
            _csv_safe(inv.created_at.isoformat()),
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="pasaley-report-{period}.csv"'},
    )
