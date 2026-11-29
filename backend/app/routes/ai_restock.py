import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import StoreContext, require_permission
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
