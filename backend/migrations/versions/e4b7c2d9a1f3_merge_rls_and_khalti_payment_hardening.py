"""Merge permission-aware RLS and Khalti payment hardening heads.

Revision ID: e4b7c2d9a1f3
Revises: d1e6f3a8b4c2, a3d1f8c2e4b9
Create Date: 2026-12-29 22:00:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "e4b7c2d9a1f3"
down_revision: Union[str, Sequence[str], None] = ("d1e6f3a8b4c2", "a3d1f8c2e4b9")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _replace_payment_functions(*, use_granular_permissions: bool) -> None:
    if use_granular_permissions:
        init_guard = "public.has_store_permission(p_store_id, 'pos:checkout')"
        init_err = "Access denied: caller lacks pos:checkout permission in store %"
        verify_guard = "public.has_store_permission(p_store_id, 'payment:verify')"
        verify_err = "Access denied: caller lacks payment:verify permission in store %"
    else:
        init_guard = "public.is_active_store_member(p_store_id)"
        init_err = "Access denied: caller is not an active member of store %"
        verify_guard = "public.is_active_store_member(p_store_id)"
        verify_err = "Access denied: caller is not an active member of store %"

    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION public.mark_invoice_pending_payment(
            p_store_id uuid,
            p_invoice_id uuid
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path TO 'pg_catalog', 'public'
        AS $function$
        DECLARE
            v_user_id uuid;
            v_current_status text;
        BEGIN
            v_user_id := public.current_app_user_id();
            IF v_user_id IS NULL THEN
                RAISE EXCEPTION 'Authentication required: app.current_user_id is not set'
                    USING ERRCODE = '42501';
            END IF;

            IF p_store_id IS NULL OR p_invoice_id IS NULL THEN
                RAISE EXCEPTION 'p_store_id and p_invoice_id must not be null'
                    USING ERRCODE = '22004';
            END IF;

            IF NOT {init_guard} THEN
                RAISE EXCEPTION '{init_err}',
                    p_store_id
                    USING ERRCODE = '42501';
            END IF;

            SELECT inv.status
            INTO v_current_status
            FROM public.invoices AS inv
            WHERE inv.id = p_invoice_id
              AND inv.store_id = p_store_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Invoice % not found in store %',
                    p_invoice_id, p_store_id
                    USING ERRCODE = 'P0002';
            END IF;

            IF v_current_status NOT IN ('draft', 'pending', 'pending_payment') THEN
                RAISE EXCEPTION 'Invalid invoice status transition from % to pending_payment for invoice %',
                    v_current_status, p_invoice_id
                    USING ERRCODE = 'P0001';
            END IF;

            UPDATE public.invoices
            SET status = 'pending_payment',
                updated_at = pg_catalog.now()
            WHERE id = p_invoice_id
              AND store_id = p_store_id
              AND status = v_current_status;
        END;
        $function$;
        """
    )
    op.execute("ALTER FUNCTION public.mark_invoice_pending_payment(uuid, uuid) OWNER TO postgres")
    op.execute("REVOKE ALL ON FUNCTION public.mark_invoice_pending_payment(uuid, uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.mark_invoice_pending_payment(uuid, uuid) TO pasaley_app")

    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION public.mark_payment_verified(
            p_store_id uuid,
            p_payment_id uuid,
            p_raw_response text DEFAULT NULL
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path TO 'pg_catalog', 'public'
        AS $function$
        DECLARE
            v_user_id uuid;
            v_payment_status text;
            v_payment_amount numeric(12, 2);
            v_invoice_id uuid;
            v_invoice_status text;
            v_invoice_total numeric(12, 2);
        BEGIN
            v_user_id := public.current_app_user_id();
            IF v_user_id IS NULL THEN
                RAISE EXCEPTION 'Authentication required: app.current_user_id is not set'
                    USING ERRCODE = '42501';
            END IF;

            IF p_store_id IS NULL OR p_payment_id IS NULL THEN
                RAISE EXCEPTION 'p_store_id and p_payment_id must not be null'
                    USING ERRCODE = '22004';
            END IF;

            IF NOT {verify_guard} THEN
                RAISE EXCEPTION '{verify_err}',
                    p_store_id
                    USING ERRCODE = '42501';
            END IF;

            SELECT p.status, p.amount, p.invoice_id
            INTO v_payment_status, v_payment_amount, v_invoice_id
            FROM public.payments AS p
            WHERE p.id = p_payment_id
              AND p.store_id = p_store_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Payment % not found in store %',
                    p_payment_id, p_store_id
                    USING ERRCODE = 'P0002';
            END IF;

            IF v_payment_status NOT IN ('initiated', 'pending') THEN
                RAISE EXCEPTION 'Payment % in status % cannot be marked verified',
                    p_payment_id, v_payment_status
                    USING ERRCODE = 'P0001';
            END IF;

            SELECT inv.status, inv.total
            INTO v_invoice_status, v_invoice_total
            FROM public.invoices AS inv
            WHERE inv.id = v_invoice_id
              AND inv.store_id = p_store_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Invoice % not found in store %',
                    v_invoice_id, p_store_id
                    USING ERRCODE = 'P0002';
            END IF;

            IF v_invoice_status NOT IN ('draft', 'pending', 'pending_payment') THEN
                RAISE EXCEPTION 'Invoice % in status % cannot accept verified payment',
                    v_invoice_id, v_invoice_status
                    USING ERRCODE = 'P0001';
            END IF;

            IF v_payment_amount <> v_invoice_total THEN
                RAISE EXCEPTION 'Payment amount % must exactly equal invoice total %',
                    v_payment_amount, v_invoice_total
                    USING ERRCODE = 'P0003';
            END IF;

            UPDATE public.payments
            SET status = 'verified',
                verified_at = pg_catalog.now(),
                raw_response = COALESCE(p_raw_response, raw_response)
            WHERE id = p_payment_id
              AND store_id = p_store_id
              AND status = v_payment_status;
        END;
        $function$;
        """
    )
    op.execute("ALTER FUNCTION public.mark_payment_verified(uuid, uuid, text) OWNER TO postgres")
    op.execute("REVOKE ALL ON FUNCTION public.mark_payment_verified(uuid, uuid, text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.mark_payment_verified(uuid, uuid, text) TO pasaley_app")

    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION public.finalize_verified_invoice(
            p_store_id uuid,
            p_invoice_id uuid
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path TO 'pg_catalog', 'public'
        AS $function$
        DECLARE
            v_user_id uuid;
            v_invoice_status text;
            v_order_type text;
            v_invoice_number text;
            v_invoice_total numeric(12, 2);
            v_verified_count bigint;
            v_verified_amount numeric(12, 2);
            v_item record;
            v_balance_after integer;
        BEGIN
            v_user_id := public.current_app_user_id();
            IF v_user_id IS NULL THEN
                RAISE EXCEPTION 'Authentication required: app.current_user_id is not set'
                    USING ERRCODE = '42501';
            END IF;

            IF p_store_id IS NULL OR p_invoice_id IS NULL THEN
                RAISE EXCEPTION 'p_store_id and p_invoice_id must not be null'
                    USING ERRCODE = '22004';
            END IF;

            IF NOT {verify_guard} THEN
                RAISE EXCEPTION '{verify_err}',
                    p_store_id
                    USING ERRCODE = '42501';
            END IF;

            SELECT inv.status, inv.order_type, inv.invoice_number, inv.total
            INTO v_invoice_status, v_order_type, v_invoice_number, v_invoice_total
            FROM public.invoices AS inv
            WHERE inv.id = p_invoice_id
              AND inv.store_id = p_store_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Invoice % not found in store %',
                    p_invoice_id, p_store_id
                    USING ERRCODE = 'P0002';
            END IF;

            IF v_invoice_status = 'paid' THEN
                RETURN;
            END IF;

            IF v_invoice_status = 'cancelled' THEN
                RAISE EXCEPTION 'Cancelled invoice % cannot be finalized',
                    p_invoice_id
                    USING ERRCODE = 'P0001';
            END IF;

            IF v_invoice_status NOT IN ('draft', 'pending', 'pending_payment') THEN
                RAISE EXCEPTION 'Invoice % in status % cannot be finalized',
                    p_invoice_id, v_invoice_status
                    USING ERRCODE = 'P0001';
            END IF;

            SELECT COUNT(*), COALESCE(MAX(p.amount), 0)
            INTO v_verified_count, v_verified_amount
            FROM public.payments AS p
            WHERE p.invoice_id = p_invoice_id
              AND p.store_id = p_store_id
              AND p.status = 'verified';

            IF v_verified_count = 0 THEN
                RAISE EXCEPTION 'Payment must be verified before finalizing invoice %',
                    p_invoice_id
                    USING ERRCODE = 'P0003';
            END IF;

            IF v_verified_count > 1 THEN
                RAISE EXCEPTION 'Multiple verified payments found for invoice %',
                    p_invoice_id
                    USING ERRCODE = 'P0001';
            END IF;

            IF v_verified_amount <> v_invoice_total THEN
                RAISE EXCEPTION 'Verified payment amount % must exactly equal invoice total %',
                    v_verified_amount, v_invoice_total
                    USING ERRCODE = 'P0003';
            END IF;

            IF v_order_type NOT IN ('sale', 'purchase') THEN
                RAISE EXCEPTION 'Unsupported order_type % for invoice %',
                    v_order_type, p_invoice_id
                    USING ERRCODE = 'P0001';
            END IF;

            FOR v_item IN
                SELECT it.product_id, it.qty, it.product_name_snapshot
                FROM public.items AS it
                WHERE it.invoice_id = p_invoice_id
                  AND it.store_id = p_store_id
                ORDER BY it.product_id::text
            LOOP
                IF v_order_type = 'purchase' THEN
                    UPDATE public.products
                    SET stock = stock + v_item.qty,
                        updated_at = pg_catalog.now()
                    WHERE id = v_item.product_id
                      AND store_id = p_store_id
                    RETURNING stock INTO v_balance_after;

                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'Product % not found in store %',
                            v_item.product_id, p_store_id
                            USING ERRCODE = 'P0002';
                    END IF;

                    INSERT INTO public.stock_movements (
                        id,
                        store_id,
                        product_id,
                        created_by,
                        movement_type,
                        quantity_change,
                        balance_after,
                        reference_type,
                        reference_id,
                        note,
                        created_at
                    ) VALUES (
                        pg_catalog.gen_random_uuid(),
                        p_store_id,
                        v_item.product_id,
                        v_user_id,
                        'restock',
                        v_item.qty,
                        v_balance_after,
                        'invoice',
                        p_invoice_id,
                        'Purchase ' || v_invoice_number,
                        pg_catalog.now()
                    );
                ELSIF v_order_type = 'sale' THEN
                    UPDATE public.products
                    SET stock = stock - v_item.qty,
                        updated_at = pg_catalog.now()
                    WHERE id = v_item.product_id
                      AND store_id = p_store_id
                      AND stock >= v_item.qty
                    RETURNING stock INTO v_balance_after;

                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'Insufficient stock for % during checkout',
                            v_item.product_name_snapshot
                            USING ERRCODE = 'P0004';
                    END IF;

                    INSERT INTO public.stock_movements (
                        id,
                        store_id,
                        product_id,
                        created_by,
                        movement_type,
                        quantity_change,
                        balance_after,
                        reference_type,
                        reference_id,
                        note,
                        created_at
                    ) VALUES (
                        pg_catalog.gen_random_uuid(),
                        p_store_id,
                        v_item.product_id,
                        v_user_id,
                        'sale',
                        -v_item.qty,
                        v_balance_after,
                        'invoice',
                        p_invoice_id,
                        'Sale ' || v_invoice_number,
                        pg_catalog.now()
                    );
                END IF;
            END LOOP;

            UPDATE public.invoices
            SET status = 'paid',
                finalized_at = pg_catalog.now(),
                updated_at = pg_catalog.now()
            WHERE id = p_invoice_id
              AND store_id = p_store_id
              AND status = v_invoice_status;
        END;
        $function$;
        """
    )
    op.execute("ALTER FUNCTION public.finalize_verified_invoice(uuid, uuid) OWNER TO postgres")
    op.execute("REVOKE ALL ON FUNCTION public.finalize_verified_invoice(uuid, uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.finalize_verified_invoice(uuid, uuid) TO pasaley_app")


