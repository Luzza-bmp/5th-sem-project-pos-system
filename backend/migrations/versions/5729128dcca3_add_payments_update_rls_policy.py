
"""add payments update rls policy

Revision ID: 5729128dcca3
Revises: f8c2a4d6e9b1
Create Date: 2026-12-26 14:08:57.898658
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5729128dcca3'
down_revision: Union[str, Sequence[str], None] = 'f8c2a4d6e9b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Allow active store members to update payment records."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS payments_update_members ON public.payments;")
        op.execute("""
            CREATE POLICY payments_update_members
            ON public.payments
            FOR UPDATE
            TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id));
        """)


def downgrade() -> None:
    """Remove the payments update policy."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            DROP POLICY IF EXISTS payments_update_members
            ON public.payments;
        """)
