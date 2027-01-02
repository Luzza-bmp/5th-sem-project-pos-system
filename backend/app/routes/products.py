import csv
import io
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.item import Item
from app.models.product import Product
from app.models.restock_line import RestockLine
from app.models.stock_count import StockCount
from app.models.stock_movement import StockMovement
from app.models.user import User
from app.schemas.common import escape_like_pattern
from app.schemas.pos import (
    PG_INT32_MAX,
    CsvImportRequest,
    ProductCreateRequest,
    ProductOut,
    ProductUpdateRequest,
    StockAdjustRequest,
    StockCountCreateRequest,
    StockCountOut,
    StockMovementOut,
)
from app.services.audit_service import create_notification, log_audit, notify_low_stock_if_needed

router = APIRouter(prefix="/stores/{store_id}/products", tags=["Products & Inventory"])

MAX_CSV_BYTES = 2 * 1024 * 1024
MAX_CSV_ROWS = 5_000
MAX_NUMERIC_12_2 = Decimal("9999999999.99")
TWO_DECIMALS = Decimal("0.01")


def _is_sku_unique_violation(exc: IntegrityError) -> bool:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    if getattr(diag, "constraint_name", None) == "uq_product_store_sku":
        return True
    msg = f"{orig or ''} {exc}"
    if "uq_product_store_sku" in msg:
        return True
    return "UNIQUE constraint failed" in msg and "products.sku" in msg


def _raise_product_integrity_error(db: Session, exc: IntegrityError) -> NoReturn:
    db.rollback()
    if _is_sku_unique_violation(exc):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A product with this SKU already exists in this store.",
        ) from exc
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Product violates a database constraint.",
    ) from exc


@router.get("", response_model=list[ProductOut])
def list_products(
    q: str | None = Query(default=None, max_length=100, description="Search by product name, SKU, or category"),
    include_inactive: bool = Query(default=False),
    downloadable_only: bool = Query(default=False),
    stock_status: Literal["out", "low", "alert"] | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=PG_INT32_MAX),
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    query = db.query(Product).filter(Product.store_id == ctx.store.id)
    if downloadable_only:
        query = query.filter(Product.is_downloadable.is_(True), Product.is_active.is_(True))
    elif not include_inactive:
        query = query.filter(Product.is_active.is_(True))
    if stock_status == "out":
        query = query.filter(Product.stock_qty == 0)
    elif stock_status == "low":
        query = query.filter(Product.stock_qty > 0, Product.stock_qty <= Product.low_stock_threshold)
    elif stock_status == "alert":
        query = query.filter(Product.stock_qty <= Product.low_stock_threshold)
    if q:
        cleaned_q = q.strip()
        if cleaned_q:
            pattern = f"%{escape_like_pattern(cleaned_q)}%"
            query = query.filter(
                or_(
                    Product.name.ilike(pattern, escape="\\"),
                    Product.sku.ilike(pattern, escape="\\"),
                    Product.category.ilike(pattern, escape="\\"),
                )
            )
    return (
        query.order_by(Product.name.asc(), Product.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.post("", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(
    payload: ProductCreateRequest,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    product = Product(
        store_id=ctx.store.id,
        name=payload.name.strip(),
        sku=(payload.sku or "").strip() or None,
        category=payload.category.strip(),
        unit_type=payload.unit_type.strip(),
        unit_price=payload.unit_price,
        cost_price=payload.cost_price,
        stock_qty=payload.stock_qty,
        low_stock_threshold=payload.low_stock_threshold,
        mrp=payload.mrp,
        photo_url=payload.photo_url,
        variants_json=payload.variants_json,
        metadata_json=payload.metadata_json,
        is_downloadable=payload.is_downloadable,
        download_url=payload.download_url,
    )
    db.add(product)
    try:
        db.flush()

        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="product.create",
            entity_type="product",
            entity_id=str(product.id),
            summary=f"Created product '{product.name}' (stock={product.stock_qty})",
        )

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
                    reference_id=product.id,
                    note="Initial opening stock",
                )
            )

        db.commit()
    except IntegrityError as exc:
        _raise_product_integrity_error(db, exc)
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

    nullable_str_fields = {"sku", "photo_url", "download_url", "variants_json", "metadata_json"}
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
            if field in nullable_str_fields and not value:
                value = None
        setattr(product, field, value)

    if updates:
        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="product.update",
            entity_type="product",
            entity_id=str(product.id),
            summary=f"Updated product '{product.name}' ({', '.join(sorted(updates.keys()))})",
        )

    try:
        db.commit()
    except IntegrityError as exc:
        _raise_product_integrity_error(db, exc)
    db.refresh(product)
    return product


