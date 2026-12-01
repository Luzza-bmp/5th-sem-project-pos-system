
import uuid

from sqlalchemy import (
    String,
    Text,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    CheckConstraint,
    Uuid as UUID,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym
from sqlalchemy.sql import func

from app.database import Base


class RestockBatch(Base):
    __tablename__ = "restock_batches"

    __table_args__ = (
        UniqueConstraint(
            "id",
            "store_id",
            name="uq_restock_batch_id_store"
        ),
        CheckConstraint(
    "status IN ('pending', 'processing', 'completed', 'failed', 'pending_review', 'partially_approved', 'approved', 'rejected')",
    name="ck_restock_batch_status_valid"
),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id"),
        nullable=False
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False
    )

    created_by_user_id = synonym("created_by")
    prompt: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    instruction_text = synonym("prompt")
    ai_provider: Mapped[str] = mapped_column(String(24), nullable=False, default="fallback")
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reviewed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="pending"
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    lines = relationship("RestockLine", back_populates="batch", cascade="all, delete-orphan")
