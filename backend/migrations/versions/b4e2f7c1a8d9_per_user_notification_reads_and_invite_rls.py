"""Add per-user notification_reads table and allow clearing custom permissions on invite role change.

Revision ID: b4e2f7c1a8d9
Revises: a9c3e5f1b7d2
Create Date: 2026-12-30 00:52:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b4e2f7c1a8d9"
down_revision: Union[str, Sequence[str], None] = "a9c3e5f1b7d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "notification_reads",
        sa.Column(
            "notification_id",
            sa.Uuid(),
            sa.ForeignKey("notification_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("stores.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "read_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_notification_reads_store_id", "notification_reads", ["store_id"])
    op.create_index("ix_notification_reads_store_user", "notification_reads", ["store_id", "user_id"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE public.notification_reads ENABLE ROW LEVEL SECURITY")
        op.execute("GRANT SELECT, INSERT ON TABLE public.notification_reads TO pasaley_app")
        op.execute(
            """
            CREATE POLICY notification_reads_select_own
            ON public.notification_reads FOR SELECT TO pasaley_app
            USING (
                public.is_active_store_member(store_id)
                AND user_id = public.current_app_user_id()
            )
            """
        )
        op.execute(
            """
            CREATE POLICY notification_reads_insert_own
            ON public.notification_reads FOR INSERT TO pasaley_app
            WITH CHECK (
                public.is_active_store_member(store_id)
                AND user_id = public.current_app_user_id()
            )
            """
        )

        op.execute("DROP POLICY IF EXISTS members_update_via_invite ON public.members")
        op.execute(
            """
            CREATE POLICY members_update_via_invite
            ON public.members FOR UPDATE TO pasaley_app
            USING (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store(store_id)
            )
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store_role(store_id, role)
                AND (
                    public.member_custom_permissions_unchanged(store_id, custom_permissions_json)
                    OR custom_permissions_json IS NULL
                    OR custom_permissions_json = '[]'
                )
            )
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS members_update_via_invite ON public.members")
        op.execute(
            """
            CREATE POLICY members_update_via_invite
            ON public.members FOR UPDATE TO pasaley_app
            USING (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store(store_id)
            )
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store_role(store_id, role)
                AND public.member_custom_permissions_unchanged(store_id, custom_permissions_json)
            )
            """
        )
        op.execute("DROP POLICY IF EXISTS notification_reads_insert_own ON public.notification_reads")
        op.execute("DROP POLICY IF EXISTS notification_reads_select_own ON public.notification_reads")
        op.execute("REVOKE ALL ON TABLE public.notification_reads FROM pasaley_app")

    op.drop_index("ix_notification_reads_store_user", table_name="notification_reads")
    op.drop_index("ix_notification_reads_store_id", table_name="notification_reads")
    op.drop_table("notification_reads")
