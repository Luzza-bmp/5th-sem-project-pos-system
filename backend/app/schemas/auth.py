import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    phone: str | None = None
    is_active: bool
    email_verified: bool = True
    app_lock_enabled: bool = False
    created_at: datetime


class StoreMembershipSummary(BaseModel):
    store_id: uuid.UUID
    store_name: str
    theme_color: str
    currency_code: str
    role: str
    workspace_type: str = "store"
    setup_completed: bool = True
    store_photo_url: str | None = None
    support_email: str | None = None
    permissions: list[str] = []


class EmailVerifyRequest(BaseModel):
    code: str = Field(min_length=4, max_length=16)


class PinSetupRequest(BaseModel):
    pin: str | None = Field(default=None, min_length=4, max_length=8)
    app_lock_enabled: bool = True


class PinVerifyRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=8)


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    stores: list[StoreMembershipSummary] = []
