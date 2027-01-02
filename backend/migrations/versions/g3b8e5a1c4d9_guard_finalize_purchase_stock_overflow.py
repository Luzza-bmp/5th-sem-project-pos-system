"""Guard finalize_verified_invoice purchase stock increments against int32 overflow.

Revision ID: g3b8e5a1c4d9
Revises: f2a9c4d7e1b8
Create Date: 2027-01-02 09:20:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "g3b8e5a1c4d9"
down_revision: Union[str, Sequence[str], None] = "f2a9c4d7e1b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect != "postgresql":
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.finalize_verified_invoice(p_store_id uuid, p_invoice_id uuid)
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
            v_raw_method text;
            v_normalized_method text;
            v_item record;
            v_balance_after integer;
            v_cash_account_id uuid;
            v_cash_balance numeric(12, 2);
            v_cash_delta numeric(12, 2);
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

            IF NOT public.has_store_permission(p_store_id, 'payment:verify') THEN
                RAISE EXCEPTION 'Access denied: caller lacks payment:verify permission in store %',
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

            SELECT COUNT(*), COALESCE(MAX(p.amount), 0), MAX(p.payment_method)
            INTO v_verified_count, v_verified_amount, v_raw_method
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

            v_normalized_method := lower(trim(COALESCE(v_raw_method, 'cash')));
            IF v_normalized_method IN ('khalti_test', 'khalti') THEN
                v_normalized_method := 'khalti';
            ELSIF v_normalized_method = '' THEN
                v_normalized_method := 'cash';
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
                      AND stock <= 2147483647 - v_item.qty
                    RETURNING stock INTO v_balance_after;

                    IF NOT FOUND THEN
                        PERFORM 1
                        FROM public.products
                        WHERE id = v_item.product_id
                          AND store_id = p_store_id;

                        IF NOT FOUND THEN
                            RAISE EXCEPTION 'Product % not found in store %',
                                v_item.product_id, p_store_id
                                USING ERRCODE = 'P0002';
                        END IF;

                        RAISE EXCEPTION 'Stock quantity overflow for %',
                            v_item.product_name_snapshot
                            USING ERRCODE = 'P0006';
                    END IF;

                    INSERT INTO public.stock_movements (
                        id, store_id, product_id, created_by, movement_type,
                        quantity_change, balance_after, reference_type, reference_id, note, created_at
                    ) VALUES (
                        pg_catalog.gen_random_uuid(), p_store_id, v_item.product_id, v_user_id, 'restock',
                        v_item.qty, v_balance_after, 'invoice', p_invoice_id, 'Purchase ' || v_invoice_number, pg_catalog.now()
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
                        id, store_id, product_id, created_by, movement_type,
                        quantity_change, balance_after, reference_type, reference_id, note, created_at
                    ) VALUES (
                        pg_catalog.gen_random_uuid(), p_store_id, v_item.product_id, v_user_id, 'sale',
                        -v_item.qty, v_balance_after, 'invoice', p_invoice_id, 'Sale ' || v_invoice_number, pg_catalog.now()
                    );
                END IF;
            END LOOP;

            IF v_normalized_method = 'cash' AND v_invoice_total > 0 THEN
                SELECT ca.id, ca.balance
                INTO v_cash_account_id, v_cash_balance
                FROM public.cash_accounts AS ca
                WHERE ca.store_id = p_store_id
                ORDER BY
                    (ca.account_type = 'cash' AND ca.is_default) DESC,
                    (ca.account_type = 'cash') DESC,
                    ca.is_default DESC,
                    ca.created_at ASC,
                    ca.id ASC
                LIMIT 1
                FOR UPDATE;

                IF FOUND THEN
                    v_cash_delta := CASE
                        WHEN v_order_type = 'sale' THEN v_invoice_total
                        ELSE -v_invoice_total
                    END;
                    IF ABS(v_cash_balance + v_cash_delta) > 9999999999.99 THEN
                        RAISE EXCEPTION 'Resulting cash account balance exceeds maximum allowed precision'
                            USING ERRCODE = 'P0005';
                    END IF;
                    UPDATE public.cash_accounts
                    SET balance = balance + v_cash_delta
                    WHERE id = v_cash_account_id
                      AND store_id = p_store_id;
                END IF;
            END IF;

            UPDATE public.invoices
            SET status = 'paid',
                payment_method = v_normalized_method,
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


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect != "postgresql":
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.finalize_verified_invoice(p_store_id uuid, p_invoice_id uuid)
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
            v_raw_method text;
            v_normalized_method text;
            v_item record;
            v_balance_after integer;
            v_cash_account_id uuid;
            v_cash_balance numeric(12, 2);
            v_cash_delta numeric(12, 2);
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

            IF NOT public.has_store_permission(p_store_id, 'payment:verify') THEN
                RAISE EXCEPTION 'Access denied: caller lacks payment:verify permission in store %',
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

            SELECT COUNT(*), COALESCE(MAX(p.amount), 0), MAX(p.payment_method)
            INTO v_verified_count, v_verified_amount, v_raw_method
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

            v_normalized_method := lower(trim(COALESCE(v_raw_method, 'cash')));
            IF v_normalized_method IN ('khalti_test', 'khalti') THEN
                v_normalized_method := 'khalti';
            ELSIF v_normalized_method = '' THEN
                v_normalized_method := 'cash';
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
                        id, store_id, product_id, created_by, movement_type,
                        quantity_change, balance_after, reference_type, reference_id, note, created_at
                    ) VALUES (
                        pg_catalog.gen_random_uuid(), p_store_id, v_item.product_id, v_user_id, 'restock',
                        v_item.qty, v_balance_after, 'invoice', p_invoice_id, 'Purchase ' || v_invoice_number, pg_catalog.now()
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
                        id, store_id, product_id, created_by, movement_type,
                        quantity_change, balance_after, reference_type, reference_id, note, created_at
                    ) VALUES (
                        pg_catalog.gen_random_uuid(), p_store_id, v_item.product_id, v_user_id, 'sale',
                        -v_item.qty, v_balance_after, 'invoice', p_invoice_id, 'Sale ' || v_invoice_number, pg_catalog.now()
                    );
                END IF;
            END LOOP;

            IF v_normalized_method = 'cash' AND v_invoice_total > 0 THEN
                SELECT ca.id, ca.balance
                INTO v_cash_account_id, v_cash_balance
                FROM public.cash_accounts AS ca
                WHERE ca.store_id = p_store_id
                ORDER BY
                    (ca.account_type = 'cash' AND ca.is_default) DESC,
                    (ca.account_type = 'cash') DESC,
                    ca.is_default DESC,
                    ca.created_at ASC,
                    ca.id ASC
                LIMIT 1
                FOR UPDATE;

                IF FOUND THEN
                    v_cash_delta := CASE
                        WHEN v_order_type = 'sale' THEN v_invoice_total
                        ELSE -v_invoice_total
                    END;
                    IF ABS(v_cash_balance + v_cash_delta) > 9999999999.99 THEN
                        RAISE EXCEPTION 'Resulting cash account balance exceeds maximum allowed precision'
                            USING ERRCODE = 'P0005';
                    END IF;
                    UPDATE public.cash_accounts
                    SET balance = balance + v_cash_delta
                    WHERE id = v_cash_account_id
                      AND store_id = p_store_id;
                END IF;
            END IF;

            UPDATE public.invoices
            SET status = 'paid',
                payment_method = v_normalized_method,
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