@router.delete("/{product_id}")
def delete_product(
    product_id: uuid.UUID,
    permanent: bool = Query(default=False),
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    # Lock open stock counts before locking Product (matching reconcile_stock_count's
    # StockCount -> Product lock order) to prevent AB-BA deadlocks.
    open_counts: list[tuple[uuid.UUID, str]] = []
    if permanent:
        open_counts = (
            db.query(StockCount.id, StockCount.items_json)
            .filter(StockCount.store_id == ctx.store.id, StockCount.status == "open")
            .order_by(StockCount.id.asc())
            .with_for_update()
            .all()
        )

    product_query = db.query(Product).filter(Product.id == product_id, Product.store_id == ctx.store.id)
    if permanent:
        product_query = product_query.with_for_update()
    product = product_query.first()
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    if not permanent:
        if product.is_active:
            product.is_active = False
            log_audit(
                db,
                store_id=ctx.store.id,
                actor_user_id=ctx.user.id,
                actor_name=ctx.user.full_name or ctx.user.email,
                action="product.archive",
                entity_type="product",
                entity_id=str(product.id),
                summary=f"Archived product '{product.name}'",
            )
            db.commit()
        return {"status": "archived", "product_id": str(product.id), "permanent": False}

    reasons: list[str] = []
    if db.query(Item.id).filter(Item.store_id == ctx.store.id, Item.product_id == product.id).first() is not None:
        reasons.append("sales/invoices")
    if (
        db.query(StockMovement.id)
        .filter(StockMovement.store_id == ctx.store.id, StockMovement.product_id == product.id)
        .first()
        is not None
    ):
        reasons.append("stock movements")
    if (
        db.query(RestockLine.id)
        .filter(RestockLine.store_id == ctx.store.id, RestockLine.product_id == product.id)
        .first()
        is not None
    ):
        reasons.append("restock lines")
    product_id_str_check = str(product.id)
    referenced_in_open_count = False
    for _, items_json in open_counts:
        try:
            parsed_items = json.loads(items_json or "[]")
            if isinstance(parsed_items, list) and any(
                isinstance(entry, dict) and str(entry.get("product_id")) == product_id_str_check
                for entry in parsed_items
            ):
                referenced_in_open_count = True
                break
        except (TypeError, ValueError):
            if product_id_str_check in (items_json or ""):
                referenced_in_open_count = True
                break
    if referenced_in_open_count:
        reasons.append("open stock counts")

    if reasons:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot permanently delete product because it is referenced by {', '.join(reasons)}. Archive it instead.",
        )

    product_name = product.name
    product_id_str = str(product.id)
    db.delete(product)
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="product.delete_permanent",
        entity_type="product",
        entity_id=product_id_str,
        summary=f"Permanently deleted product '{product_name}'",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot permanently delete product because it is referenced by other records. Archive it instead.",
        ) from exc
    return {"status": "deleted", "product_id": product_id_str, "permanent": True}


