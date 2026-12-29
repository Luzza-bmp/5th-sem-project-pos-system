"""Automated tests for PostgreSQL Row-Level Security (RLS) policies and security functions."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from app.database import set_rls_user_context
from app.models.user import User

BACKEND_DIR = Path(__file__).resolve().parents[1]

EXPECTED_RLS_TABLES = (
    "users",
    "stores",
    "members",
    "invites",
    "products",
    "invoices",
    "items",
    "payments",
    "stock_movements",
    "restock_batches",
    "restock_lines",
    "refresh_tokens",
    "revoked_tokens",
    "action_tokens",
    "parties",
    "ledger_categories",
    "cash_accounts",
    "financial_entries",
    "stock_counts",
    "audit_events",
    "registered_devices",
    "notification_items",
    "notification_preferences",
)


def _read_postgres_url_from_env_file(env_file: Path) -> str | None:
    if not env_file.is_file():
        return None

    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "DATABASE_URL":
            candidate = value.strip().strip('"').strip("'")
            if candidate.startswith("postgresql") and "YOUR_" not in candidate:
                return candidate
            return None
    return None


def _get_main_worktree_env_file(repo_root: Path) -> Path | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None

    if result.returncode != 0:
        return None

    raw_common_dir = result.stdout.strip()
    if not raw_common_dir:
        return None

    common_dir = Path(raw_common_dir)
    if not common_dir.is_absolute():
        common_dir = (repo_root / common_dir).resolve()
    else:
        common_dir = common_dir.resolve()

    if common_dir.name == ".git":
        return common_dir.parent / "backend" / ".env"
    return None


def _get_postgres_database_url() -> str | None:
    env_url = os.environ.get("PG_TEST_DATABASE_URL", "").strip()
    if env_url:
        if env_url.startswith("postgresql") and "YOUR_" not in env_url:
            return env_url
        return None

    local_env = BACKEND_DIR / ".env"
    local_url = _read_postgres_url_from_env_file(local_env)
    if local_url:
        return local_url

    main_env = _get_main_worktree_env_file(BACKEND_DIR.parent)
    if main_env is not None and main_env.resolve() != local_env.resolve():
        return _read_postgres_url_from_env_file(main_env)

    return None


@pytest.fixture(scope="module")
def pg_engine():
    url = _get_postgres_database_url()
    if not url:
        pytest.skip("PostgreSQL DATABASE_URL not configured in PG_TEST_DATABASE_URL or backend/.env")

    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        engine.dispose()
        pytest.skip(f"PostgreSQL database unreachable: {exc}")

    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def pg_conn(pg_engine):
    conn = pg_engine.connect()
    trans = conn.begin()
    try:
        yield conn
    finally:
        trans.rollback()
        conn.close()


def _set_rls_user(conn, user_id: uuid.UUID | str | None) -> None:
    uid = "" if user_id is None else str(user_id)
    conn.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": uid})


def _provision_tenant(conn, label: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, str]:
    email = f"rls-test-{label}-{uuid.uuid4().hex[:8]}@example.com"
    row = conn.execute(
        text(
            """
            SELECT created_user_id, created_store_id, created_member_id
            FROM public.provision_initial_store(:email, :pw_hash, :store_name, :addr)
            """
        ),
        {
            "email": email,
            "pw_hash": "test-argon2-placeholder-hash",
            "store_name": f"RLS Test Store {label}",
            "addr": "Kathmandu",
        },
    ).one()
    return row.created_user_id, row.created_store_id, row.created_member_id, email


def test_rls_enabled_on_all_tables_and_role_does_not_bypass_rls(pg_conn):
    role_row = pg_conn.execute(
        text("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
    ).one()
    assert role_row.rolsuper is False, f"Role {role_row.rolname} is superuser and bypasses RLS"
    assert role_row.rolbypassrls is False, f"Role {role_row.rolname} has BYPASSRLS"

    rows = pg_conn.execute(
        text(
            """
            SELECT c.relname, c.relrowsecurity
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind = 'r'
              AND c.relname = ANY(:tables)
            """
        ),
        {"tables": list(EXPECTED_RLS_TABLES)},
    ).fetchall()

    rls_by_table = {r.relname: r.relrowsecurity for r in rows}
    missing = [t for t in EXPECTED_RLS_TABLES if t not in rls_by_table]
    assert not missing, f"Missing expected tables in public schema: {missing}"

    disabled = [t for t, enabled in rls_by_table.items() if not enabled]
    assert not disabled, f"Tables without RLS enabled: {disabled}"


def test_provision_initial_store_and_identity_functions(pg_conn):
    user_id, store_id, member_id, email = _provision_tenant(pg_conn, "identity")
    assert user_id is not None
    assert store_id is not None
    assert member_id is not None

    _set_rls_user(pg_conn, None)
    assert pg_conn.execute(text("SELECT public.current_app_user_id()")).scalar() is None
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.users WHERE id = :uid"), {"uid": user_id}).scalar()
        == 0
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.stores WHERE id = :sid"), {"sid": store_id}).scalar()
        == 0
    )

    looked_up_uid = pg_conn.execute(
        text("SELECT public.lookup_user_id_by_email(:email)"),
        {"email": email.upper()},
    ).scalar()
    assert looked_up_uid == user_id

    _set_rls_user(pg_conn, user_id)
    assert pg_conn.execute(text("SELECT public.current_app_user_id()")).scalar() == user_id
    assert (
        pg_conn.execute(
            text("SELECT public.is_active_store_member(:sid)"),
            {"sid": store_id},
        ).scalar()
        is True
    )
    assert (
        pg_conn.execute(
            text("SELECT public.has_store_role(:sid, ARRAY['owner'])"),
            {"sid": store_id},
        ).scalar()
        is True
    )
    assert (
        pg_conn.execute(
            text("SELECT public.has_store_role(:sid, ARRAY['cashier'])"),
            {"sid": store_id},
        ).scalar()
        is False
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.users WHERE id = :uid"), {"uid": user_id}).scalar()
        == 1
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.stores WHERE id = :sid"), {"sid": store_id}).scalar()
        == 1
    )


def test_rls_cross_tenant_isolation(pg_conn):
    user_a, store_a, _, _ = _provision_tenant(pg_conn, "tenant-a")
    user_b, store_b, _, _ = _provision_tenant(pg_conn, "tenant-b")

    _set_rls_user(pg_conn, user_a)
    prod_a_id = uuid.uuid4()
    party_a_id = uuid.uuid4()

    pg_conn.execute(
        text(
            """
            INSERT INTO public.products (
                id, store_id, name, sku, category, unit_type,
                price, cost_price, stock, low_stock_threshold
            )
            VALUES (
                :id, :store_id, 'Tenant A Tea', :sku, 'Beverages', 'pcs',
                50.00, 30.00, 20, 5
            )
            """
        ),
        {"id": prod_a_id, "store_id": store_a, "sku": f"RLS-{uuid.uuid4().hex[:6]}"},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.parties (
                id, store_id, party_type, name, opening_balance, receivable_balance, payable_balance
            )
            VALUES (:id, :store_id, 'customer', 'Tenant A Customer', 0.00, 0.00, 0.00)
            """
        ),
        {"id": party_a_id, "store_id": store_a},
    )

    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.stores WHERE id = :sid"), {"sid": store_a}).scalar()
        == 1
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.products WHERE id = :pid"), {"pid": prod_a_id}).scalar()
        == 1
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.parties WHERE id = :pid"), {"pid": party_a_id}).scalar()
        == 1
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.stores WHERE id = :sid"), {"sid": store_b}).scalar()
        == 0
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.users WHERE id = :uid"), {"uid": user_b}).scalar()
        == 0
    )
    assert (
        pg_conn.execute(text("SELECT public.shares_store_with_user(:uid)"), {"uid": user_b}).scalar()
        is False
    )

    _set_rls_user(pg_conn, user_b)
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.stores WHERE id = :sid"), {"sid": store_a}).scalar()
        == 0
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.users WHERE id = :uid"), {"uid": user_a}).scalar()
        == 0
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.products WHERE id = :pid"), {"pid": prod_a_id}).scalar()
        == 0
    )
    assert (
        pg_conn.execute(text("SELECT count(*) FROM public.parties WHERE id = :pid"), {"pid": party_a_id}).scalar()
        == 0
    )

    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.products (
                        id, store_id, name, sku, category, unit_type,
                        price, cost_price, stock, low_stock_threshold
                    )
                    VALUES (
                        :id, :store_id, 'Forbidden Cross-Tenant Item', :sku, 'General', 'pcs',
                        10.00, 5.00, 1, 1
                    )
                    """
                ),
                {"id": uuid.uuid4(), "store_id": store_a, "sku": f"BAD-{uuid.uuid4().hex[:6]}"},
            )

    upd = pg_conn.execute(
        text("UPDATE public.products SET stock = 999 WHERE id = :pid"),
        {"pid": prod_a_id},
    )
    assert upd.rowcount == 0


def test_rls_refresh_token_lookup_and_isolation(pg_conn):
    user_a, _, _, _ = _provision_tenant(pg_conn, "rt-a")
    user_b, _, _, _ = _provision_tenant(pg_conn, "rt-b")

    token_hash = uuid.uuid4().hex * 2
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)

    _set_rls_user(pg_conn, user_a)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.refresh_tokens (id, user_id, token_hash, revoked, expires_at)
            VALUES (:id, :user_id, :token_hash, false, :expires_at)
            """
        ),
        {
            "id": uuid.uuid4(),
            "user_id": user_a,
            "token_hash": token_hash,
            "expires_at": expires_at,
        },
    )

    _set_rls_user(pg_conn, None)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.refresh_tokens WHERE token_hash = :th"),
            {"th": token_hash},
        ).scalar()
        == 0
    )
    assert (
        pg_conn.execute(
            text("SELECT public.lookup_refresh_token_user_id(:th)"),
            {"th": token_hash},
        ).scalar()
        == user_a
    )

    _set_rls_user(pg_conn, user_b)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.refresh_tokens WHERE token_hash = :th"),
            {"th": token_hash},
        ).scalar()
        == 0
    )

    _set_rls_user(pg_conn, user_a)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.refresh_tokens WHERE token_hash = :th"),
            {"th": token_hash},
        ).scalar()
        == 1
    )
    upd = pg_conn.execute(
        text("UPDATE public.refresh_tokens SET revoked = true WHERE token_hash = :th"),
        {"th": token_hash},
    )
    assert upd.rowcount == 1


