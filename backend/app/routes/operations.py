import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.invoice import Invoice
from app.models.operations import (
    AuditEvent,
    NotificationItem,
    NotificationPreference,
    RegisteredDevice,
    SupportTicket,
)
from app.models.party import Party
from app.models.product import Product

router = APIRouter(prefix="/stores/{store_id}", tags=["Operations, Audit, Sync & Support"])


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    actor_name: str
    device_name: str
    action: str
    entity_type: str
    entity_id: str | None
    summary: str
    created_at: datetime


class DeviceCreateRequest(BaseModel):
    device_name: str = Field(min_length=2, max_length=120)
    device_type: Literal["desktop", "tablet", "mobile", "pos_terminal"] = "desktop"
    sync_mode: Literal["cloud", "lan", "offline"] = "cloud"


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    device_name: str
    device_type: str
    sync_mode: str
    is_online: bool
    last_synced_at: datetime


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    category: str
    title: str
    message: str
    is_read: bool
    created_at: datetime


class NotificationPrefUpdate(BaseModel):
    transaction_alerts: bool
    stock_alerts: bool
    in_app_enabled: bool
    email_enabled: bool
    sound_enabled: bool


class SupportTicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    category: Literal["bug", "billing", "feature", "other"] = "bug"
    description: str = Field(min_length=5, max_length=2000)


class SupportTicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    subject: str
    category: str
    description: str
    status: str
    created_at: datetime


@router.get("/search")
def cross_feature_search(
    q: str = Query(min_length=1, max_length=100),
    ctx: StoreContext = Depends(require_permission("product:read")),
    db: Session = Depends(get_db),
):
    pattern = f"%{q.strip()}%"
    products = (
        db.query(Product)
        .filter(Product.store_id == ctx.store.id, or_(Product.name.ilike(pattern), Product.sku.ilike(pattern), Product.category.ilike(pattern)))
        .limit(8)
        .all()
    )
    invoices = (
        db.query(Invoice)
        .filter(Invoice.store_id == ctx.store.id, or_(Invoice.invoice_number.ilike(pattern), Invoice.customer_name.ilike(pattern)))
        .limit(8)
        .all()
    )
    parties = (
        db.query(Party)
        .filter(Party.store_id == ctx.store.id, or_(Party.name.ilike(pattern), Party.phone.ilike(pattern)))
        .limit(8)
        .all()
    )
    return {
        "products": [{"id": str(p.id), "name": p.name, "sku": p.sku, "unit_price": float(p.unit_price), "stock_qty": p.stock_qty} for p in products],
        "invoices": [{"id": str(i.id), "invoice_number": i.invoice_number, "customer_name": i.customer_name, "total": float(i.total), "status": i.status} for i in invoices],
        "parties": [{"id": str(pt.id), "name": pt.name, "party_type": pt.party_type, "phone": pt.phone} for pt in parties],
    }


@router.get("/audit")
def list_audit_events(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    device: str | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    query = db.query(AuditEvent).filter(AuditEvent.store_id == ctx.store.id)
    if device:
        query = query.filter(AuditEvent.device_name.ilike(f"%{device.strip()}%"))
    total = query.count()
    items = query.order_by(AuditEvent.created_at.desc()).offset((page - 1) * limit).limit(limit).all()
    return {
        "page": page,
        "limit": limit,
        "total": total,
        "items": [AuditEventOut.model_validate(i) for i in items],
    }


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    return db.query(RegisteredDevice).filter(RegisteredDevice.store_id == ctx.store.id).order_by(RegisteredDevice.last_synced_at.desc()).all()


@router.post("/devices", response_model=DeviceOut, status_code=status.HTTP_201_CREATED)
def register_device(
    payload: DeviceCreateRequest,
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    device = RegisteredDevice(
        store_id=ctx.store.id,
        user_id=ctx.user.id,
        device_name=payload.device_name.strip(),
        device_type=payload.device_type,
        sync_mode=payload.sync_mode,
        is_online=True,
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return device


@router.post("/devices/{device_id}/sync", response_model=DeviceOut)
def sync_device(
    device_id: uuid.UUID,
    sync_mode: Literal["cloud", "lan", "offline"] | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("pos:checkout")),
    db: Session = Depends(get_db),
):
    device = db.query(RegisteredDevice).filter(RegisteredDevice.id == device_id, RegisteredDevice.store_id == ctx.store.id).first()
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if sync_mode:
        device.sync_mode = sync_mode
    device.is_online = device.sync_mode != "offline"
    device.last_synced_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(device)
    return device


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    return (
        db.query(NotificationItem)
        .filter(NotificationItem.store_id == ctx.store.id)
        .order_by(NotificationItem.created_at.desc())
        .limit(50)
        .all()
    )


@router.post("/notifications/read-all")
def mark_all_notifications_read(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    db.query(NotificationItem).filter(NotificationItem.store_id == ctx.store.id, NotificationItem.is_read.is_(False)).update({"is_read": True})
    db.commit()
    return {"ok": True}


@router.get("/notifications/preferences", response_model=NotificationPrefUpdate)
def get_notification_preferences(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    pref = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.store_id == ctx.store.id, NotificationPreference.user_id == ctx.user.id)
        .first()
    )
    if pref is None:
        return NotificationPrefUpdate(
            transaction_alerts=True,
            stock_alerts=True,
            in_app_enabled=True,
            email_enabled=False,
            sound_enabled=True,
        )
    return NotificationPrefUpdate(
        transaction_alerts=pref.transaction_alerts,
        stock_alerts=pref.stock_alerts,
        in_app_enabled=pref.in_app_enabled,
        email_enabled=pref.email_enabled,
        sound_enabled=pref.sound_enabled,
    )


@router.put("/notifications/preferences", response_model=NotificationPrefUpdate)
def update_notification_preferences(
    payload: NotificationPrefUpdate,
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    pref = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.store_id == ctx.store.id, NotificationPreference.user_id == ctx.user.id)
        .first()
    )
    if pref is None:
        pref = NotificationPreference(store_id=ctx.store.id, user_id=ctx.user.id)
        db.add(pref)
    pref.transaction_alerts = payload.transaction_alerts
    pref.stock_alerts = payload.stock_alerts
    pref.in_app_enabled = payload.in_app_enabled
    pref.email_enabled = payload.email_enabled
    pref.sound_enabled = payload.sound_enabled
    db.commit()
    return payload


@router.get("/support/tickets", response_model=list[SupportTicketOut])
def list_support_tickets(
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    return (
        db.query(SupportTicket)
        .filter(SupportTicket.store_id == ctx.store.id)
        .order_by(SupportTicket.created_at.desc())
        .all()
    )


@router.post("/support/tickets", response_model=SupportTicketOut, status_code=status.HTTP_201_CREATED)
def create_support_ticket(
    payload: SupportTicketCreate,
    ctx: StoreContext = Depends(require_permission("reports:read")),
    db: Session = Depends(get_db),
):
    ticket = SupportTicket(
        store_id=ctx.store.id,
        user_id=ctx.user.id,
        subject=payload.subject.strip(),
        category=payload.category,
        description=payload.description.strip(),
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return ticket
