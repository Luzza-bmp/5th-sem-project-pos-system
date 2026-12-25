"""Add accounting unique constraints, user PIN lockout/token_version, and revoked_tokens with RLS.

Revision ID: f8c2a4d6e9b1
Revises: e1a4c7d9b2f3
Create Date: 2026-12-25 11:59:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f8c2a4d6e9b1"
down_revision: Union[str, Sequence[str], None] = "e1a4c7d9b2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _deduplicate_accounting_defaults(conn) -> None:
    """Repoint financial_entries FKs to the earliest row and remove duplicate default rows."""
    dialect = conn.dialect.name
    if dialect == "postgresql":
        conn.execute(
            sa.text(
                """
                WITH ranked AS (
                    SELECT id,
                           FIRST_VALUE(id) OVER (
                               PARTITION BY store_id, name
                               ORDER BY created_at ASC, id ASC
                           ) AS keep_id
                    FROM public.cash_accounts
                ),
                dups AS (
                    SELECT id, keep_id FROM ranked WHERE id <> keep_id
                )
                UPDATE public.financial_entries fe
                SET cash_account_id = d.keep_id
                FROM dups d
                WHERE fe.cash_account_id = d.id;
                """
            )
        )
        conn.execute(
            sa.text(
                """
                DELETE FROM public.cash_accounts ca
                USING (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY store_id, name
                               ORDER BY created_at ASC, id ASC
                           ) AS rn
                    FROM public.cash_accounts
                ) ranked
                WHERE ca.id = ranked.id AND ranked.rn > 1;
                """
            )
        )
        conn.execute(
            sa.text(
                """
                WITH ranked AS (
                    SELECT id,
                           FIRST_VALUE(id) OVER (
                               PARTITION BY store_id, kind, name
                               ORDER BY created_at ASC, id ASC
                           ) AS keep_id
                    FROM public.ledger_categories
                ),
                dups AS (
                    SELECT id, keep_id FROM ranked WHERE id <> keep_id
                )
                UPDATE public.financial_entries fe
                SET category_id = d.keep_id
                FROM dups d
                WHERE fe.category_id = d.id;
                """
            )
        )
        conn.execute(
            sa.text(
                """
                DELETE FROM public.ledger_categories lc
                USING (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY store_id, kind, name
                               ORDER BY created_at ASC, id ASC
                           ) AS rn
                    FROM public.ledger_categories
                ) ranked
                WHERE lc.id = ranked.id AND ranked.rn > 1;
                """
            )
        )
    else:
        acc_rows = conn.execute(
            sa.text("SELECT id, store_id, name FROM cash_accounts ORDER BY created_at ASC, id ASC")
        ).fetchall()
        keep_acc: dict[tuple[str, str], str] = {}
        for row_id, store_id, name in acc_rows:
            key = (str(store_id), name)
            if key not in keep_acc:
                keep_acc[key] = row_id
            else:
                conn.execute(
                    sa.text("UPDATE financial_entries SET cash_account_id = :keep_id WHERE cash_account_id = :dup_id"),
                    {"keep_id": keep_acc[key], "dup_id": row_id},
                )
                conn.execute(sa.text("DELETE FROM cash_accounts WHERE id = :dup_id"), {"dup_id": row_id})

        cat_rows = conn.execute(
            sa.text("SELECT id, store_id, kind, name FROM ledger_categories ORDER BY created_at ASC, id ASC")
        ).fetchall()
        keep_cat: dict[tuple[str, str, str], str] = {}
        for row_id, store_id, kind, name in cat_rows:
            key = (str(store_id), kind, name)
            if key not in keep_cat:
                keep_cat[key] = row_id
            else:
                conn.execute(
                    sa.text("UPDATE financial_entries SET category_id = :keep_id WHERE category_id = :dup_id"),
                    {"keep_id": keep_cat[key], "dup_id": row_id},
                )
                conn.execute(sa.text("DELETE FROM ledger_categories WHERE id = :dup_id"), {"dup_id": row_id})


def upgrade() -> None:
    conn = op.get_bind()
    _deduplicate_accounting_defaults(conn)

    with op.batch_alter_table("cash_accounts") as batch_op:
        batch_op.create_unique_constraint("uq_cash_account_store_name", ["store_id", "name"])

    with op.batch_alter_table("ledger_categories") as batch_op:
        batch_op.create_unique_constraint("uq_ledger_category_store_kind_name", ["store_id", "kind", "name"])

    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("pin_failed_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("pin_locked_until", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index("ix_revoked_tokens_user_id", "revoked_tokens", ["user_id"])
    op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])

    if conn.dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, DELETE ON TABLE public.revoked_tokens TO pasaley_app")
        op.execute("ALTER TABLE public.revoked_tokens ENABLE ROW LEVEL SECURITY")
        op.execute(
            """
            CREATE POLICY revoked_tokens_select_own
            ON public.revoked_tokens FOR SELECT TO pasaley_app
            USING (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY revoked_tokens_insert_own
            ON public.revoked_tokens FOR INSERT TO pasaley_app
            WITH CHECK (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY revoked_tokens_delete_own
            ON public.revoked_tokens FOR DELETE TO pasaley_app
            USING (user_id = public.current_app_user_id())
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS revoked_tokens_delete_own ON public.revoked_tokens")
        op.execute("DROP POLICY IF EXISTS revoked_tokens_insert_own ON public.revoked_tokens")
        op.execute("DROP POLICY IF EXISTS revoked_tokens_select_own ON public.revoked_tokens")

    op.drop_index("ix_revoked_tokens_expires_at", table_name="revoked_tokens")
    op.drop_index("ix_revoked_tokens_user_id", table_name="revoked_tokens")
    op.drop_table("revoked_tokens")

    op.drop_column("users", "pin_locked_until")
    op.drop_column("users", "pin_failed_attempts")
    op.drop_column("users", "token_version")

    with op.batch_alter_table("ledger_categories") as batch_op:
        batch_op.drop_constraint("uq_ledger_category_store_kind_name", type_="unique")

    with op.batch_alter_table("cash_accounts") as batch_op:
        batch_op.drop_constraint("uq_cash_account_store_name", type_="unique")
