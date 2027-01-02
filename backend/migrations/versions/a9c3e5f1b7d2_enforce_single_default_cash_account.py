"""Enforce single default cash account per store via partial unique index.

Revision ID: a9c3e5f1b7d2
Revises: e4b7c2d9a1f3
Create Date: 2026-12-29 23:28:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a9c3e5f1b7d2"
down_revision: Union[str, Sequence[str], None] = "e4b7c2d9a1f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _deduplicate_default_cash_accounts(conn) -> None:
    """Keep only the earliest default cash account per store before creating unique index."""
    dialect = conn.dialect.name
    if dialect == "postgresql":
        conn.execute(
            sa.text(
                """
                WITH ranked AS (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY store_id
                               ORDER BY created_at ASC, id ASC
                           ) AS rn
                    FROM public.cash_accounts
                    WHERE is_default IS TRUE
                )
                UPDATE public.cash_accounts ca
                SET is_default = FALSE
                FROM ranked r
                WHERE ca.id = r.id AND r.rn > 1;
                """
            )
        )
    else:
        rows = conn.execute(
            sa.text(
                "SELECT id, store_id FROM cash_accounts WHERE is_default = 1 ORDER BY created_at ASC, id ASC"
            )
        ).fetchall()
        seen_stores: set[str] = set()
        for row_id, store_id in rows:
            key = str(store_id)
            if key not in seen_stores:
                seen_stores.add(key)
            else:
                conn.execute(
                    sa.text("UPDATE cash_accounts SET is_default = 0 WHERE id = :id"),
                    {"id": row_id},
                )


def upgrade() -> None:
    conn = op.get_bind()
    _deduplicate_default_cash_accounts(conn)
    op.create_index(
        "uq_cash_account_store_default",
        "cash_accounts",
        ["store_id"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE"),
        sqlite_where=sa.text("is_default = 1"),
    )


def downgrade() -> None:
    op.drop_index("uq_cash_account_store_default", table_name="cash_accounts")
