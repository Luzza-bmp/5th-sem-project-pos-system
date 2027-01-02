"""Shared atomic stock mutation helpers."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.product import Product
from app.schemas.common import PG_INT32_MAX


def increment_product_stock(
    db: Session,
    *,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    qty: int,
    product_name: str | None = None,
    require_active: bool = False,
) -> int:
    """Atomically increment product stock while guarding against PG_INT32_MAX overflow."""
    if qty <= 0 or qty > PG_INT32_MAX:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Stock increment quantity must be between 1 and {PG_INT32_MAX}",
        )

    conditions = [
        Product.id == product_id,
        Product.store_id == store_id,
        Product.stock_qty <= PG_INT32_MAX - qty,
    ]
    if require_active:
        conditions.append(Product.is_active.is_(True))

    stmt = (
        update(Product)
        .where(*conditions)
        .values(stock_qty=Product.stock_qty + qty)
        .returning(Product.stock_qty)
    )
    new_qty = db.execute(stmt).scalar_one_or_none()
    if new_qty is None:
        existing = (
            db.query(Product.stock_qty, Product.deleted_at)
            .filter(Product.id == product_id, Product.store_id == store_id)
            .first()
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product '{product_name or product_id}' not found",
            )
        _, deleted_at = existing
        if require_active and deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot adjust stock for an archived product. Restore it first.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Stock quantity for '{product_name or product_id}' would exceed maximum allowed limit ({PG_INT32_MAX})",
        )

    product = db.get(Product, product_id)
    if product is not None:
        db.expire(product, ["stock_qty"])
    return int(new_qty)
