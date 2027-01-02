import uuid
from sqlalchemy.orm import Session

from app.models.member import Member
from app.models.operations import AuditEvent, NotificationItem, NotificationPreference
from app.models.user import User


def resolve_actor_name(
    db: Session,
    actor_user_id: uuid.UUID | None,
    actor_name: str | None = None,
) -> str:
    """Resolve a human-readable actor name from explicit input or the Users table."""
    if isinstance(actor_name, str) and actor_name.strip():
        return actor_name.strip()
    if actor_user_id is not None:
        user = db.get(User, actor_user_id)
        if user is not None:
            resolved = (user.full_name or user.email or "").strip()
            if resolved:
                return resolved
    return "System"


def log_audit(
    db: Session,
    *,
    store_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    actor_name: str,
    action: str,
    entity_type: str,
    summary: str,
    entity_id: str | None = None,
    device_name: str = "Web Browser",
) -> AuditEvent:
    event = AuditEvent(
        store_id=store_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        device_name=device_name,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
    )
    db.add(event)
    return event


CATEGORY_PREF_FIELDS: dict[str, str] = {
    "transaction": "transaction_alerts",
    "stock": "stock_alerts",
}


def _category_enabled_for_pref(pref: NotificationPreference | None, category: str) -> bool:
    if pref is None:
        return True
    if not pref.in_app_enabled:
        return False
    pref_field = CATEGORY_PREF_FIELDS.get(category)
    if pref_field is None:
        return True
    return bool(getattr(pref, pref_field))


def _should_create_notification(db: Session, *, store_id: uuid.UUID, category: str) -> bool:
    """Return True if at least one active store member has this alert category enabled."""
    active_member_ids = [
        row[0]
        for row in db.query(Member.user_id)
        .filter(Member.store_id == store_id, Member.status == "active")
        .all()
    ]
    prefs = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.store_id == store_id)
        .all()
    )
    if active_member_ids:
        prefs_by_user = {p.user_id: p for p in prefs}
        return any(
            _category_enabled_for_pref(prefs_by_user.get(uid), category)
            for uid in active_member_ids
        )
    if not prefs:
        return True
    return any(_category_enabled_for_pref(p, category) for p in prefs)


def create_notification(
    db: Session,
    *,
    store_id: uuid.UUID,
    category: str,
    title: str,
    message: str,
) -> NotificationItem | None:
    # NotificationItem is store-scoped while NotificationPreference is per (store_id, user_id).
    # Suppress creation when no active store member wants this alert; GET /notifications also
    # filters per-user so opted-out members in multi-user stores never see muted categories.
    if not _should_create_notification(db, store_id=store_id, category=category):
        return None
    item = NotificationItem(
        store_id=store_id,
        category=category,
        title=title,
        message=message,
    )
    db.add(item)
    return item


def notify_low_stock_if_needed(
    db: Session,
    *,
    store_id: uuid.UUID,
    product_name: str,
    stock_qty: int,
    low_stock_threshold: int,
    unit_type: str,
    context: str | None = None,
) -> NotificationItem | None:
    """Create a stock notification when stock_qty is at or below low_stock_threshold."""
    if stock_qty > low_stock_threshold:
        return None
    title = "Low Stock Alert" if stock_qty > 0 else "Out of Stock Alert"
    suffix = f" ({context})" if context else ""
    message = f"{product_name} is at {stock_qty} {unit_type}{suffix}."
    return create_notification(
        db,
        store_id=store_id,
        category="stock",
        title=title,
        message=message,
    )