@router.post("/{product_id}/restore", response_model=ProductOut)
def restore_product(
    product_id: uuid.UUID,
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

    if not product.is_active:
        product.is_active = True
        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="product.restore",
            entity_type="product",
            entity_id=str(product.id),
            summary=f"Restored product '{product.name}'",
        )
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
    conditions = [
        Product.id == product_id,
        Product.store_id == ctx.store.id,
        Product.is_active.is_(True),
    ]
    if payload.delta_qty < 0:
        conditions.append(Product.stock_qty >= abs(payload.delta_qty))
    else:
        conditions.append(Product.stock_qty <= PG_INT32_MAX - payload.delta_qty)

    stmt = (
        update(Product)
        .where(*conditions)
        .values(stock_qty=Product.stock_qty + payload.delta_qty)
        .returning(Product.stock_qty, Product.name, Product.low_stock_threshold, Product.unit_type)
    )
    row = db.execute(stmt).first()
    if row is None:
        existing = (
            db.query(Product.stock_qty, Product.deleted_at)
            .filter(Product.id == product_id, Product.store_id == ctx.store.id)
            .first()
        )
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
        existing_qty, deleted_at = existing
        if deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot adjust stock for an archived product. Restore it first.",
            )
        if payload.delta_qty > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Adjustment would exceed maximum allowed stock quantity",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Adjustment would result in negative stock ({existing_qty + payload.delta_qty})",
        )

    new_qty, product_name, low_stock_threshold, unit_type = row
    note_clean = payload.note.strip()
    db.add(
        StockMovement(
            store_id=ctx.store.id,
            product_id=product_id,
            actor_user_id=ctx.user.id,
            movement_type="adjustment",
            delta_qty=payload.delta_qty,
            balance_after=new_qty,
            reference_type="manual_adjustment",
            reference_id=product_id,
            note=note_clean,
        )
    )
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="product.adjust_stock",
        entity_type="product",
        entity_id=str(product_id),
        summary=f"Adjusted stock for '{product_name}' by {payload.delta_qty:+d} -> {new_qty} ({note_clean})",
    )
    if payload.delta_qty < 0:
        notify_low_stock_if_needed(
            db,
            store_id=ctx.store.id,
            product_name=product_name,
            stock_qty=new_qty,
            low_stock_threshold=low_stock_threshold,
            unit_type=unit_type,
            context="manual adjustment",
        )
    db.commit()
    return (
        db.query(Product)
        .filter(Product.id == product_id, Product.store_id == ctx.store.id)
        .one()
    )


