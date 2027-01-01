"""Add SECURITY DEFINER reverse_invoice_payments function for void/return payment reversal.

Revision ID: f2a9c4d7e1b8
Revises: d8a4f2c9e1b7
Create Date: 2027-01-02 00:21:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "f2a9c4d7e1b8"
down_revision: Union[str, Sequence[str], None] = "d8a4f2c9e1b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect != "postgresql":
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.reverse_invoice_payments(p_store_id uuid, p_invoice_id uuid)
         RETURNS void
         LANGUAGE plpgsql
         SECURITY DEFINER
         SET search_path TO 'pg_catalog', 'public'
        AS $function$
        DECLARE
            v_user_id uuid;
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

            PERFORM 1
            FROM public.invoices AS inv
            WHERE inv.id = p_invoice_id
              AND inv.store_id = p_store_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Invoice % not found in store %',
                    p_invoice_id, p_store_id
                    USING ERRCODE = 'P0002';
            END IF;

            PERFORM 1
            FROM public.payments AS p
            WHERE p.invoice_id = p_invoice_id
              AND p.store_id = p_store_id
            FOR UPDATE;

            UPDATE public.payments
            SET status = 'refunded'
            WHERE invoice_id = p_invoice_id
              AND store_id = p_store_id
              AND status = 'verified';

            UPDATE public.payments
            SET status = 'failed'
            WHERE invoice_id = p_invoice_id
              AND store_id = p_store_id
              AND status IN ('pending', 'initiated');
        END;
        $function$;
        """
    )
    op.execute("ALTER FUNCTION public.reverse_invoice_payments(uuid, uuid) OWNER TO postgres")
    op.execute("REVOKE ALL ON FUNCTION public.reverse_invoice_payments(uuid, uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.reverse_invoice_payments(uuid, uuid) TO pasaley_app")


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect != "postgresql":
        return

    op.execute("REVOKE ALL ON FUNCTION public.reverse_invoice_payments(uuid, uuid) FROM pasaley_app")
    op.execute("DROP FUNCTION IF EXISTS public.reverse_invoice_payments(uuid, uuid)")
