from uuid import UUID
from pydantic import BaseModel, Field


class ExtractedRestockItem(BaseModel):
    raw_name: str = Field(..., min_length=1,
                          description="Product name extracted from text")
    quantity: int = Field(..., gt=0, description="Positive restock quantity")


class GroqExtractionResult(BaseModel):
    items: list[ExtractedRestockItem]


class RestockProposalRequest(BaseModel):
    raw_text: str = Field(..., min_length=3, max_length=2000)


class MatchedRestockLine(BaseModel):
    raw_name: str
    quantity: int
    product_id: UUID | None = None
    matched_product_name: str | None = None
    confidence_score: float = 0.0