def test_rls_action_token_lookup_and_isolation(pg_conn):
    user_a, _, _, _ = _provision_tenant(pg_conn, "at-a")
    user_b, _, _, _ = _provision_tenant(pg_conn, "at-b")

    token_hash = uuid.uuid4().hex * 2
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=60)

    _set_rls_user(pg_conn, user_a)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.action_tokens (id, user_id, purpose, token_hash, used, expires_at)
            VALUES (:id, :user_id, 'email_verify', :token_hash, false, :expires_at)
            """
        ),
        {
            "id": uuid.uuid4(),
            "user_id": user_a,
            "token_hash": token_hash,
            "expires_at": expires_at,
        },
    )

    _set_rls_user(pg_conn, None)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.action_tokens WHERE token_hash = :th"),
            {"th": token_hash},
        ).scalar()
        == 0
    )
    assert (
        pg_conn.execute(
            text("SELECT public.lookup_action_token_user_id(:th, 'email_verify')"),
            {"th": token_hash},
        ).scalar()
        == user_a
    )

    _set_rls_user(pg_conn, user_b)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.action_tokens WHERE token_hash = :th"),
            {"th": token_hash},
        ).scalar()
        == 0
    )

    _set_rls_user(pg_conn, user_a)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.action_tokens WHERE token_hash = :th"),
            {"th": token_hash},
        ).scalar()
        == 1
    )
    upd = pg_conn.execute(
        text("UPDATE public.action_tokens SET used = true WHERE token_hash = :th"),
        {"th": token_hash},
    )
    assert upd.rowcount == 1


def test_sqlalchemy_session_rls_context_hook(pg_engine):
    conn = pg_engine.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        user_id, _, _, email = _provision_tenant(session, "sa-hook")
        set_rls_user_context(session, user_id)

        assert session.execute(text("SELECT public.current_app_user_id()")).scalar() == user_id
        user = session.get(User, user_id)
        assert user is not None
        assert user.email == email
    finally:
        session.close()
        trans.rollback()
        conn.close()


def test_rls_inactive_coworker_visibility_and_member_delete(pg_conn):
    from app.security import hash_token

    owner_id, store_id, owner_member_id, _ = _provision_tenant(pg_conn, "staff-vis-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "staff-vis-mgr")
    cashier_active_id, _, _, c1_email = _provision_tenant(pg_conn, "staff-vis-c1")
    cashier_inactive_id, _, _, c2_email = _provision_tenant(pg_conn, "staff-vis-c2")
    second_owner_id, _, _, o2_email = _provision_tenant(pg_conn, "staff-vis-o2")

    invited_staff = [
        (mgr_id, mgr_email, "manager", "active"),
        (cashier_active_id, c1_email, "cashier", "active"),
        (cashier_inactive_id, c2_email, "cashier", "inactive"),
        (second_owner_id, o2_email, "owner", "active"),
    ]

    for uid, email, role, member_status in invited_staff:
        _set_rls_user(pg_conn, owner_id)
        pg_conn.execute(
            text(
                """
                INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
                VALUES (:id, :store_id, :email, :role, :token_hash, :created_by, :expires_at)
                """
            ),
            {
                "id": uuid.uuid4(),
                "store_id": store_id,
                "email": email,
                "role": role,
                "token_hash": hash_token(uuid.uuid4().hex),
                "created_by": owner_id,
                "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
            },
        )
        _set_rls_user(pg_conn, uid)
        pg_conn.execute(
            text(
                """
                INSERT INTO public.members (id, user_id, store_id, role, status)
                VALUES (:id, :user_id, :store_id, :role, :status)
                """
            ),
            {
                "id": uuid.uuid4(),
                "user_id": uid,
                "store_id": store_id,
                "role": role,
                "status": member_status,
            },
        )

    # Active owner and active manager can see inactive coworker in public.users & public.members
    for privileged_uid in (owner_id, mgr_id):
        _set_rls_user(pg_conn, privileged_uid)
        assert (
            pg_conn.execute(
                text("SELECT public.shares_store_with_user(:uid)"),
                {"uid": cashier_inactive_id},
            ).scalar()
            is True
        )
        assert (
            pg_conn.execute(
                text("SELECT count(*) FROM public.users WHERE id = :uid"),
                {"uid": cashier_inactive_id},
            ).scalar()
            == 1
        )
        assert (
            pg_conn.execute(
                text("SELECT count(*) FROM public.members WHERE store_id = :sid AND user_id = :uid"),
                {"sid": store_id, "uid": cashier_inactive_id},
            ).scalar()
            == 1
        )

    # Active cashier cannot see inactive coworker, but still sees active coworkers
    _set_rls_user(pg_conn, cashier_active_id)
    assert (
        pg_conn.execute(
            text("SELECT public.shares_store_with_user(:uid)"),
            {"uid": cashier_inactive_id},
        ).scalar()
        is False
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.users WHERE id = :uid"),
            {"uid": cashier_inactive_id},
        ).scalar()
        == 0
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.members WHERE store_id = :sid AND user_id = :uid"),
            {"sid": store_id, "uid": cashier_inactive_id},
        ).scalar()
        == 0
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.users WHERE id = :uid"),
            {"uid": owner_id},
        ).scalar()
        == 1
    )

    # Inactive coworker cannot see active coworkers in public.users
    _set_rls_user(pg_conn, cashier_inactive_id)
    assert (
        pg_conn.execute(
            text("SELECT public.shares_store_with_user(:uid)"),
            {"uid": owner_id},
        ).scalar()
        is False
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.users WHERE id = :uid"),
            {"uid": owner_id},
        ).scalar()
        == 0
    )

    # DELETE policies on public.members: manager cannot delete; owner cannot delete self or another owner
    _set_rls_user(pg_conn, mgr_id)
    assert (
        pg_conn.execute(
            text("DELETE FROM public.members WHERE store_id = :sid AND user_id = :uid"),
            {"sid": store_id, "uid": cashier_inactive_id},
        ).rowcount
        == 0
    )

    _set_rls_user(pg_conn, owner_id)
    assert (
        pg_conn.execute(
            text("DELETE FROM public.members WHERE id = :mid"),
            {"mid": owner_member_id},
        ).rowcount
        == 0
    )
    assert (
        pg_conn.execute(
            text("DELETE FROM public.members WHERE store_id = :sid AND user_id = :uid"),
            {"sid": store_id, "uid": second_owner_id},
        ).rowcount
        == 0
    )
    assert (
        pg_conn.execute(
            text("DELETE FROM public.members WHERE store_id = :sid AND user_id = :uid"),
            {"sid": store_id, "uid": cashier_inactive_id},
        ).rowcount
        == 1
    )


def test_get_postgres_database_url_falls_back_to_main_worktree_env(tmp_path, monkeypatch):
    monkeypatch.delenv("PG_TEST_DATABASE_URL", raising=False)

    worktree_backend = tmp_path / "wt" / "backend"
    worktree_backend.mkdir(parents=True)

    main_env = tmp_path / "main" / "backend" / ".env"
    main_env.parent.mkdir(parents=True)
    main_env.write_text(
        'DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/pasaley"\n',
        encoding="utf-8",
    )

    current_module = sys.modules[__name__]
    monkeypatch.setattr(current_module, "BACKEND_DIR", worktree_backend)
    monkeypatch.setattr(
        current_module,
        "_get_main_worktree_env_file",
        lambda _repo_root: main_env,
    )

    assert (
        _get_postgres_database_url()
        == "postgresql+psycopg://user:pass@localhost:5432/pasaley"
    )


def test_revoked_tokens_rls_user_isolation(pg_conn):
    user_a, _, _, _ = _provision_tenant(pg_conn, "revoked-a")
    user_b, _, _, _ = _provision_tenant(pg_conn, "revoked-b")
    jti_a = f"jti-{uuid.uuid4()}"
    expires_at = datetime.now(timezone.utc) + timedelta(hours=2)

    _set_rls_user(pg_conn, user_a)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.revoked_tokens (jti, user_id, expires_at)
            VALUES (:jti, :uid, :exp)
            """
        ),
        {"jti": jti_a, "uid": user_a, "exp": expires_at},
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.revoked_tokens WHERE jti = :jti"),
            {"jti": jti_a},
        ).scalar()
        == 1
    )

    _set_rls_user(pg_conn, user_b)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.revoked_tokens WHERE jti = :jti"),
            {"jti": jti_a},
        ).scalar()
        == 0
    )
    assert (
        pg_conn.execute(
            text("DELETE FROM public.revoked_tokens WHERE jti = :jti"),
            {"jti": jti_a},
        ).rowcount
        == 0
    )


