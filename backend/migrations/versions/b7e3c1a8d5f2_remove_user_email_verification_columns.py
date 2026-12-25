"""Remove email_verified and verification_code from users.

Revision ID: b7e3c1a8d5f2
Revises: d4f8b2e6a9c1
Create Date: 2026-12-16 23:20:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b7e3c1a8d5f2"
down_revision: Union[str, Sequence[str], None] = "d4f8b2e6a9c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("verification_code")
        batch_op.drop_column("email_verified")


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("email_verified", sa.Boolean(), server_default=sa.true(), nullable=False)
        )
        batch_op.add_column(
            sa.Column("verification_code", sa.String(length=16), nullable=True)
        )
