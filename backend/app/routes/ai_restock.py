import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.invoice import Invoice
from app.models.product import Product
from app.models.restock import RestockBatch
from app.schemas.ai import (
    RestockBatchOut,
    RestockBatchReviewRequest,
    RestockLineOut,
    RestockLineResolveRequest,
    RestockProposeRequest,
)
from app.services.ai_restock_service import (
    propose_restock_batch,
    resolve_unmatched_line,
    review_restock_batch,
)

router = APIRouter(prefix="/stores/{store_id}/restock", tags=["AI Restock Assistant"])


def _serialize_batch(db: Session, batch: RestockBatch) -> RestockBatchOut:
    product_ids = [line.matched_product_id for line in batch.lines if line.matched_product_id]
    product_names: dict[uuid.UUID, str] = {}
    if product_ids:
        products = db.query(Product).filter(Product.id.in_(product_ids)).all()
        product_names = {p.id: p.name for p in products}

    lines_out = [
        RestockLineOut(
            id=line.id,
            batch_id=line.batch_id,
            raw_item_name=line.raw_item_name,
            requested_qty=line.requested_qty,
            unit_note=line.unit_note,
            note=line.note,
            matched_product_id=line.matched_product_id,
            matched_product_name=product_names.get(line.matched_product_id) if line.matched_product_id else None,
            match_confidence=line.match_confidence,
            status=line.status,
            approved_at=line.approved_at,
        )
        for line in batch.lines
    ]
    return RestockBatchOut(
        id=batch.id,
        store_id=batch.store_id,
        created_by_user_id=batch.created_by_user_id,
        instruction_text=batch.instruction_text,
        ai_provider=batch.ai_provider,
        status=batch.status,
        reviewed_by_user_id=batch.reviewed_by_user_id,
        reviewed_at=batch.reviewed_at,
        created_at=batch.created_at,
        lines=lines_out,
    )


@router.get("/batches", response_model=list[RestockBatchOut])
def list_restock_batches(
    limit: int = Query(default=25, ge=1, le=100),
    ctx: StoreContext = Depends(require_permission("ai:propose")),
    db: Session = Depends(get_db),
):
    batches = (
        db.query(RestockBatch)
        .options(joinedload(RestockBatch.lines))
        .filter(RestockBatch.store_id == ctx.store.id)
        .order_by(RestockBatch.created_at.desc())
        .limit(limit)
        .all()
    )
    return [_serialize_batch(db, b) for b in batches]


@router.post("/propose", response_model=RestockBatchOut, status_code=status.HTTP_201_CREATED)
def propose_restock(
    payload: RestockProposeRequest,
    ctx: StoreContext = Depends(require_permission("ai:propose")),
    db: Session = Depends(get_db),
):
    batch = propose_restock_batch(
        db,
        store_id=ctx.store.id,
        user_id=ctx.user.id,
        instruction_text=payload.instruction_text,
    )
    return _serialize_batch(db, batch)


@router.post("/batches/{batch_id}/lines/{line_id}/resolve", response_model=RestockBatchOut)
def resolve_restock_line(
    batch_id: uuid.UUID,
    line_id: uuid.UUID,
    payload: RestockLineResolveRequest,
    ctx: StoreContext = Depends(require_permission("ai:approve")),
    db: Session = Depends(get_db),
):
    resolve_unmatched_line(
        db,
        store_id=ctx.store.id,
        batch_id=batch_id,
        line_id=line_id,
        product_id=payload.product_id,
    )
    batch = (
        db.query(RestockBatch)
        .options(joinedload(RestockBatch.lines))
        .filter(RestockBatch.id == batch_id, RestockBatch.store_id == ctx.store.id)
        .first()
    )
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restock batch not found")
    return _serialize_batch(db, batch)


@router.post("/batches/{batch_id}/review", response_model=RestockBatchOut)
def review_batch(
    batch_id: uuid.UUID,
    payload: RestockBatchReviewRequest,
    ctx: StoreContext = Depends(require_permission("ai:approve")),
    db: Session = Depends(get_db),
):
    batch = review_restock_batch(
        db,
        store_id=ctx.store.id,
        batch_id=batch_id,
        reviewer_user_id=ctx.user.id,
        payload=payload,
    )
    return _serialize_batch(db, batch)


