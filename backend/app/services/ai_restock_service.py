"""AI Restocking Assistant: Groq structured extraction + RapidFuzz matching + Human-in-the-loop approval."""

import json
import logging
import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from groq import Groq
from pydantic import ValidationError
from rapidfuzz import fuzz, process
from sqlalchemy import update
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.models.product import Product
from app.models.restock import RestockBatch, RestockLine
from app.models.stock_movement import StockMovement
from app.schemas.ai import ParsedRestockItem, ParsedRestockPayload, RestockBatchReviewRequest

MATCH_CONFIDENCE_THRESHOLD = 65.0
logger = logging.getLogger("pasaley.ai_restock")


def _fallback_parse_instruction(instruction_text: str) -> ParsedRestockPayload:
    """Deterministic parser used when GROQ_API_KEY is unset or unavailable."""
    chunks = re.split(r"[,;\n]+|\band\b", instruction_text, flags=re.IGNORECASE)
    items: list[ParsedRestockItem] = []

    pattern = re.compile(
        r"^(?:add|restock|order|buy|need|received|get)?\s*(\d+)\s*(?:x|pcs|packs?|bottles?|kg|ltr|units?)?\s+(?:of\s+)?(.+)$",
        re.IGNORECASE,
    )
    reverse_pattern = re.compile(
        r"^(.+?)\s*[-:]\s*(\d+)\s*(pcs|packs?|bottles?|kg|ltr|units?)?$",
        re.IGNORECASE,
    )

    for raw_chunk in chunks:
        chunk = raw_chunk.strip(" .")
        if not chunk:
            continue
        m = pattern.match(chunk)
        if m:
            qty = int(m.group(1))
            name = m.group(2).strip()
            if qty > 0 and name:
                items.append(ParsedRestockItem(item_name=name, quantity=qty))
            continue
        rm = reverse_pattern.match(chunk)
        if rm:
            name = rm.group(1).strip()
            qty = int(rm.group(2))
            unit = rm.group(3)
            if qty > 0 and name:
                items.append(ParsedRestockItem(item_name=name, quantity=qty, unit_note=unit))

    if not items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not extract restock items from instruction. Try e.g. 'Add 20 Wai Wai, 15 Dairy Milk'",
        )
    return ParsedRestockPayload(items=items)


def _extract_with_groq(instruction_text: str) -> tuple[ParsedRestockPayload, str]:
    settings = get_settings()
    if not settings.groq_api_key:
        logger.info("GROQ_API_KEY not configured; using fallback restock parser.")
        return _fallback_parse_instruction(instruction_text), "fallback"

    client = Groq(api_key=settings.groq_api_key)
    system_prompt = (
        "You extract structured inventory restock items from a shopkeeper's natural language request. "
        "Return ONLY valid JSON matching: "
        '{"items": [{"item_name": "string", "quantity": positive_integer, "unit_note": "optional string or null"}]}. '
        "Never include negative or zero quantities."
    )
    try:
        try:
            completion = client.chat.completions.create(
                model=settings.groq_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": instruction_text},
                ],
                temperature=0.0,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "restock_extraction",
                        "strict": True,
                        "schema": ParsedRestockPayload.model_json_schema(),
                    },
                },
            )
        except Exception:
            completion = client.chat.completions.create(
                model=settings.groq_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": instruction_text},
                ],
                temperature=0.1,
                response_format={"type": "json_object"},
            )
        content = completion.choices[0].message.content or "{}"
        parsed = ParsedRestockPayload.model_validate(json.loads(content))
        return parsed, "groq"
    except (ValidationError, json.JSONDecodeError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"AI returned invalid restock structure: {exc}",
        ) from exc
    except Exception as exc:
        # Graceful fallback if Groq API is unreachable
        logger.warning(
            "Groq restock extraction failed with model %s (%s: %s); falling back to regex parser.",
            settings.groq_model,
            type(exc).__name__,
            exc,
        )
        return _fallback_parse_instruction(instruction_text), "fallback"


