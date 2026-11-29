import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class StoreCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    theme_color: str = Field(default="#FF8E00", pattern=r"^#[0-9A-Fa-f]{6}$")
    currency_code: str = Field(default="NPR", min_length=3, max_length=8)
    address: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    theme_color: str
    currency_code: str
    address: str | None
    phone: str | None
    created_at: datetime


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class MemberRoleUpdateRequest(BaseModel):
    role: Literal["owner", "manager", "cashier"]
    is_active: bool = True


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


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=10)
