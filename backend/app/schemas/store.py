from decimal import Decimal
import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.dependencies import ALL_PERMISSIONS, OWNER_ONLY_PERMISSIONS
from app.schemas.common import require_non_blank, require_non_blank_optional
from app.security import validate_photo_url

NON_NULLABLE_STORE_UPDATE_FIELDS = (
    "name",
    "theme_color",
    "currency_code",
    "tax_rate",
    "is_tax_inclusive",
    "setup_completed",
    "timezone",
)


def _validate_iana_timezone(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("timezone must not be blank")
    if cleaned == "Asia/Kathmandu":
        return cleaned
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Invalid IANA timezone: '{cleaned}'") from exc
    return cleaned


class StoreCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    theme_color: str = Field(default="#D81B60", pattern=r"^#[0-9A-Fa-f]{6}$")
    currency_code: str = Field(default="NPR", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    address: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=30)
    business_category: str | None = Field(default=None, max_length=100)
    store_photo_url: str | None = None
    setup_completed: bool = True
    timezone: str = Field(default="Asia/Kathmandu", min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return require_non_blank(value, min_length=2, field_label="name")

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        validated = _validate_iana_timezone(value)
        assert validated is not None
        return validated

    @field_validator("store_photo_url")
    @classmethod
    def check_store_photo_url(cls, value: str | None) -> str | None:
        return validate_photo_url(value, "store_photo_url")


class StoreUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    theme_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency_code: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    address: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=30)
    business_category: str | None = Field(default=None, max_length=100)
    store_photo_url: str | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    is_tax_inclusive: bool | None = None
    setup_completed: bool | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        return require_non_blank_optional(value, min_length=2, field_label="name")

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        return _validate_iana_timezone(value)

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> "StoreUpdateRequest":
        null_fields = [
            field
            for field in NON_NULLABLE_STORE_UPDATE_FIELDS
            if field in self.model_fields_set and getattr(self, field) is None
        ]
        if null_fields:
            raise ValueError(f"Fields cannot be null: {', '.join(null_fields)}")
        return self

    @field_validator("store_photo_url")
    @classmethod
    def check_store_photo_url(cls, value: str | None) -> str | None:
        return validate_photo_url(value, "store_photo_url")


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    theme_color: str
    currency_code: str
    address: str | None
    phone: str | None
    workspace_type: str = "store"
    setup_completed: bool = True
    store_photo_url: str | None = None
    business_category: str | None = None
    tax_rate: Decimal = Decimal("0.00")
    is_tax_inclusive: bool = False
    timezone: str = "Asia/Kathmandu"
    created_at: datetime


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    permissions: list[str] = []
    custom_permissions: list[str] = []
    salary_amount: Decimal | None = None
    salary_cycle: str | None = None
    created_at: datetime


class MemberRoleUpdateRequest(BaseModel):
    role: Literal["owner", "manager", "cashier"]
    is_active: bool | None = None
    custom_permissions: list[str] | None = None
    salary_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    salary_cycle: Literal["monthly", "weekly", "daily"] | None = None

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> "MemberRoleUpdateRequest":
        null_fields = [
            field
            for field in ("role", "is_active", "salary_amount", "salary_cycle")
            if field in self.model_fields_set and getattr(self, field) is None
        ]
        if null_fields:
            raise ValueError(f"Fields cannot be null: {', '.join(null_fields)}")
        return self

    @field_validator("custom_permissions")
    @classmethod
    def validate_custom_permissions(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = sorted({p.strip() for p in value if p and p.strip()})
        unknown = [p for p in cleaned if p not in ALL_PERMISSIONS]
        if unknown:
            raise ValueError(f"Unknown permission(s): {', '.join(unknown)}")
        owner_only = [p for p in cleaned if p in OWNER_ONLY_PERMISSIONS]
        if owner_only:
            raise ValueError(
                f"Owner-only permission(s) cannot be assigned via custom_permissions: {', '.join(owner_only)}"
            )
        return cleaned


class InviteCreateRequest(BaseModel):
    email: EmailStr
    role: Literal["manager", "cashier"] = "cashier"
    expires_hours: int = Field(default=48, ge=1, le=168)


class InviteCreateResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    email: str
    role: str
    invite_token: str
    expires_at: datetime


class InviteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    email: str
    role: str
    created_by_user_id: uuid.UUID | None = None
    expires_at: datetime
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime
    status: Literal["pending", "accepted", "revoked", "expired"]


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=10)

    @field_validator("token")
    @classmethod
    def validate_token(cls, value: str) -> str:
        return require_non_blank(value, min_length=10, field_label="token")
