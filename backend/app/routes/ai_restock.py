from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.ai import (
    RestockProposalRequest,
    RestockBatchResponse,
    RestockLineResponse,
)
from app.services.ai_service_restock import (
    create_restock_proposal,
    approve_restock_batch,
    LineApprovalDecision,
)

router = APIRouter(
    prefix="/stores/{store_id}/restock-proposals", tags=["AI Restocking"])


# Temporary dev dependency until JWT auth middleware is merged
def get_rls_user_id(
    x_user_id: UUID = Header(...,
                             description="Temporary User UUID for RLS testing"),
    db: Session = Depends(get_db),
) -> UUID:
    db.execute(
        text("SELECT set_config('app.current_user_id', :uid, true)"),
        {"uid": str(x_user_id)},
    )
    return x_user_id


@router.post("", response_model=RestockBatchResponse)
def generate_restock_proposal(
    store_id: UUID,
    payload: RestockProposalRequest,
    user_id: UUID = Depends(get_rls_user_id),
    db: Session = Depends(get_db),
):
    batch, lines = create_restock_proposal(
        db=db,
        store_id=store_id,
        user_id=user_id,
        prompt=payload.prompt,
    )
    return RestockBatchResponse(
        id=batch.id,
        store_id=batch.store_id,
        prompt=batch.prompt,
        status=batch.status,
        lines=[RestockLineResponse.model_validate(l) for l in lines],
    )


@router.post("/{batch_id}/review", response_model=RestockBatchResponse)
def review_restock_proposal(
    store_id: UUID,
    batch_id: UUID,
    decisions: list[LineApprovalDecision],
    user_id: UUID = Depends(get_rls_user_id),
    db: Session = Depends(get_db),
):
    batch, lines = approve_restock_batch(
        db=db,
        store_id=store_id,
        batch_id=batch_id,
        user_id=user_id,
        decisions=decisions,
    )
    return RestockBatchResponse(
        id=batch.id,
        store_id=batch.store_id,
        prompt=batch.prompt,
        status=batch.status,
        lines=[RestockLineResponse.model_validate(l) for l in lines],
    )
