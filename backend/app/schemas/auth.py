import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.security import validate_password_strength


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return validate_password_strength(value)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=20)


class RefreshRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=16)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return validate_password_strength(value)


class EmailRequest(BaseModel):
    email: EmailStr


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return validate_password_strength(value)


class MessageResponse(BaseModel):
    message: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    phone: str | None = None
    is_active: bool
    is_verified: bool = False
    app_lock_enabled: bool = False
    last_login_at: datetime | None = None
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
    address: str | None = None
    phone: str | None = None
    business_category: str | None = None
    tax_rate: Decimal = Decimal("0.00")
    is_tax_inclusive: bool = False
    timezone: str = "Asia/Kathmandu"
    permissions: list[str] = []


class PinSetupRequest(BaseModel):
    pin: str | None = Field(default=None, min_length=4, max_length=8)
    app_lock_enabled: bool = True
    current_password: str | None = Field(default=None, min_length=1, max_length=72)
    current_pin: str | None = Field(default=None, min_length=4, max_length=8)


class PinVerifyRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=8)


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)


class AuthResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    message: str | None = None
    user: UserOut
    stores: list[StoreMembershipSummary] = []
