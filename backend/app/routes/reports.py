from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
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
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid")
        .scalar()
        or 0
    )
    total_revenue = (
        db.query(func.coalesce(func.sum(Invoice.total), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid")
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
