"""Add users.is_verified and action_tokens table with PostgreSQL RLS.

Revision ID: e1a4c7d9b2f3
Revises: b7e3c1a8d5f2
Create Date: 2026-12-21 20:20:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e1a4c7d9b2f3"
down_revision: Union[str, Sequence[str], None] = "b7e3c1a8d5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing users default to verified=true so current accounts are not locked out;
    # server_default is then switched to false for newly created accounts.
    op.add_column(
        "users",
        sa.Column("is_verified", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "is_verified",
            existing_type=sa.Boolean(),
            server_default=sa.false(),
            existing_nullable=False,
        )

    op.create_table(
        "action_tokens",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_action_tokens_user_id", "action_tokens", ["user_id"])
    op.create_index("ix_action_tokens_purpose", "action_tokens", ["purpose"])
    op.create_index("ix_action_tokens_token_hash", "action_tokens", ["token_hash"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE public.action_tokens TO pasaley_app")
        op.execute("ALTER TABLE public.action_tokens ENABLE ROW LEVEL SECURITY")
        op.execute(
            """
            CREATE POLICY action_tokens_select_own
            ON public.action_tokens FOR SELECT TO pasaley_app
            USING (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY action_tokens_insert_own
            ON public.action_tokens FOR INSERT TO pasaley_app
            WITH CHECK (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY action_tokens_update_own
            ON public.action_tokens FOR UPDATE TO pasaley_app
            USING (user_id = public.current_app_user_id())
            WITH CHECK (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.lookup_action_token_user_id(
                p_token_hash varchar,
                p_purpose varchar
            )
            RETURNS uuid
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT user_id
                FROM public.action_tokens
                WHERE token_hash = p_token_hash
                  AND purpose = p_purpose
                LIMIT 1;
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.lookup_action_token_user_id(varchar, varchar) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.lookup_action_token_user_id(varchar, varchar) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.lookup_action_token_user_id(varchar, varchar) TO pasaley_app")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.lookup_action_token_user_id(varchar, varchar)")
        op.execute("DROP POLICY IF EXISTS action_tokens_update_own ON public.action_tokens")
        op.execute("DROP POLICY IF EXISTS action_tokens_insert_own ON public.action_tokens")
        op.execute("DROP POLICY IF EXISTS action_tokens_select_own ON public.action_tokens")
        op.execute("REVOKE SELECT, INSERT, UPDATE ON TABLE public.action_tokens FROM pasaley_app")

    op.drop_index("ix_action_tokens_token_hash", table_name="action_tokens")
    op.drop_index("ix_action_tokens_purpose", table_name="action_tokens")
    op.drop_index("ix_action_tokens_user_id", table_name="action_tokens")
    op.drop_table("action_tokens")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("is_verified")
