from decimal import Decimal
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, TypeAdapter, field_validator, model_validator
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.party import Party
from app.schemas.common import PG_INT32_MAX, escape_like_pattern, require_non_blank, require_non_blank_optional
from app.services.audit_service import log_audit

router = APIRouter(prefix="/stores/{store_id}/parties", tags=["Customers & Suppliers"])

_EMAIL_ADAPTER = TypeAdapter(EmailStr)


def _validate_optional_email(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 255:
        raise ValueError("email must be at most 255 characters")
    _EMAIL_ADAPTER.validate_python(cleaned)
    return cleaned


def _strip_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None

NON_NULLABLE_PARTY_UPDATE_FIELDS = (
    "name",
    "opening_balance",
    "receivable_balance",
    "payable_balance",
)


class PartyCreateRequest(BaseModel):
    party_type: Literal["customer", "supplier"]
    name: str = Field(min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    opening_balance: Decimal = Field(default=Decimal("0.00"), max_digits=12, decimal_places=2)
    receivable_balance: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    payable_balance: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return require_non_blank(value, min_length=1, field_label="name")

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_optional_email(value)

    @field_validator("phone", "address", "notes")
    @classmethod
    def strip_optional_fields(cls, value: str | None) -> str | None:
        return _strip_optional_str(value)


class PartyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    opening_balance: Decimal | None = Field(default=None, max_digits=12, decimal_places=2)
    receivable_balance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    payable_balance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        return require_non_blank_optional(value, min_length=1, field_label="name")

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_optional_email(value)

    @field_validator("phone", "address", "notes")
    @classmethod
    def strip_optional_fields(cls, value: str | None) -> str | None:
        return _strip_optional_str(value)

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> "PartyUpdateRequest":
        null_fields = [
            field
            for field in NON_NULLABLE_PARTY_UPDATE_FIELDS
            if field in self.model_fields_set and getattr(self, field) is None
        ]
        if null_fields:
            raise ValueError(f"Fields cannot be null: {', '.join(null_fields)}")
        return self


class PartyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    party_type: str
    name: str
    phone: str | None
    email: str | None
    address: str | None
    opening_balance: Decimal
    receivable_balance: Decimal
    payable_balance: Decimal
    notes: str | None
    created_at: datetime


class PartySummaryOut(BaseModel):
    total_receivable: Decimal
    total_payable: Decimal
    customer_count: int
    supplier_count: int


@router.get("/summary", response_model=PartySummaryOut)
def get_parties_summary(
    ctx: StoreContext = Depends(require_permission("parties:read")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(
            func.coalesce(func.sum(Party.receivable_balance), Decimal("0.00")),
            func.coalesce(func.sum(Party.payable_balance), Decimal("0.00")),
            func.coalesce(func.sum(case((Party.party_type == "customer", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Party.party_type == "supplier", 1), else_=0)), 0),
        )
        .filter(Party.store_id == ctx.store.id)
        .one()
    )
    return PartySummaryOut(
        total_receivable=Decimal(str(row[0])),
        total_payable=Decimal(str(row[1])),
        customer_count=int(row[2]),
        supplier_count=int(row[3]),
    )


@router.get("", response_model=list[PartyOut])
def list_parties(
    party_type: Literal["customer", "supplier"] | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=PG_INT32_MAX),
    ctx: StoreContext = Depends(require_permission("parties:read")),
    db: Session = Depends(get_db),
):
    query = db.query(Party).filter(Party.store_id == ctx.store.id)
    if party_type:
        query = query.filter(Party.party_type == party_type)
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip())}%"
        query = query.filter(
            or_(
                Party.name.ilike(pattern, escape="\\"),
                Party.phone.ilike(pattern, escape="\\"),
                Party.email.ilike(pattern, escape="\\"),
            )
        )
    return query.order_by(Party.name.asc(), Party.id.asc()).offset(offset).limit(limit).all()


@router.post("", response_model=PartyOut, status_code=status.HTTP_201_CREATED)
def create_party(
    payload: PartyCreateRequest,
    ctx: StoreContext = Depends(require_permission("parties:write")),
    db: Session = Depends(get_db),
):
    party = Party(
        store_id=ctx.store.id,
        party_type=payload.party_type,
        name=payload.name.strip(),
        phone=payload.phone,
        email=payload.email,
        address=payload.address,
        opening_balance=payload.opening_balance,
        receivable_balance=payload.receivable_balance,
        payable_balance=payload.payable_balance,
        notes=payload.notes,
    )
    db.add(party)
    db.flush()
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="party.create",
        entity_type=payload.party_type,
        entity_id=str(party.id),
        summary=f"Added {payload.party_type} '{party.name}'",
    )
    db.commit()
    db.refresh(party)
    return party


@router.patch("/{party_id}", response_model=PartyOut)
def update_party(
    party_id: uuid.UUID,
    payload: PartyUpdateRequest,
    ctx: StoreContext = Depends(require_permission("parties:write")),
    db: Session = Depends(get_db),
):
    party = db.query(Party).filter(Party.id == party_id, Party.store_id == ctx.store.id).first()
    if party is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Party not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(party, field, value)

    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action="party.update",
        entity_type=party.party_type,
        entity_id=str(party.id),
        summary=f"Updated {party.party_type} '{party.name}'",
    )
    db.commit()
    db.refresh(party)
    return party
