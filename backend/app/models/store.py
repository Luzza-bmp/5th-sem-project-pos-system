
from decimal import Decimal
import uuid

from sqlalchemy import Boolean, Numeric, String, Text, DateTime, Uuid as UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.database import Base


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    address: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    theme_color: Mapped[str] = mapped_column(String(7), nullable=False, default="#2563EB")
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    workspace_type: Mapped[str] = mapped_column(String(30), nullable=False, default="store")
    setup_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    store_photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    is_tax_inclusive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kathmandu")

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
