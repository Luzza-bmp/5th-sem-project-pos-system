"""Harden invites RLS policies and column-level UPDATE grants.

Revision ID: c5f8a2e1d9b4
Revises: b4e2f7c1a8d9
Create Date: 2027-01-01 23:20:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "c5f8a2e1d9b4"
down_revision: Union[str, Sequence[str], None] = "b4e2f7c1a8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # Least-privilege column grants: invitees/owners can only mutate accepted_at and revoked_at.
        op.execute("REVOKE UPDATE ON TABLE public.invites FROM pasaley_app")
        op.execute("GRANT UPDATE (accepted_at, revoked_at) ON TABLE public.invites TO pasaley_app")

        op.execute("DROP POLICY IF EXISTS invites_update_by_invitee ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_update_by_invitee
            ON public.invites FOR UPDATE TO pasaley_app
            USING (
                lower(email) = public.current_app_user_email()
                AND revoked_at IS NULL
                AND accepted_at IS NULL
                AND expires_at > now()
            )
            WITH CHECK (
                lower(email) = public.current_app_user_email()
                AND revoked_at IS NULL
                AND accepted_at IS NOT NULL
                AND expires_at > now()
            )
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_update_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_update_owners
            ON public.invites FOR UPDATE TO pasaley_app
            USING (
                public.has_store_role(store_id, ARRAY['owner'])
                AND revoked_at IS NULL
                AND accepted_at IS NULL
            )
            WITH CHECK (
                public.has_store_role(store_id, ARRAY['owner'])
                AND revoked_at IS NOT NULL
                AND accepted_at IS NULL
            )
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS invites_update_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_update_owners
            ON public.invites FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner']))
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_update_by_invitee ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_update_by_invitee
            ON public.invites FOR UPDATE TO pasaley_app
            USING (lower(email) = public.current_app_user_email())
            WITH CHECK (lower(email) = public.current_app_user_email())
            """
        )

        op.execute("GRANT UPDATE ON TABLE public.invites TO pasaley_app")
