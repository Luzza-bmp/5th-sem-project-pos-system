"""Add tax fields to stores and invoices.

Revision ID: a1c4e9b2d7f0
Revises: f3b9d2c1a4e5
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1c4e9b2d7f0"
down_revision: Union[str, Sequence[str], None] = "f3b9d2c1a4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "stores",
        sa.Column("is_tax_inclusive", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "invoices",
        sa.Column("tax_rate", sa.Numeric(precision=5, scale=2), server_default="0.00", nullable=False),
    )
    op.add_column(
        "invoices",
        sa.Column("tax_amount", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
    )
    op.add_column(
        "invoices",
        sa.Column("is_tax_inclusive", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("invoices", "is_tax_inclusive")
    op.drop_column("invoices", "tax_amount")
    op.drop_column("invoices", "tax_rate")
    op.drop_column("stores", "is_tax_inclusive")