@router.get("/movements", response_model=list[StockMovementOut])
def list_stock_movements(
    product_id: uuid.UUID | None = Query(default=None),
    movement_type: Literal["purchase", "sale", "restock", "adjustment", "damage", "return"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=PG_INT32_MAX),
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    query = (
        db.query(StockMovement, Product.name, User.full_name, User.email)
        .outerjoin(
            Product,
            (StockMovement.product_id == Product.id) & (StockMovement.store_id == Product.store_id),
        )
        .outerjoin(User, StockMovement.created_by == User.id)
        .filter(StockMovement.store_id == ctx.store.id)
    )
    if product_id is not None:
        query = query.filter(StockMovement.product_id == product_id)
    if movement_type is not None:
        query = query.filter(StockMovement.movement_type == movement_type)

    rows = (
        query.order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        StockMovementOut(
            id=movement.id,
            store_id=movement.store_id,
            product_id=movement.product_id,
            product_name=product_name,
            actor_user_id=movement.actor_user_id,
            actor_name=(actor_full_name or actor_email),
            movement_type=movement.movement_type,
            delta_qty=movement.delta_qty,
            balance_after=movement.balance_after,
            reference_type=movement.reference_type,
            reference_id=movement.reference_id,
            note=movement.note,
            created_at=movement.created_at,
        )
        for movement, product_name, actor_full_name, actor_email in rows
    ]


@router.get("/downloadable", response_model=list[ProductOut])
def list_downloadable_products(
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    return (
        db.query(Product)
        .filter(Product.store_id == ctx.store.id, Product.is_active.is_(True), Product.is_downloadable.is_(True))
        .order_by(Product.name.asc())
        .all()
    )


@router.post("/import-csv")
def import_products_csv(
    payload: CsvImportRequest,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    if len(payload.csv_text.encode("utf-8")) > MAX_CSV_BYTES:
        raise HTTPException(
            status_code=422,
            detail=f"CSV payload exceeds maximum size of {MAX_CSV_BYTES} bytes",
        )
    if "\x00" in payload.csv_text:
        raise HTTPException(
            status_code=422,
            detail="CSV content contains invalid NUL bytes",
        )

    csv_text = payload.csv_text.lstrip("\ufeff").strip()
    if not csv_text:
        raise HTTPException(
            status_code=422,
            detail="CSV content is empty",
        )

    reader = csv.DictReader(io.StringIO(csv_text))
    if reader.fieldnames:
        normalized_headers: list[str] = []
        seen_headers: set[str] = set()
        for raw_header in reader.fieldnames:
            norm = raw_header.lstrip("\ufeff").strip().lower() if raw_header else ""
            if norm:
                if norm in seen_headers:
                    raise HTTPException(
                        status_code=422,
                        detail=f"CSV contains duplicate header column '{norm}'",
                    )
                seen_headers.add(norm)
            normalized_headers.append(norm)
        if "unit_price" in seen_headers and "price" in seen_headers:
            raise HTTPException(
                status_code=422,
                detail="CSV cannot contain both 'unit_price' and 'price' header columns",
            )
        if "stock_qty" in seen_headers and "stock" in seen_headers:
            raise HTTPException(
                status_code=422,
                detail="CSV cannot contain both 'stock_qty' and 'stock' header columns",
            )
        reader.fieldnames = normalized_headers

    present_columns = {h for h in (reader.fieldnames or []) if h}
    has_category = "category" in present_columns
    has_unit_type = "unit_type" in present_columns
    has_unit_price = bool(present_columns & {"unit_price", "price"})
    has_cost_price = "cost_price" in present_columns
    has_stock_qty = bool(present_columns & {"stock_qty", "stock"})
    has_mrp = "mrp" in present_columns

    created = 0
    updated = 0
    errors: list[str] = []
    seen_skus: set[str] = set()
    row_count = 0
    parsed_rows: list[dict[str, object]] = []
    batch_skus: list[str] = []

    try:
        for idx, row in enumerate(reader, start=2):
            row_count += 1
            if row_count > MAX_CSV_ROWS:
                raise HTTPException(
                    status_code=422,
                    detail=f"CSV exceeds maximum limit of {MAX_CSV_ROWS} rows",
                )

            name = (row.get("name") or "").strip()
            if not name:
                errors.append(f"Row {idx}: missing product name")
                continue
            if len(name) > 180:
                errors.append(f"Row {idx} ({name[:30]}): product name exceeds 180 characters")
                continue

            unit_price_raw = (row.get("unit_price") or row.get("price") or "").strip()
            cost_price_raw = (row.get("cost_price") or "").strip()
            stock_qty_raw = (row.get("stock_qty") or row.get("stock") or "").strip()
            mrp_raw = (row.get("mrp") or "").strip()

            try:
                unit_price = Decimal(unit_price_raw) if unit_price_raw else None
                cost_price = Decimal(cost_price_raw) if cost_price_raw else None
                stock_qty = int(stock_qty_raw) if stock_qty_raw else None
                mrp = Decimal(mrp_raw) if mrp_raw else None
            except (InvalidOperation, ValueError) as exc:
                errors.append(f"Row {idx} ({name}): invalid numeric value ({exc})")
                continue

            if (
                (unit_price is not None and not unit_price.is_finite())
                or (cost_price is not None and not cost_price.is_finite())
                or (mrp is not None and not mrp.is_finite())
            ):
                errors.append(f"Row {idx} ({name}): numeric values must be finite")
                continue
            if (
                (unit_price is not None and unit_price < 0)
                or (cost_price is not None and cost_price < 0)
                or (stock_qty is not None and stock_qty < 0)
                or (mrp is not None and mrp < 0)
            ):
                errors.append(
                    f"Row {idx} ({name}): unit_price, cost_price, mrp, and stock_qty must be non-negative"
                )
                continue
            if stock_qty is not None and stock_qty > PG_INT32_MAX:
                errors.append(f"Row {idx} ({name}): stock_qty exceeds 32-bit integer maximum")
                continue
            if (
                (unit_price is not None and unit_price > MAX_NUMERIC_12_2)
                or (cost_price is not None and cost_price > MAX_NUMERIC_12_2)
                or (mrp is not None and mrp > MAX_NUMERIC_12_2)
            ):
                errors.append(f"Row {idx} ({name}): price value exceeds allowed maximum")
                continue
            if (
                (unit_price is not None and unit_price != unit_price.quantize(TWO_DECIMALS))
                or (cost_price is not None and cost_price != cost_price.quantize(TWO_DECIMALS))
                or (mrp is not None and mrp != mrp.quantize(TWO_DECIMALS))
            ):
                errors.append(f"Row {idx} ({name}): price values may have at most 2 decimal places")
                continue

            if unit_price is not None:
                unit_price = unit_price.quantize(TWO_DECIMALS)
            if cost_price is not None:
                cost_price = cost_price.quantize(TWO_DECIMALS)
            if mrp is not None:
                mrp = mrp.quantize(TWO_DECIMALS)

            sku = (row.get("sku") or "").strip() or None
            if sku and len(sku) > 64:
                errors.append(f"Row {idx} ({name}): SKU exceeds 64 characters")
                continue
            if sku:
                if sku in seen_skus:
                    errors.append(f"Row {idx} ({name}): duplicate SKU '{sku}' in CSV")
                    continue
                seen_skus.add(sku)
                batch_skus.append(sku)

            category_raw = (row.get("category") or "").strip()
            if category_raw and len(category_raw) > 80:
                errors.append(f"Row {idx} ({name}): category exceeds 80 characters")
                continue
            unit_type_raw = (row.get("unit_type") or "").strip()
            if unit_type_raw and len(unit_type_raw) > 24:
                errors.append(f"Row {idx} ({name}): unit_type exceeds 24 characters")
                continue

            parsed_rows.append(
                {
                    "idx": idx,
                    "name": name,
                    "sku": sku,
                    "category_raw": category_raw,
                    "unit_type_raw": unit_type_raw,
                    "unit_price": unit_price,
                    "cost_price": cost_price,
                    "stock_qty": stock_qty,
                    "mrp": mrp,
                }
            )
    except csv.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail=f"Malformed CSV content: {exc}",
        ) from exc

    # Lock existing products in deterministic UUID order to prevent lost stock updates or deadlocks.
    existing_by_sku: dict[str, Product] = {}
    if batch_skus:
        locked_products = (
            db.query(Product)
            .filter(Product.store_id == ctx.store.id, Product.sku.in_(batch_skus))
            .order_by(Product.id.asc())
            .with_for_update()
            .all()
        )
        existing_by_sku = {p.sku: p for p in locked_products if p.sku is not None}

    low_stock_items: list[tuple[str, int, int, str]] = []
    try:
        for parsed in parsed_rows:
            idx = parsed["idx"]
            name = str(parsed["name"])
            sku = parsed["sku"]
            category_raw = str(parsed["category_raw"])
            unit_type_raw = str(parsed["unit_type_raw"])
            unit_price = parsed["unit_price"]
            cost_price = parsed["cost_price"]
            stock_qty = parsed["stock_qty"]
            mrp = parsed["mrp"]

            existing = existing_by_sku.get(sku) if isinstance(sku, str) else None
            if existing is not None:
                if not existing.is_active:
                    errors.append(f"Row {idx} ({name}): SKU '{sku}' belongs to an archived product; restore it first")
                    continue
                existing.name = name
                if has_category and category_raw:
                    existing.category = category_raw
                if has_unit_type and unit_type_raw:
                    existing.unit_type = unit_type_raw
                if has_unit_price and unit_price is not None:
                    existing.unit_price = unit_price
                if has_cost_price and cost_price is not None:
                    existing.cost_price = cost_price
                if has_mrp and mrp is not None:
                    existing.mrp = mrp
                if has_stock_qty and stock_qty is not None:
                    prev_qty = existing.stock_qty
                    new_qty = int(stock_qty)
                    existing.stock_qty = new_qty
                    delta = new_qty - prev_qty
                    if delta != 0:
                        db.add(
                            StockMovement(
                                store_id=ctx.store.id,
                                product_id=existing.id,
                                actor_user_id=ctx.user.id,
                                movement_type="adjustment",
                                delta_qty=delta,
                                balance_after=new_qty,
                                reference_type="csv_import",
                                reference_id=existing.id,
                                note="CSV import stock update",
                            )
                        )
                        if delta < 0 and new_qty <= existing.low_stock_threshold:
                            low_stock_items.append(
                                (existing.name, new_qty, existing.low_stock_threshold, existing.unit_type)
                            )
                updated += 1
            else:
                final_unit_price = unit_price if unit_price is not None else Decimal("0.00")
                final_cost_price = cost_price if cost_price is not None else Decimal("0.00")
                final_stock_qty = int(stock_qty) if stock_qty is not None else 0
                p = Product(
                    store_id=ctx.store.id,
                    name=name,
                    sku=sku if isinstance(sku, str) else None,
                    category=category_raw or "General",
                    unit_type=unit_type_raw or "pcs",
                    unit_price=final_unit_price,
                    cost_price=final_cost_price,
                    stock_qty=final_stock_qty,
                    mrp=mrp,
                )
                db.add(p)
                db.flush()
                if final_stock_qty > 0:
                    db.add(
                        StockMovement(
                            store_id=ctx.store.id,
                            product_id=p.id,
                            actor_user_id=ctx.user.id,
                            movement_type="restock",
                            delta_qty=final_stock_qty,
                            balance_after=final_stock_qty,
                            reference_type="csv_import",
                            reference_id=p.id,
                            note="CSV import opening stock",
                        )
                    )
                if final_stock_qty <= p.low_stock_threshold:
                    low_stock_items.append((p.name, final_stock_qty, p.low_stock_threshold, p.unit_type))
                created += 1

        if 1 <= len(low_stock_items) <= 3:
            for item_name, item_qty, item_threshold, item_unit in low_stock_items:
                notify_low_stock_if_needed(
                    db,
                    store_id=ctx.store.id,
                    product_name=item_name,
                    stock_qty=item_qty,
                    low_stock_threshold=item_threshold,
                    unit_type=item_unit,
                    context="CSV import",
                )
        elif len(low_stock_items) > 3:
            sample_names = ", ".join(item[0] for item in low_stock_items[:3])
            create_notification(
                db,
                store_id=ctx.store.id,
                category="stock",
                title="Low Stock Alert (CSV Import)",
                message=f"{len(low_stock_items)} imported products are at or below low-stock threshold (e.g. {sample_names}...).",
            )

        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="product.csv_import",
            entity_type="product",
            summary=f"CSV import: {created} created, {updated} updated, {len(errors)} errors",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        detail = (
            "A product with this SKU already exists in this store."
            if _is_sku_unique_violation(exc)
            else "CSV import failed due to a conflicting SKU or constraint violation."
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        ) from exc
    return {"created": created, "updated": updated, "errors": errors}


@router.get("/stock-counts", response_model=list[StockCountOut])
def list_stock_counts(
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    return (
        db.query(StockCount)
        .filter(StockCount.store_id == ctx.store.id)
        .order_by(StockCount.created_at.desc())
        .all()
    )


@router.post("/stock-counts", response_model=StockCountOut, status_code=status.HTTP_201_CREATED)
def create_stock_count(
    payload: StockCountCreateRequest,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    product_ids = [item.product_id for item in payload.items]
    products = {
        p.id: p
        for p in db.query(Product).filter(Product.store_id == ctx.store.id, Product.id.in_(product_ids)).all()
    }
    enriched = []
    for item in payload.items:
        p = products.get(item.product_id)
        if p is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product not found in this store: {item.product_id}",
            )
        if not p.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot include archived product '{p.name}' in a stock count. Restore it first.",
            )
        enriched.append(
            {
                "product_id": str(p.id),
                "product_name": p.name,
                "system_qty": p.stock_qty,
                "counted_qty": item.counted_qty,
                "variance": item.counted_qty - p.stock_qty,
            }
        )
    sc = StockCount(
        store_id=ctx.store.id,
        title=payload.title.strip(),
        notes=payload.notes,
        items_json=json.dumps(enriched),
        created_by_user_id=ctx.user.id,
    )
    db.add(sc)
    db.commit()
    db.refresh(sc)
    return sc


@router.post("/stock-counts/{count_id}/reconcile", response_model=StockCountOut)
def reconcile_stock_count(
    count_id: uuid.UUID,
    ctx: StoreContext = Depends(require_permission("product:write")),
    db: Session = Depends(get_db),
):
    try:
        now = datetime.now(timezone.utc)
        claimed = db.execute(
            update(StockCount)
            .where(
                StockCount.id == count_id,
                StockCount.store_id == ctx.store.id,
                StockCount.status != "reconciled",
            )
            .values(status="reconciled", reconciled_at=now)
        )
        if claimed.rowcount != 1:
            sc = (
                db.query(StockCount)
                .filter(StockCount.id == count_id, StockCount.store_id == ctx.store.id)
                .first()
            )
            if sc is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stock count not found")
            return sc

        sc = (
            db.query(StockCount)
            .filter(StockCount.id == count_id, StockCount.store_id == ctx.store.id)
            .one()
        )

        try:
            raw_items = json.loads(sc.items_json or "[]")
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid stock count items payload",
            ) from exc
        if not isinstance(raw_items, list):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid stock count items payload",
            )

        parsed_by_product: dict[uuid.UUID, int] = {}
        for entry in raw_items:
            if not isinstance(entry, dict) or "product_id" not in entry or "counted_qty" not in entry:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid stock count item entry",
                )
            try:
                pid = uuid.UUID(str(entry["product_id"]))
                counted_qty = int(entry["counted_qty"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid stock count item entry",
                ) from exc
            if counted_qty < 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Counted quantity cannot be negative",
                )
            if pid in parsed_by_product:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Duplicate product_id in stock count",
                )
            parsed_by_product[pid] = counted_qty

        # Lock products in deterministic UUID order (matching pos_service.py) to prevent AB-BA deadlocks.
        for pid, counted_qty in sorted(parsed_by_product.items(), key=lambda item: str(item[0])):
            p = (
                db.query(Product)
                .filter(Product.id == pid, Product.store_id == ctx.store.id)
                .with_for_update()
                .first()
            )
            if p is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot reconcile stock count because product {pid} no longer exists",
                )
            if not p.is_active:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot reconcile archived product '{p.name}'. Restore it first.",
                )
            delta = counted_qty - p.stock_qty
            if delta != 0:
                p.stock_qty = counted_qty
                db.add(
                    StockMovement(
                        store_id=ctx.store.id,
                        product_id=p.id,
                        actor_user_id=ctx.user.id,
                        movement_type="adjustment",
                        delta_qty=delta,
                        balance_after=p.stock_qty,
                        reference_type="stock_count",
                        reference_id=sc.id,
                        note=f"Physical count: {sc.title}",
                    )
                )
                if delta < 0:
                    notify_low_stock_if_needed(
                        db,
                        store_id=ctx.store.id,
                        product_name=p.name,
                        stock_qty=p.stock_qty,
                        low_stock_threshold=p.low_stock_threshold,
                        unit_type=p.unit_type,
                        context="stock count",
                    )

        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="stock_count.reconcile",
            entity_type="stock_count",
            entity_id=str(sc.id),
            summary=f"Reconciled physical stock count '{sc.title}'",
        )
        db.commit()
        db.refresh(sc)
        return sc
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reconcile stock count atomically",
        ) from exc