def test_rls_mark_invoice_pending_payment_cashier_and_restrictions(pg_conn):
    from app.security import hash_token

    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "pay-init-owner-a")
    owner_b, store_b, _, _ = _provision_tenant(pg_conn, "pay-init-owner-b")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "pay-init-cashier")
    manager_id, _, _, manager_email = _provision_tenant(pg_conn, "pay-init-mgr")
    inactive_id, _, _, inactive_email = _provision_tenant(pg_conn, "pay-init-inactive")

    for uid, email, role, member_status in (
        (cashier_id, cashier_email, "cashier", "active"),
        (manager_id, manager_email, "manager", "active"),
        (inactive_id, inactive_email, "cashier", "inactive"),
    ):
        _set_rls_user(pg_conn, owner_a)
        pg_conn.execute(
            text(
                """
                INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
                VALUES (:id, :store_id, :email, :role, :token_hash, :created_by, :expires_at)
                """
            ),
            {
                "id": uuid.uuid4(),
                "store_id": store_a,
                "email": email,
                "role": role,
                "token_hash": hash_token(uuid.uuid4().hex),
                "created_by": owner_a,
                "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
            },
        )
        _set_rls_user(pg_conn, uid)
        pg_conn.execute(
            text(
                """
                INSERT INTO public.members (id, user_id, store_id, role, status)
                VALUES (:id, :user_id, :store_id, :role, :status)
                """
            ),
            {
                "id": uuid.uuid4(),
                "user_id": uid,
                "store_id": store_a,
                "role": role,
                "status": member_status,
            },
        )

    # Seed draft invoices in Store A and Store B
    _set_rls_user(pg_conn, owner_a)
    inv_a = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invoices (
                id, store_id, cashier_user_id, invoice_number,
                subtotal, discount, tax_rate, tax_amount, is_tax_inclusive, total, status
            )
            VALUES (
                :id, :store_id, :uid, :num,
                100.00, 10.00, 0.00, 0.00, false, 90.00, 'draft'
            )
            """
        ),
        {"id": inv_a, "store_id": store_a, "uid": cashier_id, "num": f"INV-{uuid.uuid4().hex[:6]}"},
    )

    _set_rls_user(pg_conn, owner_b)
    inv_b = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invoices (
                id, store_id, cashier_user_id, invoice_number,
                subtotal, discount, tax_rate, tax_amount, is_tax_inclusive, total, status
            )
            VALUES (
                :id, :store_id, :uid, :num,
                200.00, 0.00, 0.00, 0.00, false, 200.00, 'draft'
            )
            """
        ),
        {"id": inv_b, "store_id": store_b, "uid": owner_b, "num": f"INV-{uuid.uuid4().hex[:6]}"},
    )

    # 1. Unauthenticated context cannot call mark_invoice_pending_payment
    _set_rls_user(pg_conn, None)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                {"sid": store_a, "iid": inv_a},
            )

    # 2. Inactive store member cannot call mark_invoice_pending_payment
    _set_rls_user(pg_conn, inactive_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                {"sid": store_a, "iid": inv_a},
            )

    # 3. Cross-store owner (Store B) cannot transition Store A invoice
    _set_rls_user(pg_conn, owner_b)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                {"sid": store_a, "iid": inv_a},
            )

    # 4. Cashier in Store A cannot update another store's invoice or directly alter totals/discounts
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                {"sid": store_a, "iid": inv_b},
            )

    direct_upd = pg_conn.execute(
        text("UPDATE public.invoices SET discount = 50.00, total = 50.00 WHERE id = :iid"),
        {"iid": inv_a},
    )
    assert direct_upd.rowcount == 0

    # 5. Failed initiation inside a transaction rolls back invoice status cleanly
    with pytest.raises(Exception):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                {"sid": store_a, "iid": inv_a},
            )
            # Trigger check constraint violation on payments (negative amount)
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
                    VALUES (:id, :sid, :iid, -10.00, 'khalti_test', 'initiated')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "iid": inv_a},
            )
    assert (
        pg_conn.execute(text("SELECT status FROM public.invoices WHERE id = :iid"), {"iid": inv_a}).scalar()
        == "draft"
    )

    # 6. Active cashier can legitimately initiate payment & mark invoice pending_payment without altering amounts
    pg_conn.execute(
        text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
        {"sid": store_a, "iid": inv_a},
    )
    row = pg_conn.execute(
        text("SELECT status, subtotal, discount, tax_amount, total FROM public.invoices WHERE id = :iid"),
        {"iid": inv_a},
    ).one()
    assert row.status == "pending_payment"
    assert float(row.subtotal) == 100.00
    assert float(row.discount) == 10.00
    assert float(row.tax_amount) == 0.00
    assert float(row.total) == 90.00

    # 7. Manager & owner retain direct UPDATE rights via invoices_update_managers and can use the function
    _set_rls_user(pg_conn, manager_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.invoices SET status = 'pending' WHERE id = :iid"),
            {"iid": inv_a},
        ).rowcount
        == 1
    )
    pg_conn.execute(
        text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
        {"sid": store_a, "iid": inv_a},
    )
    assert (
        pg_conn.execute(text("SELECT status FROM public.invoices WHERE id = :iid"), {"iid": inv_a}).scalar()
        == "pending_payment"
    )

    # 8. Invalid status transitions (paid, cancelled, refunded) are rejected
    _set_rls_user(pg_conn, owner_a)
    for terminal_status in ("paid", "cancelled", "refunded"):
        pg_conn.execute(
            text("UPDATE public.invoices SET status = :st WHERE id = :iid"),
            {"st": terminal_status, "iid": inv_a},
        )
        _set_rls_user(pg_conn, cashier_id)
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(
                    text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                    {"sid": store_a, "iid": inv_a},
                )
        _set_rls_user(pg_conn, owner_a)
        assert (
            pg_conn.execute(text("SELECT status FROM public.invoices WHERE id = :iid"), {"iid": inv_a}).scalar()
            == terminal_status
        )


