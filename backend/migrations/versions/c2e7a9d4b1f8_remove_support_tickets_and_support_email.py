"""Remove support_tickets table and stores.support_email column.

Revision ID: c2e7a9d4b1f8
Revises: a1c4e9b2d7f0
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2e7a9d4b1f8"
down_revision: Union[str, Sequence[str], None] = "a1c4e9b2d7f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS support_tickets_update_members ON public.support_tickets")
        op.execute("DROP POLICY IF EXISTS support_tickets_insert_members ON public.support_tickets")
        op.execute("DROP POLICY IF EXISTS support_tickets_select_members ON public.support_tickets")

    op.drop_index("ix_support_tickets_store_id", table_name="support_tickets")
    op.drop_table("support_tickets")

    with op.batch_alter_table("stores") as batch_op:
        batch_op.drop_column("support_email")


def downgrade() -> None:
    with op.batch_alter_table("stores") as batch_op:
        batch_op.add_column(sa.Column("support_email", sa.String(length=255), nullable=True))

    op.create_table(
        "support_tickets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=60), server_default="bug", nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="open", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_support_tickets_store_id", "support_tickets", ["store_id"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE public.support_tickets TO pasaley_app")
        op.execute("ALTER TABLE public.support_tickets ENABLE ROW LEVEL SECURITY")
        op.execute(
            """
            CREATE POLICY support_tickets_select_members
            ON public.support_tickets FOR SELECT TO pasaley_app
            USING (public.is_active_store_member(store_id))
            """
        )
        op.execute(
            """
            CREATE POLICY support_tickets_insert_members
            ON public.support_tickets FOR INSERT TO pasaley_app
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )
        op.execute(
            """
            CREATE POLICY support_tickets_update_members
            ON public.support_tickets FOR UPDATE TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )
