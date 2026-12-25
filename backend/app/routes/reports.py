import csv
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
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
        if bool(start_date) != bool(end_date):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Both start_date and end_date are required for custom period.",
            )
        if start_date and end_date:
            s = _parse_iso_datetime(start_date)
            e = _parse_iso_datetime(end_date, end_of_day=True)
            if s > e:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="start_date must be on or before end_date.",
                )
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

    total_sales = sum((float(i.total) for i in paid_sales), 0.0)
    total_tax = sum((float(i.tax_amount) for i in paid_sales), 0.0)
    net_sales_ex_tax = sum((float(i.total - i.tax_amount) for i in paid_sales), 0.0)
    total_purchases = sum((float(i.total) for i in paid_purchases), 0.0)
    total_discounts = sum((float(i.discount) for i in paid_sales), 0.0)

    cogs = 0.0
    for inv in paid_sales:
        for it in inv.items:
            cogs += float(product_cost_map.get(it.product_id) or Decimal("0.00")) * it.qty

    entries = (
        db.query(FinancialEntry)
        .filter(
            FinancialEntry.store_id == ctx.store.id,
            FinancialEntry.entry_date >= start_dt,
            FinancialEntry.entry_date <= end_dt,
        )
        .all()
    )
    other_income = sum((float(e.amount) for e in entries if e.entry_type == "income"), 0.0)
    operating_expenses = sum((float(e.amount) for e in entries if e.entry_type == "expense"), 0.0)

    gross_profit = net_sales_ex_tax - cogs
    net_profit = gross_profit + other_income - operating_expenses

    # Daily trend buckets
    trend_map: dict[str, dict[str, float]] = {}
    for inv in paid_sales:
        day_key = inv.created_at.strftime("%Y-%m-%d")
        bucket = trend_map.setdefault(day_key, {"date": day_key, "sales": 0.0, "orders": 0})
        bucket["sales"] += float(inv.total)
        bucket["orders"] += 1

    # Payment breakdown
    payment_breakdown: dict[str, float] = {}
    for inv in paid_sales:
        method = inv.payment_method or "cash"
        payment_breakdown[method] = payment_breakdown.get(method, 0.0) + float(inv.total)

    low_stock_items = [
        {"id": str(p.id), "name": p.name, "stock_qty": p.stock_qty, "low_stock_threshold": p.low_stock_threshold}
        for p in products
        if p.stock_qty <= p.low_stock_threshold
    ]
    out_of_stock_items = [p for p in low_stock_items if p["stock_qty"] == 0]
    inventory_value = sum(float(p.cost_price or Decimal("0.00")) * p.stock_qty for p in products)

    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "currency_code": ctx.store.currency_code,
        "kpis": {
            "total_sales": round(total_sales, 2),
            "total_tax": round(total_tax, 2),
            "total_purchases": round(total_purchases, 2),
            "total_orders": len(invoices),
            "paid_orders": len(paid_sales),
            "cancelled_orders": len([i for i in invoices if i.status == "cancelled"]),
            "returned_orders": len([i for i in invoices if i.status == "refunded"]),
            "total_discounts": round(total_discounts, 2),
            "average_order_value": round(total_sales / len(paid_sales), 2) if paid_sales else 0.0,
            "inventory_value": round(inventory_value, 2),
            "low_stock_count": len(low_stock_items),
            "out_of_stock_count": len(out_of_stock_items),
        },
        "profit_breakdown": {
            "gross_sales": round(total_sales, 2),
            "total_tax": round(total_tax, 2),
            "net_sales_ex_tax": round(net_sales_ex_tax, 2),
            "cogs": round(cogs, 2),
            "gross_profit": round(gross_profit, 2),
            "other_income": round(other_income, 2),
            "operating_expenses": round(operating_expenses, 2),
            "net_profit": round(net_profit, 2),
        },
        "trends": list(trend_map.values()),
        "payment_breakdown": [{"method": k, "amount": round(v, 2)} for k, v in payment_breakdown.items()],
        "low_stock_items": low_stock_items,
        "recent_orders": [
            {
                "id": str(i.id),
                "invoice_number": i.invoice_number,
                "order_type": i.order_type,
                "customer_name": i.customer_name or "Walk-in",
                "status": i.status,
                "payment_method": i.payment_method,
                "tax_rate": float(i.tax_rate),
                "tax_amount": float(i.tax_amount),
                "total": float(i.total),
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
