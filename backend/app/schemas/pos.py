import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import PG_INT32_MAX, require_non_blank
from app.security import validate_http_url, validate_photo_url

MAX_CSV_CHARS = 2_000_000
MAX_PRODUCT_JSON_CHARS = 16_384
NON_NULLABLE_PRODUCT_UPDATE_FIELDS = (
    "name",
    "category",
    "unit_type",
    "unit_price",
    "cost_price",
    "low_stock_threshold",
    "is_active",
    "is_downloadable",
)


def _validate_product_json(
    value: str | None,
    *,
    field_label: str,
    require_container: bool = False,
) -> str | None:
    """Normalize blank strings to None and enforce size and valid JSON format."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_PRODUCT_JSON_CHARS:
        raise ValueError(f"{field_label} must be at most {MAX_PRODUCT_JSON_CHARS} characters")
    try:
        parsed = json.loads(cleaned)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_label} must be valid JSON") from exc
    if require_container and not isinstance(parsed, (list, dict)):
        raise ValueError(f"{field_label} must be a JSON array or object")
    return cleaned


class ProductCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    sku: str | None = Field(default=None, max_length=64)
    category: str = Field(default="General", min_length=1, max_length=80)
    unit_type: str = Field(default="pcs", min_length=1, max_length=24)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    cost_price: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    stock_qty: int = Field(default=0, ge=0, le=PG_INT32_MAX)
    low_stock_threshold: int = Field(default=5, ge=0, le=PG_INT32_MAX)
    mrp: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    photo_url: str | None = None
    variants_json: str | None = None
    metadata_json: str | None = None
    is_downloadable: bool = False
    download_url: str | None = None

    @field_validator("name", "category", "unit_type")
    @classmethod
    def require_non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("photo_url")
    @classmethod
    def check_photo_url(cls, value: str | None) -> str | None:
        return validate_photo_url(value, "photo_url")

    @field_validator("download_url")
    @classmethod
    def check_download_url(cls, value: str | None) -> str | None:
        return validate_http_url(value, "download_url")

    @field_validator("variants_json")
    @classmethod
    def check_variants_json(cls, value: str | None) -> str | None:
        return _validate_product_json(value, field_label="variants_json", require_container=True)

    @field_validator("metadata_json")
    @classmethod
    def check_metadata_json(cls, value: str | None) -> str | None:
        return _validate_product_json(value, field_label="metadata_json")


class ProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    sku: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    unit_type: str | None = Field(default=None, min_length=1, max_length=24)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    cost_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    low_stock_threshold: int | None = Field(default=None, ge=0, le=PG_INT32_MAX)
    is_active: bool | None = None
    mrp: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    photo_url: str | None = None
    variants_json: str | None = None
    metadata_json: str | None = None
    is_downloadable: bool | None = None
    download_url: str | None = None

    @field_validator("name", "category", "unit_type")
    @classmethod
    def require_non_blank_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> "ProductUpdateRequest":
        null_fields = [
            field
            for field in NON_NULLABLE_PRODUCT_UPDATE_FIELDS
            if field in self.model_fields_set and getattr(self, field) is None
        ]
        if null_fields:
            raise ValueError(f"Fields cannot be null: {', '.join(null_fields)}")
        return self

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("photo_url")
    @classmethod
    def check_photo_url(cls, value: str | None) -> str | None:
        return validate_photo_url(value, "photo_url")

    @field_validator("download_url")
    @classmethod
    def check_download_url(cls, value: str | None) -> str | None:
        return validate_http_url(value, "download_url")

    @field_validator("variants_json")
    @classmethod
    def check_variants_json(cls, value: str | None) -> str | None:
        return _validate_product_json(value, field_label="variants_json", require_container=True)

    @field_validator("metadata_json")
    @classmethod
    def check_metadata_json(cls, value: str | None) -> str | None:
        return _validate_product_json(value, field_label="metadata_json")


class StockAdjustRequest(BaseModel):
    delta_qty: int = Field(ge=-PG_INT32_MAX, le=PG_INT32_MAX)
    note: str = Field(min_length=2, max_length=240)

    @field_validator("delta_qty")
    @classmethod
    def validate_non_zero_delta(cls, value: int) -> int:
        if value == 0:
            raise ValueError("delta_qty must be non-zero")
        return value

    @field_validator("note")
    @classmethod
    def validate_non_blank_note(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("note must contain at least 2 non-whitespace characters")
        return cleaned


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    name: str
    sku: str | None
    category: str
    unit_type: str
    unit_price: Decimal
    cost_price: Decimal
    stock_qty: int
    low_stock_threshold: int
    is_active: bool
    mrp: Decimal | None = None
    photo_url: str | None = None
    variants_json: str | None = None
    metadata_json: str | None = None
    is_downloadable: bool = False
    download_url: str | None = None
    created_at: datetime

    @field_validator("cost_price", mode="before")
    @classmethod
    def default_null_cost_price(cls, value: Decimal | None) -> Decimal:
        return Decimal("0.00") if value is None else value


class CsvImportRequest(BaseModel):
    csv_text: str = Field(min_length=3, max_length=MAX_CSV_CHARS)


class StockCountItemInput(BaseModel):
    product_id: uuid.UUID
    counted_qty: int = Field(ge=0, le=PG_INT32_MAX)


class StockCountCreateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    items: list[StockCountItemInput] = Field(min_length=1)

    @field_validator("title")
    @classmethod
    def require_non_blank_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("title must contain at least 2 non-whitespace characters")
        return cleaned

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("items")
    @classmethod
    def reject_duplicate_product_ids(cls, items: list[StockCountItemInput]) -> list[StockCountItemInput]:
        seen: set[uuid.UUID] = set()
        for item in items:
            if item.product_id in seen:
                raise ValueError(f"Duplicate product_id '{item.product_id}' in stock count items")
            seen.add(item.product_id)
        return items


class StockCountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    title: str
    status: str
    items_json: str
    notes: str | None
    reconciled_at: datetime | None
    created_at: datetime


class StockMovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    product_id: uuid.UUID
    product_name: str | None = None
    actor_user_id: uuid.UUID | None
    actor_name: str | None = None
    movement_type: str
    delta_qty: int
    balance_after: int
    reference_type: str | None
    reference_id: uuid.UUID | None
    note: str | None
    created_at: datetime


class InvoiceItemInput(BaseModel):
    product_id: uuid.UUID
    qty: int = Field(gt=0, le=10000)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)


class CustomItemInput(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    qty: int = Field(gt=0, le=10000)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return require_non_blank(value, min_length=1, field_label="name")


class InvoiceCreateRequest(BaseModel):
    customer_name: str | None = Field(default=None, max_length=120)
    discount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    order_type: Literal["sale", "purchase"] = "sale"
    payment_method: Literal["cash", "khalti"] = "cash"
    party_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=500)
    items: list[InvoiceItemInput] = Field(default_factory=list)
    custom_items: list[CustomItemInput] = Field(default_factory=list)

    @field_validator("payment_method", mode="before")
    @classmethod
    def validate_payment_method(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class InvoiceUpdateRequest(BaseModel):
    customer_name: str | None = Field(default=None, max_length=120)
    discount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    notes: str | None = Field(default=None, max_length=500)


class InvoiceReturnRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=300)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        return require_non_blank(value, min_length=2, field_label="reason")


class InvoiceItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    product_name_snapshot: str
    unit_type_snapshot: str
    qty: int
    unit_price: Decimal
    line_total: Decimal


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    invoice_id: uuid.UUID
    provider: str
    provider_ref: str
    amount: Decimal
    status: str
    qr_payload: str | None
    checkout_url: str | None = None
    expires_at: datetime
    verified_at: datetime | None
    created_at: datetime


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    cashier_user_id: uuid.UUID | None
    invoice_number: str
    customer_name: str | None
    status: str
    order_type: str = "sale"
    payment_method: str = "cash"
    party_id: uuid.UUID | None = None
    notes: str | None = None
    return_reason: str | None = None
    custom_items_json: str | None = None
    subtotal: Decimal
    discount: Decimal
    tax_rate: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    is_tax_inclusive: bool = False
    total: Decimal
    finalized_at: datetime | None
    created_at: datetime
    items: list[InvoiceItemOut] = []
    payments: list[PaymentOut] = []


class PaymentInitiateRequest(BaseModel):
    invoice_id: uuid.UUID
    provider: Literal["khalti_test", "cash"]


class PaymentVerifyRequest(BaseModel):
    provider_ref: str = Field(min_length=3, max_length=120)
    paid_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    provider_token: str | None = None
    simulate_outcome: Literal["success", "failed", "timeout"] | None = None

    @field_validator("provider_ref")
    @classmethod
    def validate_provider_ref(cls, value: str) -> str:
        return require_non_blank(value, min_length=3, field_label="provider_ref")


class PaymentCheckResponse(BaseModel):
    status: Literal["pending", "verified", "failed", "expired", "refunded"]
    payment: PaymentOut
    invoice: InvoiceOut | None = None
    detail: str | None = None
