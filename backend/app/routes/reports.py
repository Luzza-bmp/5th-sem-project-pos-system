import csv
import io
from datetime import datetime, timedelta, timezone, tzinfo
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.invoice import Invoice
from app.models.product import Product
from app.models.restock import RestockBatch
from app.services.reporting_service import (
    compute_daily_trends,
    compute_inventory_metrics,
    compute_payment_breakdown,
    compute_profit_summary,
    fetch_export_invoices_with_method,
    fetch_recent_orders,
    resolve_store_timezone,
)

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


def _parse_iso_datetime(
    raw: str,
    *,
    end_of_day: bool = False,
    store_tz: tzinfo = timezone.utc,
) -> datetime:
    value = raw.strip()
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid date format. Expected ISO date (YYYY-MM-DD).",
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=store_tz)
    if end_of_day and "T" not in value and " " not in value:
        dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    return dt.astimezone(timezone.utc)


def _resolve_range(
    period: Literal["daily", "weekly", "monthly", "yearly", "custom"],
    start_date: str | None,
    end_date: str | None,
    tz_name: str | None = "Asia/Kathmandu",
) -> tuple[datetime, datetime]:
    store_tz = resolve_store_timezone(tz_name)
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(store_tz)
    if period == "custom":
        start_clean = start_date.strip() if start_date else ""
        end_clean = end_date.strip() if end_date else ""
        if not start_clean or not end_clean:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Both start_date and end_date are required for custom period.",
            )
        s = _parse_iso_datetime(start_clean, store_tz=store_tz)
        e = _parse_iso_datetime(end_clean, end_of_day=True, store_tz=store_tz)
        if s > e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="start_date must be on or before end_date.",
            )
        end_of_today = now_local.replace(hour=23, minute=59, second=59, microsecond=999999).astimezone(timezone.utc)
        if s > end_of_today:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="start_date cannot be in the future.",
            )
        e = min(e, end_of_today)
        return s, e
    if period == "daily":
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        return start_local.astimezone(timezone.utc), now_utc
    if period == "weekly":
        return now_utc - timedelta(days=7), now_utc
    if period == "yearly":
        return now_utc - timedelta(days=365), now_utc
    return now_utc - timedelta(days=30), now_utc


@router.get("/analytics")
def get_analytics_report(
    period: Literal["daily", "weekly", "monthly", "yearly", "custom"] = Query(default="monthly"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    store_tz_name = getattr(ctx.store, "timezone", "Asia/Kathmandu")
    start_dt, end_dt = _resolve_range(period, start_date, end_date, tz_name=store_tz_name)

    summary = compute_profit_summary(db, ctx.store.id, start_dt, end_dt)
    trends = compute_daily_trends(db, ctx.store.id, start_dt, end_dt, store_tz_name)
    payment_rows = compute_payment_breakdown(db, ctx.store.id, start_dt, end_dt)
    inventory_value, low_stock_items, out_of_stock_count = compute_inventory_metrics(db, ctx.store.id)
    recent_orders_raw = fetch_recent_orders(db, ctx.store.id, start_dt, end_dt, limit=25)

    total_sales = summary["gross_sales"]  # type: ignore[assignment]
    total_tax = summary["sales_tax"]  # type: ignore[assignment]
    net_sales_ex_tax = summary["net_sales_ex_tax"]  # type: ignore[assignment]
    total_purchases = summary["pos_purchases_net"]  # type: ignore[assignment]
    total_discounts = summary["total_discounts"]  # type: ignore[assignment]
    cogs = summary["cogs"]  # type: ignore[assignment]
    gross_profit = summary["gross_profit"]  # type: ignore[assignment]
    other_income = summary["other_income"]  # type: ignore[assignment]
    operating_expenses = summary["operating_expenses"]  # type: ignore[assignment]
    net_profit = summary["net_profit"]  # type: ignore[assignment]
    paid_orders = int(summary["paid_orders"])  # type: ignore[arg-type]

    avg_order_value = (total_sales / paid_orders) if paid_orders else Decimal("0.00")

    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "currency_code": ctx.store.currency_code,
        "kpis": {
            "total_sales": _money(total_sales),
            "total_tax": _money(total_tax),
            "total_purchases": _money(total_purchases),
            "total_orders": int(summary["total_orders"]),  # type: ignore[arg-type]
            "paid_orders": paid_orders,
            "cancelled_orders": int(summary["cancelled_orders"]),  # type: ignore[arg-type]
            "returned_orders": int(summary["returned_orders"]),  # type: ignore[arg-type]
            "total_discounts": _money(total_discounts),
            "average_order_value": _money(avg_order_value),
            "inventory_value": _money(inventory_value),
            "low_stock_count": len(low_stock_items),
            "out_of_stock_count": out_of_stock_count,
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
            for b in trends
        ],
        "payment_breakdown": [{"method": method, "amount": _money(amount)} for method, amount in payment_rows],
        "low_stock_items": low_stock_items,
        "recent_orders": [
            {
                "id": o["id"],
                "invoice_number": o["invoice_number"],
                "order_type": o["order_type"],
                "customer_name": o["customer_name"],
                "status": o["status"],
                "payment_method": o["payment_method"],
                "tax_rate": _money(o["tax_rate"]),  # type: ignore[arg-type]
                "tax_amount": _money(o["tax_amount"]),  # type: ignore[arg-type]
                "total": _money(o["total"]),  # type: ignore[arg-type]
                "created_at": o["created_at"],
            }
            for o in recent_orders_raw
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
    start_dt, end_dt = _resolve_range(
        period,
        start_date,
        end_date,
        tz_name=getattr(ctx.store, "timezone", "Asia/Kathmandu"),
    )
    rows = fetch_export_invoices_with_method(db, ctx.store.id, start_dt, end_dt)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Invoice Number", "Type", "Customer", "Status", "Payment Method", "Subtotal", "Discount", "Tax Rate (%)", "Tax Amount", "Total", "Created At"])
    for inv, effective_method in rows:
        writer.writerow([
            _csv_safe(inv.invoice_number),
            _csv_safe(inv.order_type),
            _csv_safe(inv.customer_name or "Walk-in"),
            _csv_safe(inv.status),
            _csv_safe(str(effective_method)),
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
