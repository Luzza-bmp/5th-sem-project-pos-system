import os
from pathlib import Path
from dotenv import load_dotenv
from groq import Groq
import json
from uuid import UUID
from rapidfuzz import process, fuzz
from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from app.config import settings
from pydantic import BaseModel, Field


from app.schemas.ai import GroqExtractionResult
from app.models.product import Product
from app.models.restock_batch import RestockBatch
from app.models.restock_line import RestockLine
from app.models.stock_movement import StockMovement


# Explicitly point to backend/.env regardless of which subfolder you run the script from
# env_path = Path(__file__).resolve().parents[2] / ".env"
# load_dotenv(dotenv_path=env_path)


# # Automatically reads os.environ.get("GROQ_API_KEY")
# client = Groq(api_key=os.getenv("GROQ_API_KEY"))
client = Groq(api_key=settings.GROQ_API_KEY)

SYSTEM_PROMPT = """
You are a strict inventory parsing assistant for a point-of-sale system.
Extract product names, positive integer quantities, and optional unit notes (e.g., 'boxes', 'packets', 'liters') from the shopkeeper's restock instruction.
Rules:
- Only extract items explicitly mentioned in the text.
- suggested_quantity must be a positive integer greater than 0.
- Keep ai_product_name clean (do not include the quantity in the name).
- Return valid JSON matching the requested schema.
"""


class LineApprovalDecision(BaseModel):
    line_id: UUID
    action: str = Field(..., pattern="^(approve|reject)$")
    product_id: UUID | None = None  # Allows user to manually resolve unmatched lines
    final_quantity: int | None = Field(default=None, gt=0)


def extract_items_from_prompt(prompt: str) -> GroqExtractionResult:
    completion = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "restock_extraction",
                "strict": True,
                "schema": GroqExtractionResult.model_json_schema(),
            },
        },
        temperature=0.0,
    )
    raw_json = completion.choices[0].message.content
    return GroqExtractionResult.model_validate_json(raw_json)


def create_restock_proposal(
    db: Session,
    store_id: UUID,
    user_id: UUID,
    prompt: str,
    threshold: float = 75.0,
) -> tuple[RestockBatch, list[RestockLine]]:
    # 1. Create batch in 'processing' state
    batch = RestockBatch(
        store_id=store_id,
        created_by=user_id,
        prompt=prompt,
        status="processing",
    )
    db.add(batch)
    db.flush()  # Generates batch.id without committing yet

    try:
        # 2. Extract structured items via Groq
        extracted = extract_items_from_prompt(prompt)

        # 3. Fetch active products strictly for this store
        store_products = (
            db.query(Product)
            .filter(Product.store_id == store_id)
            .all()
        )
        product_map = {p.name: p for p in store_products}
        product_names = list(product_map.keys())

        created_lines: list[RestockLine] = []

        # 4. Match each extracted item using RapidFuzz
        for item in extracted.items:
            matched_product_id: UUID | None = None
            match_note = item.note

            if product_names:
                best_match = process.extractOne(
                    item.ai_product_name,
                    product_names,
                    scorer=fuzz.WRatio,
                )
                if best_match and best_match[1] >= threshold:
                    matched_name, score, _ = best_match
                    matched_product_id = product_map[matched_name].id
                elif best_match:
                    low_conf_msg = f"Unmatched (closest: {best_match[0]} at {best_match[1]:.0f}%)"
                    match_note = f"{item.note} | {low_conf_msg}" if item.note else low_conf_msg

            line = RestockLine(
                store_id=store_id,
                batch_id=batch.id,
                product_id=matched_product_id,
                ai_product_name=item.ai_product_name[:255],
                suggested_quantity=item.suggested_quantity,
                status="pending",
                note=match_note,
            )
            db.add(line)
            created_lines.append(line)

        # 5. Mark batch 'pending' (awaiting human review/approval)
        batch.status = "pending"
        db.commit()
        db.refresh(batch)
        for line in created_lines:
            db.refresh(line)

        return batch, created_lines

    except Exception as exc:
        db.rollback()
        # Record failed batch state for auditability
        failed_batch = RestockBatch(
            store_id=store_id,
            created_by=user_id,
            prompt=prompt,
            status="failed",
        )
        db.add(failed_batch)
        db.commit()
        raise exc


def approve_restock_batch(
    db: Session,
    store_id: UUID,
    batch_id: UUID,
    user_id: UUID,
    decisions: list[LineApprovalDecision],
) -> tuple[RestockBatch, list[RestockLine]]:
    # 1. Lock the batch row to prevent concurrent duplicate approvals
    batch = (
        db.query(RestockBatch)
        .filter(RestockBatch.id == batch_id, RestockBatch.store_id == store_id)
        .with_for_update()
        .first()
    )

    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Restock batch not found")

    if batch.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Restock batch has already been completed",
        )

    decision_map = {d.line_id: d for d in decisions}
    lines = (
        db.query(RestockLine)
        .filter(RestockLine.batch_id == batch_id, RestockLine.store_id == store_id)
        .with_for_update()
        .all()
    )

    for line in lines:
        # Skip lines already processed
        if line.status != "pending":
            continue

        decision = decision_map.get(line.id)
        if not decision:
            continue

        if decision.action == "reject":
            line.status = "rejected"
            continue

        # Action is 'approve'
        resolved_product_id = decision.product_id or line.product_id
        if not resolved_product_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Line '{line.ai_product_name}' has no matched product_id. Resolve it before approving.",
            )

        qty_to_add = decision.final_quantity or line.suggested_quantity

        # Lock product row strictly scoped to store_id
        product = (
            db.query(Product)
            .filter(Product.id == resolved_product_id, Product.store_id == store_id)
            .with_for_update()
            .first()
        )
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product {resolved_product_id} not found in this store",
            )

        # Apply inventory update
        product.stock += qty_to_add
        line.product_id = resolved_product_id
        line.suggested_quantity = qty_to_add
        line.status = "completed"

        # Record immutable audit entry
        movement = StockMovement(
            store_id=store_id,
            product_id=product.id,
            quantity_change=qty_to_add,
            movement_type="restock",
            reference_type="restock_line",
            reference_id=line.id,
            note=f"AI Restock Batch {batch.id}: {line.ai_product_name}",
            created_by=user_id,
        )
        db.add(movement)

    # Mark batch completed if no pending lines remain
    if all(l.status != "pending" for l in lines):
        batch.status = "completed"

    db.commit()
    db.refresh(batch)
    for line in lines:
        db.refresh(line)

    return batch, lines
