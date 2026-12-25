from decimal import Decimal
import uuid


from sqlalchemy import (
    String,
    Text,
    Numeric,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    CheckConstraint,
    Uuid as UUID,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym
from sqlalchemy.sql import func

from app.database import Base


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "store_id"],
            ["invoices.id", "invoices.store_id"],
            name="fk_payment_invoice_store"
        ),
        CheckConstraint(
            "amount >= 0",
            name="ck_payment_amount_nonnegative"
        ),
        CheckConstraint(
    "status IN ('pending', 'initiated', 'successful', 'verified', 'failed', 'expired', 'refunded')",
    name="ck_payment_status_valid"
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

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),

        nullable=False
    )

    provider_ref: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    payment_method: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    provider = synonym("payment_method")
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    checkout_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    qr_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)

    invoice = relationship("Invoice", back_populates="payments")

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

    verified_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
