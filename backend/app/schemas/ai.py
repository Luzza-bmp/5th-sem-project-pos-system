import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ParsedRestockItem(BaseModel):
    item_name: str = Field(min_length=1, max_length=180)
    quantity: int = Field(gt=0, le=100000)
    unit_note: str | None = Field(default=None, max_length=40)


class ParsedRestockPayload(BaseModel):
    items: list[ParsedRestockItem] = Field(min_length=1)


class RestockProposeRequest(BaseModel):
    instruction_text: str = Field(min_length=3, max_length=2000)


class RestockLineResolveRequest(BaseModel):
    product_id: uuid.UUID


class RestockLineDecision(BaseModel):
    line_id: uuid.UUID
    action: Literal["approve", "reject"]
    final_quantity: int | None = Field(default=None, gt=0, le=100000)


class RestockBatchReviewRequest(BaseModel):
    decisions: list[RestockLineDecision] = Field(min_length=1)


class RestockLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    batch_id: uuid.UUID
    raw_item_name: str
    requested_qty: int
    unit_note: str | None
    note: str | None = None
    matched_product_id: uuid.UUID | None
    matched_product_name: str | None = None
    match_confidence: float
    status: str
    approved_at: datetime | None


class RestockBatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    created_by_user_id: uuid.UUID | None
    instruction_text: str
    ai_provider: str
    status: str
    reviewed_by_user_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime
    lines: list[RestockLineOut] = []
