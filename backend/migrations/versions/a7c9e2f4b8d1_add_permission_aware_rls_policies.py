"""Add permission-aware RLS policies and has_store_permission helper.

Revision ID: a7c9e2f4b8d1
Revises: f8c2a4d6e9b1
Create Date: 2026-12-26 13:40:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "a7c9e2f4b8d1"
down_revision: Union[str, Sequence[str], None] = "f8c2a4d6e9b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.has_store_permission(
                target_store_id uuid,
                required_perm text
            )
            RETURNS boolean
            LANGUAGE plpgsql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
            DECLARE
                v_user_id uuid := public.current_app_user_id();
                v_role text;
                v_custom_text text;
                v_custom jsonb;
                v_owner_perms constant text[] := ARRAY[
                    'store:manage',
                    'staff:invite',
                    'staff:manage',
                    'devices:manage',
                    'product:read',
                    'product:write',
                    'pos:checkout',
                    'orders:manage',
                    'payment:verify',
                    'ai:propose',
                    'ai:approve',
                    'reports:read',
                    'parties:read',
                    'parties:write',
                    'accounting:read',
                    'accounting:write',
                    'audit:read'
                ];
                v_staff_grantable_perms constant text[] := ARRAY[
                    'product:read',
                    'product:write',
                    'pos:checkout',
                    'orders:manage',
                    'payment:verify',
                    'ai:propose',
                    'ai:approve',
                    'reports:read',
                    'parties:read',
                    'parties:write',
                    'accounting:read',
                    'accounting:write',
                    'audit:read'
                ];
                v_cashier_perms constant text[] := ARRAY[
                    'product:read',
                    'pos:checkout',
                    'payment:verify',
                    'reports:read',
                    'parties:read'
                ];
            BEGIN
                IF target_store_id IS NULL OR required_perm IS NULL OR v_user_id IS NULL THEN
                    RETURN false;
                END IF;

                SELECT m.role, m.custom_permissions_json
                INTO v_role, v_custom_text
                FROM public.members AS m
                WHERE m.store_id = target_store_id
                  AND m.user_id = v_user_id
                  AND m.status = 'active'
                LIMIT 1;

                IF NOT FOUND THEN
                    RETURN false;
                END IF;

                IF v_role = 'owner' THEN
                    RETURN required_perm = ANY(v_owner_perms);
                END IF;

                IF v_role = 'manager' AND required_perm = ANY(v_staff_grantable_perms) THEN
                    RETURN true;
                END IF;

                IF v_role = 'cashier' AND required_perm = ANY(v_cashier_perms) THEN
                    RETURN true;
                END IF;

                IF NOT (required_perm = ANY(v_staff_grantable_perms)) THEN
                    RETURN false;
                END IF;

                IF v_custom_text IS NULL OR pg_catalog.btrim(v_custom_text) = '' THEN
                    RETURN false;
                END IF;

                BEGIN
                    v_custom := v_custom_text::jsonb;
                EXCEPTION
                    WHEN data_exception THEN
                        RETURN false;
                END;

                IF pg_catalog.jsonb_typeof(v_custom) <> 'array' THEN
                    RETURN false;
                END IF;

                RETURN EXISTS (
                    SELECT 1
                    FROM pg_catalog.jsonb_array_elements_text(v_custom) AS elem(val)
                    WHERE elem.val = required_perm
                );
            END;
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.has_store_permission(uuid, text) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.has_store_permission(uuid, text) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.has_store_permission(uuid, text) TO pasaley_app")

        # 1. Payments: every active store member legitimately updates payment state
        op.execute("DROP POLICY IF EXISTS payments_update_members ON public.payments")
        op.execute(
            """
            CREATE POLICY payments_update_members
            ON public.payments FOR UPDATE TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )

        # 2. Invoices: every active store member legitimately updates invoice state
        op.execute("DROP POLICY IF EXISTS invoices_update_managers ON public.invoices")
        op.execute("DROP POLICY IF EXISTS invoices_update_members ON public.invoices")
        op.execute(
            """
            CREATE POLICY invoices_update_members
            ON public.invoices FOR UPDATE TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )

        # 3. Products: INSERT requires product:write; UPDATE allows product:write, pos:checkout, or ai:approve
        op.execute("DROP POLICY IF EXISTS products_insert_managers ON public.products")
        op.execute("DROP POLICY IF EXISTS products_insert_permission ON public.products")
        op.execute(
            """
            CREATE POLICY products_insert_permission
            ON public.products FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'product:write'))
            """
        )
        op.execute("DROP POLICY IF EXISTS products_update_managers ON public.products")
        op.execute("DROP POLICY IF EXISTS products_update_permission ON public.products")
        op.execute(
            """
            CREATE POLICY products_update_permission
            ON public.products FOR UPDATE TO pasaley_app
            USING (
                public.has_store_permission(store_id, 'product:write')
                OR public.has_store_permission(store_id, 'pos:checkout')
                OR public.has_store_permission(store_id, 'ai:approve')
            )
            WITH CHECK (
                public.has_store_permission(store_id, 'product:write')
                OR public.has_store_permission(store_id, 'pos:checkout')
                OR public.has_store_permission(store_id, 'ai:approve')
            )
            """
        )

        # 4. Stock movements: INSERT allows pos:checkout, product:write, or ai:approve
        op.execute("DROP POLICY IF EXISTS stock_movements_insert_managers ON public.stock_movements")
        op.execute("DROP POLICY IF EXISTS stock_movements_insert_permission ON public.stock_movements")
        op.execute(
            """
            CREATE POLICY stock_movements_insert_permission
            ON public.stock_movements FOR INSERT TO pasaley_app
            WITH CHECK (
                public.has_store_permission(store_id, 'pos:checkout')
                OR public.has_store_permission(store_id, 'product:write')
                OR public.has_store_permission(store_id, 'ai:approve')
            )
            """
        )

        # 5. Restock batches: INSERT requires ai:propose; UPDATE requires ai:approve
        op.execute("DROP POLICY IF EXISTS restock_batches_insert_managers ON public.restock_batches")
        op.execute("DROP POLICY IF EXISTS restock_batches_insert_permission ON public.restock_batches")
        op.execute(
            """
            CREATE POLICY restock_batches_insert_permission
            ON public.restock_batches FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'ai:propose'))
            """
        )
        op.execute("DROP POLICY IF EXISTS restock_batches_update_managers ON public.restock_batches")
        op.execute("DROP POLICY IF EXISTS restock_batches_update_permission ON public.restock_batches")
        op.execute(
            """
            CREATE POLICY restock_batches_update_permission
            ON public.restock_batches FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'ai:approve'))
            WITH CHECK (public.has_store_permission(store_id, 'ai:approve'))
            """
        )

        # 6. Restock lines: INSERT requires ai:propose; UPDATE requires ai:approve
        op.execute("DROP POLICY IF EXISTS restock_lines_insert_managers ON public.restock_lines")
        op.execute("DROP POLICY IF EXISTS restock_lines_insert_permission ON public.restock_lines")
        op.execute(
            """
            CREATE POLICY restock_lines_insert_permission
            ON public.restock_lines FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'ai:propose'))
            """
        )
        op.execute("DROP POLICY IF EXISTS restock_lines_update_managers ON public.restock_lines")
        op.execute("DROP POLICY IF EXISTS restock_lines_update_permission ON public.restock_lines")
        op.execute(
            """
            CREATE POLICY restock_lines_update_permission
            ON public.restock_lines FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'ai:approve'))
            WITH CHECK (public.has_store_permission(store_id, 'ai:approve'))
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS restock_lines_update_permission ON public.restock_lines")
        op.execute("DROP POLICY IF EXISTS restock_lines_insert_permission ON public.restock_lines")
        op.execute("DROP POLICY IF EXISTS restock_batches_update_permission ON public.restock_batches")
        op.execute("DROP POLICY IF EXISTS restock_batches_insert_permission ON public.restock_batches")
        op.execute("DROP POLICY IF EXISTS stock_movements_insert_permission ON public.stock_movements")
        op.execute("DROP POLICY IF EXISTS products_update_permission ON public.products")
        op.execute("DROP POLICY IF EXISTS products_insert_permission ON public.products")
        op.execute("DROP POLICY IF EXISTS invoices_update_members ON public.invoices")
        op.execute("DROP POLICY IF EXISTS payments_update_members ON public.payments")

        op.execute(
            """
            CREATE POLICY invoices_update_managers
            ON public.invoices FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY products_insert_managers
            ON public.products FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY products_update_managers
            ON public.products FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY stock_movements_insert_managers
            ON public.stock_movements FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY restock_batches_insert_managers
            ON public.restock_batches FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY restock_batches_update_managers
            ON public.restock_batches FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY restock_lines_insert_managers
            ON public.restock_lines FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
        op.execute(
            """
            CREATE POLICY restock_lines_update_managers
            ON public.restock_lines FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )

        op.execute("DROP FUNCTION IF EXISTS public.has_store_permission(uuid, text)")
