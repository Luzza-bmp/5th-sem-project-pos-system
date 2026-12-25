"""Add refresh_tokens table and users.last_login_at.

Revision ID: e8a1c4b9f210
Revises: d7c3f91a2e64
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e8a1c4b9f210"
down_revision: Union[str, Sequence[str], None] = "d7c3f91a2e64"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE public.refresh_tokens TO pasaley_app")
        op.execute("ALTER TABLE public.refresh_tokens ENABLE ROW LEVEL SECURITY")
        op.execute(
            """
            CREATE POLICY refresh_tokens_select_own
            ON public.refresh_tokens FOR SELECT TO pasaley_app
            USING (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY refresh_tokens_insert_own
            ON public.refresh_tokens FOR INSERT TO pasaley_app
            WITH CHECK (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY refresh_tokens_update_own
            ON public.refresh_tokens FOR UPDATE TO pasaley_app
            USING (user_id = public.current_app_user_id())
            WITH CHECK (user_id = public.current_app_user_id())
            """
        )


def downgrade() -> None:
    op.drop_index("ix_refresh_tokens_token_hash", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_column("users", "last_login_at")
