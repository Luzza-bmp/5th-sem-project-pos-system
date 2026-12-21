from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class ExtractedRestockItem(BaseModel):
    ai_product_name: str = Field(..., min_length=1, max_length=255)
    suggested_quantity: int = Field(..., gt=0)
    note: str | None = Field(
        default=None, description="Optional unit or context from prompt")


class GroqExtractionResult(BaseModel):
    items: list[ExtractedRestockItem]


class RestockProposalRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)


class RestockLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID | None
    ai_product_name: str
    suggested_quantity: int
    status: str
    note: str | None


class RestockBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: UUID
    prompt: str
    status: str
    lines: list[RestockLineResponse]
