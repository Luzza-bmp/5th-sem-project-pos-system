import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.schemas.pos import (
    ProductCreateRequest,
    ProductOut,
    ProductUpdateRequest,
    StockAdjustRequest,
    StockMovementOut,
)

router = APIRouter(prefix="/stores/{store_id}/products", tags=["Products & Inventory"])


@router.get("", response_model=list[ProductOut])
def list_products(
    q: str | None = Query(default=None, description="Search by product name, SKU, or category"),
    include_inactive: bool = Query(default=False),
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    query = db.query(Product).filter(Product.store_id == ctx.store.id)
    if not include_inactive:
        query = query.filter(Product.is_active.is_(True))
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Product.name.ilike(pattern),
                Product.sku.ilike(pattern),
                Product.category.ilike(pattern),
            )
        )
    return query.order_by(Product.name.asc()).all()


@router.post("", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(
    payload: ProductCreateRequest,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    product = Product(
        store_id=ctx.store.id,
        name=payload.name.strip(),
        sku=payload.sku.strip() if payload.sku else None,
        category=payload.category.strip(),
        unit_type=payload.unit_type.strip(),
        unit_price=payload.unit_price,
        cost_price=payload.cost_price,
        stock_qty=payload.stock_qty,
        low_stock_threshold=payload.low_stock_threshold,
    )
    db.add(product)
    db.flush()

    if payload.stock_qty > 0:
        db.add(
            StockMovement(
                store_id=ctx.store.id,
                product_id=product.id,
                actor_user_id=ctx.user.id,
                movement_type="restock",
                delta_qty=payload.stock_qty,
                balance_after=payload.stock_qty,
                reference_type="initial_stock",
                reference_id=str(product.id),
                note="Initial opening stock",
            )
        )

    db.commit()
    db.refresh(product)
    return product


@router.patch("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdateRequest,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.store_id == ctx.store.id)
        .first()
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if isinstance(value, str):
            value = value.strip()
        setattr(product, field, value)

    db.commit()
    db.refresh(product)
    return product


@router.post("/{product_id}/adjust-stock", response_model=ProductOut)
def adjust_stock(
    product_id: uuid.UUID,
    payload: StockAdjustRequest,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.store_id == ctx.store.id)
        .first()
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    new_qty = product.stock_qty + payload.delta_qty
    if new_qty < 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Adjustment would result in negative stock ({new_qty})",
        )

    product.stock_qty = new_qty
    db.add(
        StockMovement(
            store_id=ctx.store.id,
            product_id=product.id,
            actor_user_id=ctx.user.id,
            movement_type="adjustment",
            delta_qty=payload.delta_qty,
            balance_after=new_qty,
            reference_type="manual_adjustment",
            reference_id=str(product.id),
            note=payload.note.strip(),
        )
    )
    db.commit()
    db.refresh(product)
    return product


@router.get("/movements", response_model=list[StockMovementOut])
def list_stock_movements(
    product_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    query = db.query(StockMovement).filter(StockMovement.store_id == ctx.store.id)
    if product_id is not None:
        query = query.filter(StockMovement.product_id == product_id)
    return query.order_by(StockMovement.created_at.desc()).limit(limit).all()
