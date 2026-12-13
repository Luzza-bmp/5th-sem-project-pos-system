"""Sync extended schema and Supabase PostgreSQL RLS policies.

Revision ID: f3b9d2c1a4e5
Revises: e8a1c4b9f210
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3b9d2c1a4e5"
down_revision: Union[str, Sequence[str], None] = "e8a1c4b9f210"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_STORE_SCOPED_TABLES = (
    "parties",
    "ledger_categories",
    "cash_accounts",
    "financial_entries",
    "stock_counts",
    "audit_events",
    "registered_devices",
    "notification_items",
    "notification_preferences",
    "support_tickets",
)


def upgrade() -> None:
    # 1. Create missing tables in FK dependency order
    op.create_table(
        "parties",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("party_type", sa.String(length=20), server_default="supplier", nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("opening_balance", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("receivable_balance", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("payable_balance", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("party_type IN ('customer', 'supplier')", name="ck_party_type_valid"),
    )
    op.create_index("ix_parties_store_id", "parties", ["store_id"])

    op.create_table(
        "ledger_categories",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("kind IN ('income', 'expense')", name="ck_ledger_category_kind_valid"),
    )
    op.create_index("ix_ledger_categories_store_id", "ledger_categories", ["store_id"])

    op.create_table(
        "cash_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("account_type", sa.String(length=20), server_default="cash", nullable=False),
        sa.Column("balance", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("account_type IN ('cash', 'bank')", name="ck_cash_account_type_valid"),
    )
    op.create_index("ix_cash_accounts_store_id", "cash_accounts", ["store_id"])

    op.create_table(
        "financial_entries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("entry_type", sa.String(length=20), nullable=False),
        sa.Column("category_id", sa.UUID(), sa.ForeignKey("ledger_categories.id"), nullable=True),
        sa.Column("cash_account_id", sa.UUID(), sa.ForeignKey("cash_accounts.id"), nullable=True),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("description", sa.String(length=255), server_default="", nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("entry_date", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("entry_type IN ('income', 'expense')", name="ck_financial_entry_type_valid"),
        sa.CheckConstraint("amount >= 0", name="ck_financial_entry_amount_nonnegative"),
    )
    op.create_index("ix_financial_entries_store_id", "financial_entries", ["store_id"])

    op.create_table(
        "stock_counts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="open", nullable=False),
        sa.Column("items_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('open', 'reconciled')", name="ck_stock_count_status_valid"),
    )
    op.create_index("ix_stock_counts_store_id", "stock_counts", ["store_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("actor_user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("actor_name", sa.String(length=120), server_default="System", nullable=False),
        sa.Column("device_name", sa.String(length=120), server_default="Web Browser", nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=80), nullable=False),
        sa.Column("entity_id", sa.String(length=80), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_events_store_id", "audit_events", ["store_id"])
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"])

    op.create_table(
        "registered_devices",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("device_name", sa.String(length=120), nullable=False),
        sa.Column("device_type", sa.String(length=40), server_default="desktop", nullable=False),
        sa.Column("sync_mode", sa.String(length=20), server_default="cloud", nullable=False),
        sa.Column("is_online", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_registered_devices_store_id", "registered_devices", ["store_id"])

    op.create_table(
        "notification_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("category", sa.String(length=30), server_default="transaction", nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_items_store_id", "notification_items", ["store_id"])

    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("transaction_alerts", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("stock_alerts", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("in_app_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("email_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("sound_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_preferences_store_id", "notification_preferences", ["store_id"])

    op.create_table(
        "support_tickets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("store_id", sa.UUID(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=60), server_default="bug", nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="open", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_support_tickets_store_id", "support_tickets", ["store_id"])

    # 2. Add missing columns on existing tables
    op.add_column("users", sa.Column("email_verified", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("users", sa.Column("verification_code", sa.String(length=16), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(length=30), nullable=True))
    op.add_column("users", sa.Column("pin_hash", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("app_lock_enabled", sa.Boolean(), server_default=sa.false(), nullable=False))

    op.add_column("stores", sa.Column("workspace_type", sa.String(length=30), server_default="store", nullable=False))
    op.add_column("stores", sa.Column("setup_completed", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("stores", sa.Column("store_photo_url", sa.Text(), nullable=True))
    op.add_column("stores", sa.Column("support_email", sa.String(length=255), nullable=True))
    op.add_column("stores", sa.Column("business_category", sa.String(length=100), nullable=True))
    op.add_column("stores", sa.Column("tax_rate", sa.Numeric(precision=5, scale=2), server_default="0.00", nullable=False))

    op.add_column("members", sa.Column("custom_permissions_json", sa.Text(), nullable=True))
    op.add_column("members", sa.Column("salary_amount", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False))
    op.add_column("members", sa.Column("salary_cycle", sa.String(length=30), server_default="monthly", nullable=False))

    op.add_column("products", sa.Column("mrp", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("products", sa.Column("photo_url", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("variants_json", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("metadata_json", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("is_downloadable", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("products", sa.Column("download_url", sa.Text(), nullable=True))

    op.add_column("invoices", sa.Column("order_type", sa.String(length=20), server_default="sale", nullable=False))
    op.add_column("invoices", sa.Column("payment_method", sa.String(length=30), server_default="cash", nullable=False))
    op.add_column("invoices", sa.Column("party_id", sa.UUID(), sa.ForeignKey("parties.id"), nullable=True))
    op.add_column("invoices", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("return_reason", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("custom_items_json", sa.Text(), nullable=True))

    # 3. PostgreSQL grants, SECURITY DEFINER helpers, and RLS policies
    if op.get_bind().dialect.name == "postgresql":
        for table in NEW_STORE_SCOPED_TABLES:
            op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE public.{table} TO pasaley_app")
            op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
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

        # SECURITY DEFINER helper functions for pre-auth lookups & cross-row RLS checks
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.lookup_user_id_by_email(p_email varchar)
            RETURNS uuid
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT id FROM public.users WHERE lower(email) = lower(p_email) LIMIT 1;
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.lookup_user_id_by_email(varchar) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.lookup_user_id_by_email(varchar) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.lookup_user_id_by_email(varchar) TO pasaley_app")

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.lookup_refresh_token_user_id(p_token_hash varchar)
            RETURNS uuid
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT user_id FROM public.refresh_tokens WHERE token_hash = p_token_hash LIMIT 1;
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.lookup_refresh_token_user_id(varchar) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.lookup_refresh_token_user_id(varchar) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.lookup_refresh_token_user_id(varchar) TO pasaley_app")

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

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.store_has_no_members(target_store_id uuid)
            RETURNS boolean
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT NOT EXISTS (
                    SELECT 1 FROM public.members WHERE store_id = target_store_id
                );
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.store_has_no_members(uuid) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.store_has_no_members(uuid) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.store_has_no_members(uuid) TO pasaley_app")

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.current_app_user_email()
            RETURNS varchar
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public'
            AS $function$
                SELECT lower(email) FROM public.users WHERE id = public.current_app_user_id() LIMIT 1;
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.current_app_user_email() OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.current_app_user_email() FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.current_app_user_email() TO pasaley_app")

        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.has_valid_invite_for_store(target_store_id uuid)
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
                      AND revoked_at IS NULL
                      AND accepted_at IS NULL
                      AND expires_at > now()
                );
            $function$;
            """
        )
        op.execute("ALTER FUNCTION public.has_valid_invite_for_store(uuid) OWNER TO postgres")
        op.execute("REVOKE ALL ON FUNCTION public.has_valid_invite_for_store(uuid) FROM PUBLIC")
        op.execute("GRANT EXECUTE ON FUNCTION public.has_valid_invite_for_store(uuid) TO pasaley_app")

        # Grants & RLS policies on existing tables
        op.execute("GRANT INSERT ON TABLE public.stores TO pasaley_app")
        op.execute(
            """
            CREATE POLICY stores_insert_authenticated
            ON public.stores FOR INSERT TO pasaley_app
            WITH CHECK (public.current_app_user_id() IS NOT NULL)
            """
        )
        op.execute(
            """
            CREATE POLICY stores_select_creating
            ON public.stores FOR SELECT TO pasaley_app
            USING (
                public.current_app_user_id() IS NOT NULL
                AND id = NULLIF(current_setting('app.creating_store_id', true), '')::uuid
            )
            """
        )

        op.execute("GRANT INSERT, UPDATE ON TABLE public.members TO pasaley_app")
        op.execute(
            """
            CREATE POLICY members_select_own
            ON public.members FOR SELECT TO pasaley_app
            USING (user_id = public.current_app_user_id())
            """
        )
        op.execute(
            """
            CREATE POLICY members_insert_new_store_owner
            ON public.members FOR INSERT TO pasaley_app
            WITH CHECK (
                user_id = public.current_app_user_id()
                AND role = 'owner'
                AND store_id = NULLIF(current_setting('app.creating_store_id', true), '')::uuid
                AND public.store_has_no_members(store_id)
            )
            """
        )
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
            """
            CREATE POLICY members_update_managers
            ON public.members FOR UPDATE TO pasaley_app
            USING (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            WITH CHECK (public.has_store_role(store_id, ARRAY['owner', 'manager']))
            """
        )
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

        op.execute(
            """
            CREATE POLICY users_select_store_coworkers
            ON public.users FOR SELECT TO pasaley_app
            USING (public.shares_store_with_user(id))
            """
        )

        op.execute(
            """
            CREATE POLICY invites_select_by_invitee
            ON public.invites FOR SELECT TO pasaley_app
            USING (lower(email) = public.current_app_user_email())
            """
        )
        op.execute(
            """
            CREATE POLICY invites_update_by_invitee
            ON public.invites FOR UPDATE TO pasaley_app
            USING (lower(email) = public.current_app_user_email())
            WITH CHECK (lower(email) = public.current_app_user_email())
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS invites_update_by_invitee ON public.invites")
        op.execute("DROP POLICY IF EXISTS invites_select_by_invitee ON public.invites")
        op.execute("DROP POLICY IF EXISTS users_select_store_coworkers ON public.users")
        op.execute("DROP POLICY IF EXISTS members_update_via_invite ON public.members")
        op.execute("DROP POLICY IF EXISTS members_update_managers ON public.members")
        op.execute("DROP POLICY IF EXISTS members_insert_via_invite ON public.members")
        op.execute("DROP POLICY IF EXISTS members_insert_new_store_owner ON public.members")
        op.execute("DROP POLICY IF EXISTS members_select_own ON public.members")
        op.execute("REVOKE INSERT, UPDATE ON TABLE public.members FROM pasaley_app")
        op.execute("DROP POLICY IF EXISTS stores_select_creating ON public.stores")
        op.execute("DROP POLICY IF EXISTS stores_insert_authenticated ON public.stores")
        op.execute("REVOKE INSERT ON TABLE public.stores FROM pasaley_app")

        op.execute("DROP FUNCTION IF EXISTS public.has_valid_invite_for_store(uuid)")
        op.execute("DROP FUNCTION IF EXISTS public.current_app_user_email()")
        op.execute("DROP FUNCTION IF EXISTS public.store_has_no_members(uuid)")
        op.execute("DROP FUNCTION IF EXISTS public.shares_store_with_user(uuid)")
        op.execute("DROP FUNCTION IF EXISTS public.lookup_refresh_token_user_id(varchar)")
        op.execute("DROP FUNCTION IF EXISTS public.lookup_user_id_by_email(varchar)")

        for table in reversed(NEW_STORE_SCOPED_TABLES):
            op.execute(f"DROP POLICY IF EXISTS {table}_update_members ON public.{table}")
            op.execute(f"DROP POLICY IF EXISTS {table}_insert_members ON public.{table}")
            op.execute(f"DROP POLICY IF EXISTS {table}_select_members ON public.{table}")

    for column, table in (
        ("custom_items_json", "invoices"),
        ("return_reason", "invoices"),
        ("notes", "invoices"),
        ("party_id", "invoices"),
        ("payment_method", "invoices"),
        ("order_type", "invoices"),
        ("download_url", "products"),
        ("is_downloadable", "products"),
        ("metadata_json", "products"),
        ("variants_json", "products"),
        ("photo_url", "products"),
        ("mrp", "products"),
        ("salary_cycle", "members"),
        ("salary_amount", "members"),
        ("custom_permissions_json", "members"),
        ("tax_rate", "stores"),
        ("business_category", "stores"),
        ("support_email", "stores"),
        ("store_photo_url", "stores"),
        ("setup_completed", "stores"),
        ("workspace_type", "stores"),
        ("app_lock_enabled", "users"),
        ("pin_hash", "users"),
        ("phone", "users"),
        ("verification_code", "users"),
        ("email_verified", "users"),
    ):
        op.drop_column(table, column)

    op.drop_index("ix_support_tickets_store_id", table_name="support_tickets")
    op.drop_table("support_tickets")

    op.drop_index("ix_notification_preferences_store_id", table_name="notification_preferences")
    op.drop_table("notification_preferences")

    op.drop_index("ix_notification_items_store_id", table_name="notification_items")
    op.drop_table("notification_items")

    op.drop_index("ix_registered_devices_store_id", table_name="registered_devices")
    op.drop_table("registered_devices")

    op.drop_index("ix_audit_events_created_at", table_name="audit_events")
    op.drop_index("ix_audit_events_store_id", table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_index("ix_stock_counts_store_id", table_name="stock_counts")
    op.drop_table("stock_counts")

    op.drop_index("ix_financial_entries_store_id", table_name="financial_entries")
    op.drop_table("financial_entries")

    op.drop_index("ix_cash_accounts_store_id", table_name="cash_accounts")
    op.drop_table("cash_accounts")

    op.drop_index("ix_ledger_categories_store_id", table_name="ledger_categories")
    op.drop_table("ledger_categories")

    op.drop_index("ix_parties_store_id", table_name="parties")
    op.drop_table("parties")