assistant_router = APIRouter(prefix="/stores/{store_id}/ai", tags=["AI Assistant"])


class AiAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


class AiExtractRequest(BaseModel):
    raw_text: str = Field(min_length=2, max_length=3000)


@assistant_router.post("/ask")
def ask_store_assistant(
    payload: AiAskRequest,
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    q = payload.question.lower().strip()
    products = db.query(Product).filter(Product.store_id == ctx.store.id, Product.is_active.is_(True)).all()
    low_stock = [p for p in products if p.stock_qty <= p.low_stock_threshold]
    out_of_stock = [p for p in products if p.stock_qty == 0]
    paid_sales = (
        db.query(func.count(Invoice.id), func.coalesce(func.sum(Invoice.total), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid", Invoice.order_type == "sale")
        .one()
    )

    tools_used = ["read_store_catalog", "read_sales_summary"]
    if any(k in q for k in ["low", "out of stock", "stock", "inventory", "restock"]):
        if low_stock:
            names = ", ".join(f"{p.name} ({p.stock_qty} {p.unit_type})" for p in low_stock[:8])
            answer = (
                f"You currently have {len(low_stock)} low-stock items ({len(out_of_stock)} out of stock) "
                f"out of {len(products)} active products: {names}."
            )
        else:
            answer = f"All {len(products)} active products are above their low-stock thresholds."
    elif any(k in q for k in ["sale", "revenue", "income", "order", "total", "today"]):
        answer = (
            f"Store '{ctx.store.name}' has {paid_sales[0]} paid sales totaling "
            f"{ctx.store.currency_code} {float(paid_sales[1]):,.2f}."
        )
    elif any(k in q for k in ["how", "help", "guide", "csv", "import", "return", "void"]):
        tools_used = ["store_howto_guide"]
        answer = (
            "Quick Guide: (1) Use POS Checkout for Sales or Purchase orders, custom items, and multi-cart sessions. "
            "(2) In Products & Variants, use CSV Import to bulk-add products. "
            "(3) In Order History & Returns, you can edit, void, or process a product return with automatic stock restoration."
        )
    else:
        answer = (
            f"Store Snapshot for {ctx.store.name}: {len(products)} active products, "
            f"{len(low_stock)} low-stock items, and {paid_sales[0]} paid sales totaling "
            f"{ctx.store.currency_code} {float(paid_sales[1]):,.2f}. Ask me about low stock, sales, or how-to steps!"
        )

    return {
        "answer": answer,
        "tools_used": tools_used,
        "snapshot": {
            "total_products": len(products),
            "low_stock_count": len(low_stock),
            "out_of_stock_count": len(out_of_stock),
            "paid_sales_count": paid_sales[0],
            "total_sales": float(paid_sales[1]),
        },
    }


@assistant_router.post("/extract-transaction")
def extract_transaction_info(
    payload: AiExtractRequest,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    products = db.query(Product).filter(Product.store_id == ctx.store.id, Product.is_active.is_(True)).all()
    lines = [ln.strip() for ln in payload.raw_text.splitlines() if ln.strip()]
    extracted_items = []

    for line in lines:
        qty_match = re.search(r"(\d+)\s*(?:x|pcs|pc|units|kg|ltr)?\b", line, re.IGNORECASE)
        qty = int(qty_match.group(1)) if qty_match else 1
        matched_product = None
        lower_line = line.lower()
        for p in products:
            if p.name.lower() in lower_line or (p.sku and p.sku.lower() in lower_line):
                matched_product = p
                break

        price_match = re.search(r"(?:rs\.?|npr|@)?\s*(\d+(?:\.\d{1,2})?)\s*$", line, re.IGNORECASE)
        extracted_price = float(price_match.group(1)) if price_match else (float(matched_product.unit_price) if matched_product else 0.0)
        extracted_items.append(
            {
                "raw_line": line,
                "matched_product_id": str(matched_product.id) if matched_product else None,
                "name": matched_product.name if matched_product else re.sub(r"\d+", "", line).strip() or line,
                "qty": max(1, qty),
                "unit_price": extracted_price,
                "requires_review": matched_product is None,
            }
        )

    return {
        "items": extracted_items,
        "requires_human_review": True,
        "note": "Review extracted items before creating a POS draft or finalizing checkout.",
    }
