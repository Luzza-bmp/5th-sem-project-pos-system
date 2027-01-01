from decimal import Decimal
import uuid


from sqlalchemy import (
    Integer,
    Numeric,
    String,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    CheckConstraint,
    Uuid as UUID,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database import Base


class Item(Base):
    __tablename__ = "items"


    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "store_id"],
            ["invoices.id", "invoices.store_id"],
            name="fk_item_invoice_store"
        ),
        ForeignKeyConstraint(
            ["product_id", "store_id"],
            ["products.id", "products.store_id"],
            name="fk_item_product_store"
        ),
        CheckConstraint(
            "qty > 0",
            name="ck_item_quantity_positive"
        ),
        CheckConstraint(
            "unit_price >= 0",
            name="ck_item_unit_price_nonnegative"
        ),
        CheckConstraint(
            "cost_price_snapshot IS NULL OR cost_price_snapshot >= 0",
            name="ck_item_cost_price_snapshot_nonnegative"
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

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    qty: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    unit_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    product_name_snapshot: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    unit_type_snapshot: Mapped[str] = mapped_column(String(40), nullable=False, default="unit")
    cost_price_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)

    invoice = relationship("Invoice", back_populates="items")

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )


InvoiceItem = Item
