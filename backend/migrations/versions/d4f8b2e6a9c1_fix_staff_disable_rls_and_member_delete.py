"""Fix shares_store_with_user for inactive coworkers and allow owner member delete.

Revision ID: d4f8b2e6a9c1
Revises: c2e7a9d4b1f8
"""

from typing import Sequence, Union

from alembic import op


revision: str = "d4f8b2e6a9c1"
down_revision: Union[str, Sequence[str], None] = "c2e7a9d4b1f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.shares_store_with_user(target_user_id uuid)
            RETURNS boolean
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT EXISTS (
                    SELECT 1
                    FROM public.members AS m1
                    JOIN public.members AS m2 ON m1.store_id = m2.store_id
                    WHERE m1.user_id = public.current_app_user_id()
                      AND m1.status = 'active'
                      AND m2.user_id = target_user_id
                      AND (
                          m2.status = 'active'
                          OR m1.role IN ('owner', 'manager')
                      )
                );
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.shares_store_with_user(uuid) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.shares_store_with_user(uuid) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.shares_store_with_user(uuid) TO pasaley_app")

        op.execute("DROP POLICY IF EXISTS members_select_active_members ON public.members")
        op.execute(
            """
            CREATE POLICY members_select_active_members
            ON public.members FOR SELECT TO pasaley_app
            USING (
                public.is_active_store_member(store_id)
                AND (
                    status = 'active'
                    OR public.has_store_role(store_id, ARRAY['owner', 'manager'])
                )
            )
            """
        )

        op.execute("GRANT DELETE ON TABLE public.members TO pasaley_app")
        op.execute(
            """
            CREATE POLICY members_delete_owners
            ON public.members FOR DELETE TO pasaley_app
            USING (
                public.has_store_role(store_id, ARRAY['owner'])
                AND role <> 'owner'
                AND user_id <> public.current_app_user_id()
            )
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS members_delete_owners ON public.members")
        op.execute("REVOKE DELETE ON TABLE public.members FROM pasaley_app")

        op.execute("DROP POLICY IF EXISTS members_select_active_members ON public.members")
        op.execute(
            """
            CREATE POLICY members_select_active_members
            ON public.members FOR SELECT TO pasaley_app
            USING (public.is_active_store_member(store_id))
            """
        )

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.shares_store_with_user(target_user_id uuid)
            RETURNS boolean
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT EXISTS (
                    SELECT 1
                    FROM public.members AS m1
                    JOIN public.members AS m2 ON m1.store_id = m2.store_id
                    WHERE m1.user_id = public.current_app_user_id()
                      AND m1.status = 'active'
                      AND m2.user_id = target_user_id
                      AND m2.status = 'active'
                );
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.shares_store_with_user(uuid) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.shares_store_with_user(uuid) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.shares_store_with_user(uuid) TO pasaley_app")
