import uuid
from sqlalchemy.orm import Session

from app.models.operations import AuditEvent, NotificationItem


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


def create_notification(
    db: Session,
    *,
    store_id: uuid.UUID,
    category: str,
    title: str,
    message: str,
) -> NotificationItem:
    item = NotificationItem(
        store_id=store_id,
        category=category,
        title=title,
        message=message,
    )
    db.add(item)
    return item