def upgrade() -> None:
    """Re-assert hardened payments RLS regardless of branch merge order and tighten RPC permissions."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_one_verified_per_invoice
            ON public.payments (invoice_id)
            WHERE status = 'verified';
            """
        )

        op.execute("REVOKE UPDATE ON TABLE public.payments FROM pasaley_app")
        op.execute("GRANT UPDATE (status, raw_response) ON TABLE public.payments TO pasaley_app")

        op.execute("DROP POLICY IF EXISTS payments_insert_members ON public.payments")
        op.execute(
            """
            CREATE POLICY payments_insert_members
            ON public.payments
            FOR INSERT
            TO pasaley_app
            WITH CHECK (
                public.is_active_store_member(store_id)
                AND status IN ('pending', 'initiated')
                AND verified_at IS NULL
            );
            """
        )

        op.execute("DROP POLICY IF EXISTS payments_update_members ON public.payments")
        op.execute(
            """
            CREATE POLICY payments_update_members
            ON public.payments
            FOR UPDATE
            TO pasaley_app
            USING (
                public.is_active_store_member(store_id)
                AND status IN ('pending', 'initiated')
            )
            WITH CHECK (
                public.is_active_store_member(store_id)
                AND status IN ('pending', 'initiated', 'failed', 'expired')
            );
            """
        )

        _replace_payment_functions(use_granular_permissions=True)


def downgrade() -> None:
    """Restore is_active_store_member guards on payment SECURITY DEFINER functions."""
    if op.get_bind().dialect.name == "postgresql":
        _replace_payment_functions(use_granular_permissions=False)
