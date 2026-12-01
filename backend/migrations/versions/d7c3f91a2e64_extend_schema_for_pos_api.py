"""Extend the database schema for the POS API.

Revision ID: d7c3f91a2e64
Revises: 6917bb725011
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7c3f91a2e64"
down_revision: Union[str, Sequence[str], None] = "6917bb725011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("full_name", sa.String(length=255), server_default="", nullable=False))
    op.add_column("users", sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False))

    op.add_column("stores", sa.Column("theme_color", sa.String(length=7), server_default="#2563EB", nullable=False))
    op.add_column("stores", sa.Column("currency_code", sa.String(length=3), server_default="NPR", nullable=False))
    op.add_column("stores", sa.Column("phone", sa.String(length=30), nullable=True))

    op.add_column(
        "invites",
        sa.Column("created_by_user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=True),
    )

    op.add_column("products", sa.Column("category", sa.String(length=100), server_default="", nullable=False))
    op.add_column("products", sa.Column("unit_type", sa.String(length=40), server_default="unit", nullable=False))
    op.add_column("products", sa.Column("low_stock_threshold", sa.Integer(), server_default="5", nullable=False))

    op.add_column("invoices", sa.Column("customer_name", sa.String(length=255), nullable=True))
    op.add_column("invoices", sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("items", sa.Column("product_name_snapshot", sa.String(length=255), server_default="", nullable=False))
    op.add_column("items", sa.Column("unit_type_snapshot", sa.String(length=40), server_default="unit", nullable=False))
    op.add_column("items", sa.Column("line_total", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False))

    op.add_column("payments", sa.Column("currency_code", sa.String(length=3), server_default="NPR", nullable=False))
    op.add_column("payments", sa.Column("checkout_url", sa.String(length=2048), nullable=True))
    op.add_column("payments", sa.Column("qr_payload", sa.Text(), nullable=True))
    op.add_column("payments", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payments", sa.Column("raw_response", sa.Text(), nullable=True))

    op.add_column("stock_movements", sa.Column("balance_after", sa.Integer(), server_default="0", nullable=False))

    op.add_column("restock_batches", sa.Column("ai_provider", sa.String(length=24), server_default="fallback", nullable=False))
    op.add_column(
        "restock_batches",
        sa.Column("reviewed_by_user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.add_column("restock_batches", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("restock_lines", sa.Column("unit_note", sa.String(length=40), nullable=True))
    op.add_column("restock_lines", sa.Column("match_confidence", sa.Float(), server_default="0", nullable=False))
    op.add_column("restock_lines", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))

    op.drop_constraint("ck_invoice_status_valid", "invoices", type_="check")
    op.create_check_constraint(
        "ck_invoice_status_valid",
        "invoices",
        "status IN ('draft', 'pending_payment', 'pending', 'paid', 'cancelled', 'refunded')",
    )
    op.drop_constraint("ck_payment_status_valid", "payments", type_="check")
    op.create_check_constraint(
        "ck_payment_status_valid",
        "payments",
        "status IN ('pending', 'initiated', 'successful', 'verified', 'failed', 'expired', 'refunded')",
    )
    op.drop_constraint("ck_restock_batch_status_valid", "restock_batches", type_="check")
    op.create_check_constraint(
        "ck_restock_batch_status_valid",
        "restock_batches",
        "status IN ('pending', 'processing', 'completed', 'failed', 'pending_review', 'partially_approved', 'approved', 'rejected')",
    )
    op.drop_constraint("ck_restock_line_status_valid", "restock_lines", type_="check")
    op.create_check_constraint(
        "ck_restock_line_status_valid",
        "restock_lines",
        "status IN ('pending', 'approved', 'rejected', 'completed', 'unmatched')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_restock_line_status_valid", "restock_lines", type_="check")
    op.create_check_constraint(
        "ck_restock_line_status_valid",
        "restock_lines",
        "status IN ('pending', 'approved', 'rejected', 'completed')",
    )
    op.drop_constraint("ck_restock_batch_status_valid", "restock_batches", type_="check")
    op.create_check_constraint(
        "ck_restock_batch_status_valid",
        "restock_batches",
        "status IN ('pending', 'processing', 'completed', 'failed')",
    )
    op.drop_constraint("ck_payment_status_valid", "payments", type_="check")
    op.create_check_constraint(
        "ck_payment_status_valid",
        "payments",
        "status IN ('pending', 'successful', 'failed', 'refunded')",
    )
    op.drop_constraint("ck_invoice_status_valid", "invoices", type_="check")
    op.create_check_constraint(
        "ck_invoice_status_valid",
        "invoices",
        "status IN ('pending', 'paid', 'cancelled', 'refunded')",
    )

    for column, table in (
        ("approved_at", "restock_lines"),
        ("match_confidence", "restock_lines"),
        ("unit_note", "restock_lines"),
        ("reviewed_at", "restock_batches"),
        ("reviewed_by_user_id", "restock_batches"),
        ("ai_provider", "restock_batches"),
        ("balance_after", "stock_movements"),
        ("raw_response", "payments"),
        ("expires_at", "payments"),
        ("qr_payload", "payments"),
        ("checkout_url", "payments"),
        ("currency_code", "payments"),
        ("line_total", "items"),
        ("unit_type_snapshot", "items"),
        ("product_name_snapshot", "items"),
        ("finalized_at", "invoices"),
        ("customer_name", "invoices"),
        ("low_stock_threshold", "products"),
        ("unit_type", "products"),
        ("category", "products"),
        ("created_by_user_id", "invites"),
        ("phone", "stores"),
        ("currency_code", "stores"),
        ("theme_color", "stores"),
        ("is_active", "users"),
        ("full_name", "users"),
    ):
        op.drop_column(table, column)
