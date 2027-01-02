"""Add store timezone, item cost snapshot, POS cash-account sync, and backfills.

Revision ID: d8a4f2c9e1b7
Revises: c5f8a2e1d9b4
Create Date: 2027-01-01 23:45:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d8a4f2c9e1b7"
down_revision: Union[str, Sequence[str], None] = "c5f8a2e1d9b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name

    op.add_column(
        "stores",
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="Asia/Kathmandu"),
    )
    op.add_column(
        "items",
        sa.Column("cost_price_snapshot", sa.Numeric(12, 2), nullable=True),
    )

    if dialect == "postgresql":
        op.create_check_constraint(
            "ck_item_cost_price_snapshot_nonnegative",
            "items",
            "cost_price_snapshot IS NULL OR cost_price_snapshot >= 0",
        )
        op.execute(
            """
            UPDATE public.items AS it
            SET cost_price_snapshot = COALESCE(p.cost_price, 0.00)
            FROM public.products AS p
            WHERE it.product_id = p.id
              AND it.store_id = p.store_id
              AND it.cost_price_snapshot IS NULL
            """
        )
        op.execute(
            """
            WITH paid_cash_deltas AS (
                SELECT
                    inv.store_id,
                    SUM(
                        CASE
                            WHEN inv.order_type = 'sale' THEN inv.total
                            WHEN inv.order_type = 'purchase' THEN -inv.total
                            ELSE 0.00
                        END
                    )::numeric(12, 2) AS net_delta
                FROM public.invoices AS inv
                LEFT JOIN LATERAL (
                    SELECT p.payment_method
                    FROM public.payments AS p
                    WHERE p.invoice_id = inv.id
                      AND p.store_id = inv.store_id
                      AND p.status = 'verified'
                    ORDER BY p.verified_at DESC NULLS LAST, p.created_at DESC
                    LIMIT 1
                ) AS vp ON TRUE
                WHERE inv.status = 'paid'
                  AND inv.order_type IN ('sale', 'purchase')
                  AND CASE
                      WHEN lower(trim(COALESCE(vp.payment_method, inv.payment_method, 'cash'))) IN ('khalti_test', 'khalti') THEN 'khalti'
                      WHEN COALESCE(NULLIF(lower(trim(COALESCE(vp.payment_method, inv.payment_method, 'cash'))), ''), 'cash') = 'cash' THEN 'cash'
                      ELSE lower(trim(COALESCE(vp.payment_method, inv.payment_method, 'cash')))
                  END = 'cash'
                GROUP BY inv.store_id
            ),
            target_accounts AS (
                SELECT DISTINCT ON (ca.store_id)
                    ca.id,
                    ca.store_id
                FROM public.cash_accounts AS ca
                ORDER BY
                    ca.store_id,
                    (ca.account_type = 'cash' AND ca.is_default) DESC,
                    (ca.account_type = 'cash') DESC,
                    ca.is_default DESC,
                    ca.created_at ASC,
                    ca.id ASC
            )
            UPDATE public.cash_accounts AS ca
            SET balance = ca.balance + d.net_delta
            FROM paid_cash_deltas AS d
            JOIN target_accounts AS ta ON ta.store_id = d.store_id
            WHERE ca.id = ta.id
              AND ca.store_id = d.store_id
              AND d.net_delta <> 0
              AND ABS(ca.balance + d.net_delta) <= 9999999999.99
            """
        )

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
            $function$
            """
        )

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.reverse_invoice_cash_account(p_store_id uuid, p_invoice_id uuid)
             RETURNS void
             LANGUAGE plpgsql
             SECURITY DEFINER
             SET search_path TO 'pg_catalog', 'public'
            AS $function$
            DECLARE
                v_user_id uuid;
                v_invoice_status text;
                v_order_type text;
                v_invoice_total numeric(12, 2);
                v_invoice_method text;
                v_verified_method text;
                v_effective_method text;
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

                IF NOT public.has_store_permission(p_store_id, 'orders:manage') THEN
                    RAISE EXCEPTION 'Access denied: caller lacks orders:manage permission in store %',
                        p_store_id
                        USING ERRCODE = '42501';
                END IF;

                SELECT inv.status, inv.order_type, inv.total, inv.payment_method
                INTO v_invoice_status, v_order_type, v_invoice_total, v_invoice_method
                FROM public.invoices AS inv
                WHERE inv.id = p_invoice_id
                  AND inv.store_id = p_store_id
                FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Invoice % not found in store %',
                        p_invoice_id, p_store_id
                        USING ERRCODE = 'P0002';
                END IF;

                IF v_invoice_status <> 'paid' THEN
                    RETURN;
                END IF;

                SELECT p.payment_method
                INTO v_verified_method
                FROM public.payments AS p
                WHERE p.invoice_id = p_invoice_id
                  AND p.store_id = p_store_id
                  AND p.status = 'verified'
                ORDER BY p.verified_at DESC NULLS LAST, p.created_at DESC
                LIMIT 1;

                v_effective_method := lower(trim(COALESCE(v_verified_method, v_invoice_method, 'cash')));
                IF v_effective_method IN ('khalti_test', 'khalti') THEN
                    v_effective_method := 'khalti';
                ELSIF v_effective_method = '' THEN
                    v_effective_method := 'cash';
                END IF;

                IF v_effective_method <> 'cash' OR v_invoice_total <= 0 THEN
                    RETURN;
                END IF;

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
                        WHEN v_order_type = 'sale' THEN -v_invoice_total
                        WHEN v_order_type = 'purchase' THEN v_invoice_total
                        ELSE 0.00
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
            END;
            $function$
            """
        )
        op.execute("ALTER FUNCTION public.reverse_invoice_cash_account(uuid, uuid) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.reverse_invoice_cash_account(uuid, uuid) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.reverse_invoice_cash_account(uuid, uuid) TO pasaley_app")
    else:
        with op.batch_alter_table("items") as batch_op:
            batch_op.create_check_constraint(
                "ck_item_cost_price_snapshot_nonnegative",
                "cost_price_snapshot IS NULL OR cost_price_snapshot >= 0",
            )
        op.execute(
            """
            UPDATE items
            SET cost_price_snapshot = COALESCE(
                (
                    SELECT p.cost_price
                    FROM products AS p
                    WHERE p.id = items.product_id
                      AND p.store_id = items.store_id
                ),
                0.00
            )
            WHERE cost_price_snapshot IS NULL
            """
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute("REVOKE ALL ON FUNCTION public.reverse_invoice_cash_account(uuid, uuid) FROM pasaley_app")
        op.execute("DROP FUNCTION IF EXISTS public.reverse_invoice_cash_account(uuid, uuid)")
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

                UPDATE public.invoices
                SET status = 'paid',
                    finalized_at = pg_catalog.now(),
                    updated_at = pg_catalog.now()
                WHERE id = p_invoice_id
                  AND store_id = p_store_id
                  AND status = v_invoice_status;
            END;
            $function$
            """
        )
        op.drop_constraint("ck_item_cost_price_snapshot_nonnegative", "items", type_="check")
    else:
        with op.batch_alter_table("items") as batch_op:
            batch_op.drop_constraint("ck_item_cost_price_snapshot_nonnegative", type_="check")

    op.drop_column("items", "cost_price_snapshot")
    op.drop_column("stores", "timezone")