def propose_restock_batch(
    db: Session,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    instruction_text: str,
) -> RestockBatch:
    parsed, ai_provider = _extract_with_groq(instruction_text)

    store_products = (
        db.query(Product)
        .filter(Product.store_id == store_id, Product.is_active.is_(True))
        .all()
    )
    product_choices = {p.id: p.name for p in store_products}

    lines: list[RestockLine] = []
    for item in parsed.items:
        matched_id: uuid.UUID | None = None
        confidence = 0.0
        line_status = "unmatched"
        line_note = item.unit_note

        if product_choices:
            best = process.extractOne(
                item.item_name,
                product_choices,
                scorer=fuzz.WRatio,
            )
            if best is not None:
                matched_name, score, prod_id = best
                confidence = round(float(score), 2)
                if confidence >= MATCH_CONFIDENCE_THRESHOLD:
                    matched_id = prod_id
                    line_status = "pending"
                else:
                    low_conf_msg = f"Unmatched (closest: {matched_name} at {confidence:.0f}%)"
                    line_note = f"{item.unit_note} | {low_conf_msg}" if item.unit_note else low_conf_msg

        lines.append(
            RestockLine(
                store_id=store_id,
                raw_item_name=item.item_name,
                requested_qty=item.quantity,
                unit_note=item.unit_note,
                note=line_note,
                matched_product_id=matched_id,
                match_confidence=confidence,
                status=line_status,
            )
        )

    batch = RestockBatch(
        store_id=store_id,
        created_by_user_id=user_id,
        instruction_text=instruction_text,
        ai_provider=ai_provider,
        status="pending_review",
        lines=lines,
    )
    db.add(batch)
    db.commit()
    return (
        db.query(RestockBatch)
        .options(joinedload(RestockBatch.lines))
        .filter(RestockBatch.id == batch.id)
        .one()
    )


def resolve_unmatched_line(
    db: Session,
    *,
    store_id: uuid.UUID,
    batch_id: uuid.UUID,
    line_id: uuid.UUID,
    product_id: uuid.UUID,
) -> RestockLine:
    line = (
        db.query(RestockLine)
        .filter(
            RestockLine.id == line_id,
            RestockLine.batch_id == batch_id,
            RestockLine.store_id == store_id,
        )
        .first()
    )
    if line is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restock line not found")
    if line.status in ("approved", "rejected"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Reviewed line cannot be reassigned")

    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.store_id == store_id, Product.is_active.is_(True))
        .first()
    )
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target product not found in this store",
        )

    line.matched_product_id = product.id
    line.match_confidence = 100.0
    line.status = "pending"
    db.commit()
    db.refresh(line)
    return line


def review_restock_batch(
    db: Session,
    *,
    store_id: uuid.UUID,
    batch_id: uuid.UUID,
    reviewer_user_id: uuid.UUID,
    payload: RestockBatchReviewRequest,
) -> RestockBatch:
    batch = (
        db.query(RestockBatch)
        .options(joinedload(RestockBatch.lines))
        .filter(RestockBatch.id == batch_id, RestockBatch.store_id == store_id)
        .first()
    )
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restock batch not found")

    line_map = {line.id: line for line in batch.lines}
    now = datetime.now(timezone.utc)

    for decision in payload.decisions:
        line = line_map.get(decision.line_id)
        if line is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Restock line {decision.line_id} not found in batch",
            )

        # Idempotency guard: never re-apply stock for already approved/rejected lines
        if line.status in ("approved", "rejected"):
            continue

        if decision.action == "reject":
            line.status = "rejected"
            continue

        if line.matched_product_id is None or line.status == "unmatched":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot approve unmatched item '{line.raw_item_name}'; resolve it to a product first",
            )

        qty_to_add = decision.final_quantity or line.requested_qty

        db.execute(
            update(Product)
            .where(Product.id == line.matched_product_id, Product.store_id == store_id)
            .values(stock_qty=Product.stock_qty + qty_to_add)
        )
        updated_product = db.get(Product, line.matched_product_id)
        assert updated_product is not None

        db.add(
            StockMovement(
                store_id=store_id,
                product_id=line.matched_product_id,
                actor_user_id=reviewer_user_id,
                movement_type="restock",
                delta_qty=qty_to_add,
                balance_after=updated_product.stock_qty,
                reference_type="restock_batch",
                reference_id=batch.id,
                note=f"AI restock approved: {line.raw_item_name}",
            )
        )
        line.requested_qty = qty_to_add
        line.status = "approved"
        line.approved_at = now

    statuses = {l.status for l in batch.lines}
    if statuses == {"approved"}:
        batch.status = "approved"
    elif statuses == {"rejected"}:
        batch.status = "rejected"
    elif "approved" in statuses or "rejected" in statuses:
        batch.status = "partially_approved"
    else:
        batch.status = "pending_review"

    batch.reviewed_by_user_id = reviewer_user_id
    batch.reviewed_at = now
    db.commit()

    return (
        db.query(RestockBatch)
        .options(joinedload(RestockBatch.lines))
        .filter(RestockBatch.id == batch.id)
        .one()
    )