def test_rls_payments_hardening_and_finalize_verified_invoice(pg_conn):
    if (
        pg_conn.execute(
            text("SELECT to_regprocedure('public.finalize_verified_invoice(uuid, uuid)')")
        ).scalar()
        is None
    ):
        pytest.skip("Migration a3d1f8c2e4b9 has not been applied to the target PostgreSQL database yet")

    from app.security import hash_token

    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "fin-owner-a")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "fin-cashier")

    _set_rls_user(pg_conn, owner_a)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :store_id, :email, 'cashier', :token_hash, :created_by, :expires_at)
            """
        ),
        {
            "id": uuid.uuid4(),
            "store_id": store_a,
            "email": cashier_email,
            "token_hash": hash_token(uuid.uuid4().hex),
            "created_by": owner_a,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )
    _set_rls_user(pg_conn, cashier_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.members (id, user_id, store_id, role, status)
            VALUES (:id, :user_id, :store_id, 'cashier', 'active')
            """
        ),
        {"id": uuid.uuid4(), "user_id": cashier_id, "store_id": store_a},
    )

    _set_rls_user(pg_conn, owner_a)
    prod_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.products (id, store_id, name, price, stock)
            VALUES (:id, :sid, 'RLS Tea', 100.00, 5)
            """
        ),
        {"id": prod_id, "sid": store_a},
    )

    def _seed_invoice(order_type: str, qty: int, total: float):
        iid = uuid.uuid4()
        pg_conn.execute(
            text(
                """
                INSERT INTO public.invoices (
                    id, store_id, cashier_user_id, invoice_number,
                    subtotal, discount, tax_rate, tax_amount, is_tax_inclusive, total, status, order_type
                )
                VALUES (
                    :id, :sid, :uid, :num,
                    :tot, 0.00, 0.00, 0.00, false, :tot, 'pending_payment', :otype
                )
                """
            ),
            {"id": iid, "sid": store_a, "uid": cashier_id, "num": f"INV-{uuid.uuid4().hex[:6]}", "tot": total, "otype": order_type},
        )
        pg_conn.execute(
            text(
                """
                INSERT INTO public.items (id, store_id, invoice_id, product_id, qty, unit_price, product_name_snapshot, line_total)
                VALUES (:id, :sid, :iid, :pid, :qty, 100.00, 'RLS Tea', :tot)
                """
            ),
            {"id": uuid.uuid4(), "sid": store_a, "iid": iid, "pid": prod_id, "qty": qty, "tot": total},
        )
        return iid

    inv_sale = _seed_invoice("sale", 2, 200.00)
    inv_bad_type = _seed_invoice("return", 1, 100.00)
    inv_short_stock = _seed_invoice("sale", 99, 9900.00)

    # 1. Cashier cannot directly INSERT a payment with status='verified' or UPDATE to 'verified'
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(Exception):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
                    VALUES (:id, :sid, :iid, 200.00, 'khalti_test', 'verified')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "iid": inv_sale},
            )

    pay_sale = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
            VALUES (:id, :sid, :iid, 200.00, 'khalti_test', 'initiated')
            """
        ),
        {"id": pay_sale, "sid": store_a, "iid": inv_sale},
    )
    with pytest.raises(Exception):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("UPDATE public.payments SET status = 'verified' WHERE id = :pid"),
                {"pid": pay_sale},
            )

    # Sensitive payment fields (amount, invoice_id, store_id, provider_ref, verified_at) cannot be updated directly
    for col_stmt in (
        "UPDATE public.payments SET amount = 1.00 WHERE id = :pid",
        "UPDATE public.payments SET provider_ref = 'SPOOF' WHERE id = :pid",
        "UPDATE public.payments SET verified_at = NOW() WHERE id = :pid",
    ):
        with pytest.raises(Exception):
            with pg_conn.begin_nested():
                pg_conn.execute(text(col_stmt), {"pid": pay_sale})

    # 2. mark_payment_verified + finalize_verified_invoice succeed for sale and deduct stock once
    pg_conn.execute(text("SELECT public.mark_payment_verified(:sid, :pid, NULL)"), {"sid": store_a, "pid": pay_sale})
    pg_conn.execute(text("SELECT public.finalize_verified_invoice(:sid, :iid)"), {"sid": store_a, "iid": inv_sale})
    assert pg_conn.execute(text("SELECT stock FROM public.products WHERE id = :pid"), {"pid": prod_id}).scalar() == 3

    # Repeated finalization is idempotent
    pg_conn.execute(text("SELECT public.finalize_verified_invoice(:sid, :iid)"), {"sid": store_a, "iid": inv_sale})
    assert pg_conn.execute(text("SELECT stock FROM public.products WHERE id = :pid"), {"pid": prod_id}).scalar() == 3

    # Unsupported order_type fails
    pay_bad = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
            VALUES (:id, :sid, :iid, 100.00, 'khalti_test', 'initiated')
            """
        ),
        {"id": pay_bad, "sid": store_a, "iid": inv_bad_type},
    )
    pg_conn.execute(text("SELECT public.mark_payment_verified(:sid, :pid, NULL)"), {"sid": store_a, "pid": pay_bad})
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(text("SELECT public.finalize_verified_invoice(:sid, :iid)"), {"sid": store_a, "iid": inv_bad_type})

    # Insufficient stock rolls back cleanly
    pay_short = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
            VALUES (:id, :sid, :iid, 9900.00, 'khalti_test', 'initiated')
            """
        ),
        {"id": pay_short, "sid": store_a, "iid": inv_short_stock},
    )
    pg_conn.execute(text("SELECT public.mark_payment_verified(:sid, :pid, NULL)"), {"sid": store_a, "pid": pay_short})
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(text("SELECT public.finalize_verified_invoice(:sid, :iid)"), {"sid": store_a, "iid": inv_short_stock})
    assert pg_conn.execute(text("SELECT stock FROM public.products WHERE id = :pid"), {"pid": prod_id}).scalar() == 3
