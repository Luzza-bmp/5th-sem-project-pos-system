"""Tighten extended tables, notification_preferences, and invite member RLS policies.

Revision ID: d1e6f3a8b4c2
Revises: c9e4b1a7d3f2
Create Date: 2026-12-27 15:10:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "d1e6f3a8b4c2"
down_revision: Union[str, Sequence[str], None] = "c9e4b1a7d3f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # 1. Helper binding invite acceptance to the exact invited role
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.has_valid_invite_for_store_role(
                target_store_id uuid,
                target_role varchar
            )
            RETURNS boolean
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT EXISTS (
                    SELECT 1
                    FROM public.invites
                    WHERE store_id = target_store_id
                      AND lower(email) = public.current_app_user_email()
                      AND role = target_role
                      AND revoked_at IS NULL
                      AND accepted_at IS NULL
                      AND expires_at > now()
                );
            $function$;
            """
        )
        op.execute(
            "ALTER FUNCTION public.has_valid_invite_for_store_role(uuid, varchar) OWNER TO postgres"
        )
        op.execute(
            "REVOKE ALL ON FUNCTION public.has_valid_invite_for_store_role(uuid, varchar) FROM PUBLIC"
        )
        op.execute(
            "GRANT EXECUTE ON FUNCTION public.has_valid_invite_for_store_role(uuid, varchar) TO pasaley_app"
        )

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.member_custom_permissions_unchanged(
                target_store_id uuid,
                new_custom_permissions text
            )
            RETURNS boolean
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT EXISTS (
                    SELECT 1
                    FROM public.members AS m
                    WHERE m.store_id = target_store_id
                      AND m.user_id = public.current_app_user_id()
                      AND m.custom_permissions_json IS NOT DISTINCT FROM new_custom_permissions
                );
            $function$;
            """
        )
        op.execute(
            "ALTER FUNCTION public.member_custom_permissions_unchanged(uuid, text) OWNER TO postgres"
        )
        op.execute(
            "REVOKE ALL ON FUNCTION public.member_custom_permissions_unchanged(uuid, text) FROM PUBLIC"
        )
        op.execute(
            "GRANT EXECUTE ON FUNCTION public.member_custom_permissions_unchanged(uuid, text) TO pasaley_app"
        )

        # 2. audit_events: SELECT gated on audit:read; INSERT stays active member; append-only (no UPDATE)
        op.execute("DROP POLICY IF EXISTS audit_events_select_members ON public.audit_events")
        op.execute(
            """
            CREATE POLICY audit_events_select_permitted
            ON public.audit_events FOR SELECT TO pasaley_app
            USING (public.has_store_permission(store_id, 'audit:read'))
            """
        )
        op.execute("DROP POLICY IF EXISTS audit_events_update_members ON public.audit_events")
        op.execute("REVOKE UPDATE ON TABLE public.audit_events FROM pasaley_app")

        # 3. registered_devices: SELECT on reports:read; INSERT/UPDATE on devices:manage
        op.execute("DROP POLICY IF EXISTS registered_devices_select_members ON public.registered_devices")
        op.execute(
            """
            CREATE POLICY registered_devices_select_permitted
            ON public.registered_devices FOR SELECT TO pasaley_app
            USING (public.has_store_permission(store_id, 'reports:read'))
            """
        )
        op.execute("DROP POLICY IF EXISTS registered_devices_insert_members ON public.registered_devices")
        op.execute(
            """
            CREATE POLICY registered_devices_insert_permitted
            ON public.registered_devices FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'devices:manage'))
            """
        )
        op.execute("DROP POLICY IF EXISTS registered_devices_update_members ON public.registered_devices")
        op.execute(
            """
            CREATE POLICY registered_devices_update_permitted
            ON public.registered_devices FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'devices:manage'))
            WITH CHECK (public.has_store_permission(store_id, 'devices:manage'))
            """
        )

        # 4. ledger_categories: SELECT on accounting:read; INSERT/UPDATE on accounting:write
        op.execute("DROP POLICY IF EXISTS ledger_categories_select_members ON public.ledger_categories")
        op.execute(
            """
            CREATE POLICY ledger_categories_select_permitted
            ON public.ledger_categories FOR SELECT TO pasaley_app
            USING (public.has_store_permission(store_id, 'accounting:read'))
            """
        )
        op.execute("DROP POLICY IF EXISTS ledger_categories_insert_members ON public.ledger_categories")
        op.execute(
            """
            CREATE POLICY ledger_categories_insert_permitted
            ON public.ledger_categories FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'accounting:write'))
            """
        )
        op.execute("DROP POLICY IF EXISTS ledger_categories_update_members ON public.ledger_categories")
        op.execute(
            """
            CREATE POLICY ledger_categories_update_permitted
            ON public.ledger_categories FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'accounting:write'))
            WITH CHECK (public.has_store_permission(store_id, 'accounting:write'))
            """
        )

        # 5. cash_accounts: SELECT on accounting:read; INSERT/UPDATE on accounting:write
        op.execute("DROP POLICY IF EXISTS cash_accounts_select_members ON public.cash_accounts")
        op.execute(
            """
            CREATE POLICY cash_accounts_select_permitted
            ON public.cash_accounts FOR SELECT TO pasaley_app
            USING (public.has_store_permission(store_id, 'accounting:read'))
            """
        )
        op.execute("DROP POLICY IF EXISTS cash_accounts_insert_members ON public.cash_accounts")
        op.execute(
            """
            CREATE POLICY cash_accounts_insert_permitted
            ON public.cash_accounts FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'accounting:write'))
            """
        )
        op.execute("DROP POLICY IF EXISTS cash_accounts_update_members ON public.cash_accounts")
        op.execute(
            """
            CREATE POLICY cash_accounts_update_permitted
            ON public.cash_accounts FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'accounting:write'))
            WITH CHECK (public.has_store_permission(store_id, 'accounting:write'))
            """
        )

        # 6. financial_entries: SELECT on accounting:read OR reports:read (for /reports/analytics);
        #    INSERT on accounting:write; append-only (no UPDATE).
        op.execute("DROP POLICY IF EXISTS financial_entries_select_members ON public.financial_entries")
        op.execute(
            """
            CREATE POLICY financial_entries_select_permitted
            ON public.financial_entries FOR SELECT TO pasaley_app
            USING (
                public.has_store_permission(store_id, 'accounting:read')
                OR public.has_store_permission(store_id, 'reports:read')
            )
            """
        )
        op.execute("DROP POLICY IF EXISTS financial_entries_insert_members ON public.financial_entries")
        op.execute(
            """
            CREATE POLICY financial_entries_insert_permitted
            ON public.financial_entries FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'accounting:write'))
            """
        )
        op.execute("DROP POLICY IF EXISTS financial_entries_update_members ON public.financial_entries")
        op.execute("REVOKE UPDATE ON TABLE public.financial_entries FROM pasaley_app")

        # 7. parties: SELECT on parties:read; INSERT/UPDATE on parties:write
        op.execute("DROP POLICY IF EXISTS parties_select_members ON public.parties")
        op.execute(
            """
            CREATE POLICY parties_select_permitted
            ON public.parties FOR SELECT TO pasaley_app
            USING (public.has_store_permission(store_id, 'parties:read'))
            """
        )
        op.execute("DROP POLICY IF EXISTS parties_insert_members ON public.parties")
        op.execute(
            """
            CREATE POLICY parties_insert_permitted
            ON public.parties FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'parties:write'))
            """
        )
        op.execute("DROP POLICY IF EXISTS parties_update_members ON public.parties")
        op.execute(
            """
            CREATE POLICY parties_update_permitted
            ON public.parties FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'parties:write'))
            WITH CHECK (public.has_store_permission(store_id, 'parties:write'))
            """
        )

        # 8. stock_counts: SELECT on product:read; INSERT/UPDATE on product:write
        op.execute("DROP POLICY IF EXISTS stock_counts_select_members ON public.stock_counts")
        op.execute(
            """
            CREATE POLICY stock_counts_select_permitted
            ON public.stock_counts FOR SELECT TO pasaley_app
            USING (public.has_store_permission(store_id, 'product:read'))
            """
        )
        op.execute("DROP POLICY IF EXISTS stock_counts_insert_members ON public.stock_counts")
        op.execute(
            """
            CREATE POLICY stock_counts_insert_permitted
            ON public.stock_counts FOR INSERT TO pasaley_app
            WITH CHECK (public.has_store_permission(store_id, 'product:write'))
            """
        )
        op.execute("DROP POLICY IF EXISTS stock_counts_update_members ON public.stock_counts")
        op.execute(
            """
            CREATE POLICY stock_counts_update_permitted
            ON public.stock_counts FOR UPDATE TO pasaley_app
            USING (public.has_store_permission(store_id, 'product:write'))
            WITH CHECK (public.has_store_permission(store_id, 'product:write'))
            """
        )

        # 9. notification_preferences: keep SELECT as is_active_store_member(store_id) for
        #    _should_create_notification(); restrict INSERT/UPDATE to own user_id within store.
        op.execute(
            "DROP POLICY IF EXISTS notification_preferences_insert_members ON public.notification_preferences"
        )
        op.execute(
            """
            CREATE POLICY notification_preferences_insert_own
            ON public.notification_preferences FOR INSERT TO pasaley_app
            WITH CHECK (
                public.is_active_store_member(store_id)
                AND user_id = public.current_app_user_id()
            )
            """
        )
        op.execute(
            "DROP POLICY IF EXISTS notification_preferences_update_members ON public.notification_preferences"
        )
        op.execute(
            """
            CREATE POLICY notification_preferences_update_own
            ON public.notification_preferences FOR UPDATE TO pasaley_app
            USING (
                public.is_active_store_member(store_id)
                AND user_id = public.current_app_user_id()
            )
            WITH CHECK (
                public.is_active_store_member(store_id)
                AND user_id = public.current_app_user_id()
            )
            """
        )

        # 10. members invite policies: bind inserted/updated role to valid invite's role
        op.execute("DROP POLICY IF EXISTS members_insert_via_invite ON public.members")
        op.execute(
            """
            CREATE POLICY members_insert_via_invite
            ON public.members FOR INSERT TO pasaley_app
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store_role(store_id, role)
                AND (custom_permissions_json IS NULL OR custom_permissions_json = '[]')
            )
            """
        )
        op.execute("DROP POLICY IF EXISTS members_update_via_invite ON public.members")
        op.execute(
            """
            CREATE POLICY members_update_via_invite
            ON public.members FOR UPDATE TO pasaley_app
            USING (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store(store_id)
            )
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store_role(store_id, role)
                AND public.member_custom_permissions_unchanged(store_id, custom_permissions_json)
            )
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS members_update_via_invite ON public.members")
        op.execute(
            """
            CREATE POLICY members_update_via_invite
            ON public.members FOR UPDATE TO pasaley_app
            USING (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store(store_id)
            )
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store(store_id)
            )
            """
        )
        op.execute("DROP POLICY IF EXISTS members_insert_via_invite ON public.members")
        op.execute(
            """
            CREATE POLICY members_insert_via_invite
            ON public.members FOR INSERT TO pasaley_app
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND public.has_valid_invite_for_store(store_id)
            )
            """
        )

        op.execute(
            "DROP POLICY IF EXISTS notification_preferences_update_own ON public.notification_preferences"
        )
        op.execute(
            """
            CREATE POLICY notification_preferences_update_members
            ON public.notification_preferences FOR UPDATE TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )
        op.execute(
            "DROP POLICY IF EXISTS notification_preferences_insert_own ON public.notification_preferences"
        )
        op.execute(
            """
            CREATE POLICY notification_preferences_insert_members
            ON public.notification_preferences FOR INSERT TO pasaley_app
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )

        for table in (
            "stock_counts",
            "parties",
            "cash_accounts",
            "ledger_categories",
            "registered_devices",
        ):
            op.execute(f"DROP POLICY IF EXISTS {table}_update_permitted ON public.{table}")
            op.execute(f"DROP POLICY IF EXISTS {table}_insert_permitted ON public.{table}")
            op.execute(f"DROP POLICY IF EXISTS {table}_select_permitted ON public.{table}")
            op.execute(
                f"""
                CREATE POLICY {table}_select_members
                ON public.{table} FOR SELECT TO pasaley_app
                USING (public.is_active_store_member(store_id))
                """
            )
            op.execute(
                f"""
                CREATE POLICY {table}_insert_members
                ON public.{table} FOR INSERT TO pasaley_app
                WITH CHECK (public.is_active_store_member(store_id))
                """
            )
            op.execute(
                f"""
                CREATE POLICY {table}_update_members
                ON public.{table} FOR UPDATE TO pasaley_app
                USING (public.is_active_store_member(store_id))
                WITH CHECK (public.is_active_store_member(store_id))
                """
            )

        op.execute("DROP POLICY IF EXISTS financial_entries_insert_permitted ON public.financial_entries")
        op.execute("DROP POLICY IF EXISTS financial_entries_select_permitted ON public.financial_entries")
        op.execute("GRANT UPDATE ON TABLE public.financial_entries TO pasaley_app")
        op.execute(
            """
            CREATE POLICY financial_entries_select_members
            ON public.financial_entries FOR SELECT TO pasaley_app
            USING (public.is_active_store_member(store_id))
            """
        )
        op.execute(
            """
            CREATE POLICY financial_entries_insert_members
            ON public.financial_entries FOR INSERT TO pasaley_app
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )
        op.execute(
            """
            CREATE POLICY financial_entries_update_members
            ON public.financial_entries FOR UPDATE TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )

        op.execute("DROP POLICY IF EXISTS audit_events_select_permitted ON public.audit_events")
        op.execute("GRANT UPDATE ON TABLE public.audit_events TO pasaley_app")
        op.execute(
            """
            CREATE POLICY audit_events_select_members
            ON public.audit_events FOR SELECT TO pasaley_app
            USING (public.is_active_store_member(store_id))
            """
        )
        op.execute(
            """
            CREATE POLICY audit_events_update_members
            ON public.audit_events FOR UPDATE TO pasaley_app
            USING (public.is_active_store_member(store_id))
            WITH CHECK (public.is_active_store_member(store_id))
            """
        )

        op.execute("DROP FUNCTION IF EXISTS public.member_custom_permissions_unchanged(uuid, text)")
        op.execute("DROP FUNCTION IF EXISTS public.has_valid_invite_for_store_role(uuid, varchar)")
