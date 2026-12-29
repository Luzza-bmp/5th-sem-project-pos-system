"""Add mark_invoice_pending_payment SECURITY DEFINER function for cashier initiation.

Revision ID: 9c4e7b1a2d3f
Revises: 5729128dcca3
Create Date: 2026-12-26 14:25:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "9c4e7b1a2d3f"
down_revision: Union[str, Sequence[str], None] = "5729128dcca3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create narrowly scoped invoice status transition function for payment initiation."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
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

                IF NOT public.is_active_store_member(p_store_id) THEN
                    RAISE EXCEPTION 'Access denied: caller is not an active member of store %',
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


def downgrade() -> None:
    """Remove the mark_invoice_pending_payment function."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "REVOKE ALL ON FUNCTION public.mark_invoice_pending_payment(uuid, uuid) FROM pasaley_app"
        )
        op.execute(
            "DROP FUNCTION IF EXISTS public.mark_invoice_pending_payment(uuid, uuid)"
        )
