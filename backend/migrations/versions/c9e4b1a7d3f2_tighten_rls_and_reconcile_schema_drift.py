"""Tighten RLS policies, add products DELETE RLS, and reconcile schema drift.

Revision ID: c9e4b1a7d3f2
Revises: a7c9e2f4b8d1
Create Date: 2026-12-26 17:55:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c9e4b1a7d3f2"
down_revision: Union[str, Sequence[str], None] = "a7c9e2f4b8d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _deduplicate_notification_preferences(conn) -> None:
    """Keep one notification_preferences row per (store_id, user_id) before adding unique constraint."""
    if conn.dialect.name == "postgresql":
        conn.execute(
            sa.text(
                """
                DELETE FROM public.notification_preferences np
                USING (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY store_id, user_id
                               ORDER BY id ASC
                           ) AS rn
                    FROM public.notification_preferences
                ) ranked
                WHERE np.id = ranked.id AND ranked.rn > 1;
                """
            )
        )
    else:
        rows = conn.execute(
            sa.text("SELECT id, store_id, user_id FROM notification_preferences ORDER BY id ASC")
        ).fetchall()
        seen: set[tuple[str, str]] = set()
        for row_id, store_id, user_id in rows:
            key = (str(store_id), str(user_id))
            if key in seen:
                conn.execute(
                    sa.text("DELETE FROM notification_preferences WHERE id = :dup_id"),
                    {"dup_id": row_id},
                )
            else:
                seen.add(key)


def upgrade() -> None:
    conn = op.get_bind()

    # 1. Reconcile M-14 schema drift
    _deduplicate_notification_preferences(conn)
    with op.batch_alter_table("notification_preferences") as batch_op:
        batch_op.create_unique_constraint(
            "uq_notification_preferences_store_user",
            ["store_id", "user_id"],
        )

    with op.batch_alter_table("invoices") as batch_op:
        batch_op.drop_constraint("ck_invoice_amounts_nonnegative", type_="check")
        batch_op.create_check_constraint(
            "ck_invoice_amounts_nonnegative",
            "subtotal >= 0 AND discount >= 0 AND tax_amount >= 0 AND total >= 0",
        )

    if conn.dialect.name == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conrelid = 'public.invoices'::regclass
                      AND conname = 'invoices_party_id_fkey'
                ) THEN
                    ALTER TABLE public.invoices
                        ADD CONSTRAINT invoices_party_id_fkey
                        FOREIGN KEY (party_id) REFERENCES public.parties(id);
                END IF;
            END $$;
            """
        )

        # 2. H-06: Grant DELETE on products and add permission-aware DELETE RLS policy
        op.execute("GRANT DELETE ON TABLE public.products TO pasaley_app")
        op.execute("DROP POLICY IF EXISTS products_delete_permitted ON public.products")
        op.execute(
            """
            CREATE POLICY products_delete_permitted
            ON public.products FOR DELETE TO pasaley_app
            USING (public.has_store_permission(store_id, 'product:write'))
            """
        )

        # 3. L-06: Tighten stores, members, and invites RLS policies to owner-only
        op.execute("DROP POLICY IF EXISTS stores_update_managers ON public.stores")
        op.execute("DROP POLICY IF EXISTS stores_update_owners ON public.stores")
        op.execute(
            """
            CREATE POLICY stores_update_owners
            ON public.stores FOR UPDATE TO pasaley_app
            USING (public.has_store_role(id, ARRAY['owner']))
            WITH CHECK (public.has_store_role(id, ARRAY['owner']))
            """
        )

        op.execute("DROP POLICY IF EXISTS members_update_managers ON public.members")
        op.execute("DROP POLICY IF EXISTS members_update_owners ON public.members")
        op.execute(
            """
            CREATE POLICY members_update_owners
            ON public.members FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner']))
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_insert_managers ON public.invites")
        op.execute("DROP POLICY IF EXISTS invites_insert_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_insert_owners
            ON public.invites FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner']))
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_select_managers ON public.invites")
        op.execute("DROP POLICY IF EXISTS invites_select_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_select_owners
            ON public.invites FOR SELECT TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner']))
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_update_managers ON public.invites")
        op.execute("DROP POLICY IF EXISTS invites_update_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_update_owners
            ON public.invites FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner']))
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # Note: Do not drop invoices_party_id_fkey because it was originally introduced in f3b9d2c1a4e5.
        op.execute("DROP POLICY IF EXISTS invites_update_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_update_managers
            ON public.invites FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_select_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_select_managers
            ON public.invites FOR SELECT TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )

        op.execute("DROP POLICY IF EXISTS invites_insert_owners ON public.invites")
        op.execute(
            """
            CREATE POLICY invites_insert_managers
            ON public.invites FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )

        op.execute("DROP POLICY IF EXISTS members_update_owners ON public.members")
        op.execute(
            """
            CREATE POLICY members_update_managers
            ON public.members FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )

        op.execute("DROP POLICY IF EXISTS stores_update_owners ON public.stores")
        op.execute(
            """
            CREATE POLICY stores_update_managers
            ON public.stores FOR UPDATE TO pasaley_app
            USING (public.has_store_role(id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(id, ARRAY['owner', 'manager']))
            """
        )

        op.execute("DROP POLICY IF EXISTS products_delete_permitted ON public.products")
        op.execute("REVOKE DELETE ON TABLE public.products FROM pasaley_app")

    with op.batch_alter_table("invoices") as batch_op:
        batch_op.drop_constraint("ck_invoice_amounts_nonnegative", type_="check")
        batch_op.create_check_constraint(
            "ck_invoice_amounts_nonnegative",
            "subtotal >= 0 AND discount >= 0 AND total >= 0",
        )

    with op.batch_alter_table("notification_preferences") as batch_op:
        batch_op.drop_constraint("uq_notification_preferences_store_user", type_="unique")
