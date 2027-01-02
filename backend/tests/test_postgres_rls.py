"""Automated tests for PostgreSQL Row-Level Security (RLS) policies and security functions."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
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
    "notification_reads",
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


def _add_store_member(
    conn,
    *,
    owner_id: uuid.UUID,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    email: str,
    role: str,
    status: str = "active",
    custom_permissions_json: str | None = None,
) -> None:
    from app.security import hash_token

    _set_rls_user(conn, owner_id)
    conn.execute(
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

    _set_rls_user(conn, user_id)
    conn.execute(
        text(
            """
            INSERT INTO public.members (id, user_id, store_id, role, status)
            VALUES (:id, :user_id, :store_id, :role, :status)
            """
        ),
        {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "store_id": store_id,
            "role": role,
            "status": status,
        },
    )

    if custom_permissions_json is not None:
        _set_rls_user(conn, owner_id)
        conn.execute(
            text(
                """
                UPDATE public.members
                SET custom_permissions_json = :perms
                WHERE store_id = :store_id AND user_id = :user_id
                """
            ),
            {"perms": custom_permissions_json, "store_id": store_id, "user_id": user_id},
        )


def test_has_store_permission_parity_and_edge_cases(pg_conn):
    import json
    from app.dependencies import ALL_PERMISSIONS, OWNER_ONLY_PERMISSIONS, resolve_member_permissions

    owner_id, store_id, _, _ = _provision_tenant(pg_conn, "perm-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "perm-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "perm-cashier")
    inactive_id, _, _, inactive_email = _provision_tenant(pg_conn, "perm-inactive")

    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_id,
        user_id=mgr_id,
        email=mgr_email,
        role="manager",
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_id,
        user_id=cashier_id,
        email=cashier_email,
        role="cashier",
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_id,
        user_id=inactive_id,
        email=inactive_email,
        role="manager",
        status="inactive",
    )

    # 1. Exact parity between SQL has_store_permission and Python resolve_member_permissions
    for uid, role in ((owner_id, "owner"), (mgr_id, "manager"), (cashier_id, "cashier")):
        _set_rls_user(pg_conn, uid)
        expected = resolve_member_permissions(role, None)
        for perm in sorted(ALL_PERMISSIONS):
            actual = pg_conn.execute(
                text("SELECT public.has_store_permission(:sid, :perm)"),
                {"sid": store_id, "perm": perm},
            ).scalar()
            assert actual is (perm in expected), f"Parity mismatch for role={role}, perm={perm}"

    # 2. Custom permissions for cashier, stripping owner-only & unknown keys
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            UPDATE public.members
            SET custom_permissions_json = :perms
            WHERE store_id = :sid AND user_id = :uid
            """
        ),
        {
            "perms": json.dumps(
                ["product:write", "ai:propose", "ai:approve", "store:manage", "staff:manage", "unknown:perm"]
            ),
            "sid": store_id,
            "uid": cashier_id,
        },
    )
    _set_rls_user(pg_conn, cashier_id)
    for granted in ("product:write", "ai:propose", "ai:approve"):
        assert pg_conn.execute(
            text("SELECT public.has_store_permission(:sid, :perm)"),
            {"sid": store_id, "perm": granted},
        ).scalar() is True
    for denied in (*OWNER_ONLY_PERMISSIONS, "unknown:perm"):
        assert pg_conn.execute(
            text("SELECT public.has_store_permission(:sid, :perm)"),
            {"sid": store_id, "perm": denied},
        ).scalar() is False

    # 3. Malformed, whitespace-only, and non-array JSON safely return False without raising SQL errors
    for bad_json in ("{bad", "{}", "null", "   "):
        _set_rls_user(pg_conn, owner_id)
        pg_conn.execute(
            text(
                """
                UPDATE public.members
                SET custom_permissions_json = :perms
                WHERE store_id = :sid AND user_id = :uid
                """
            ),
            {"perms": bad_json, "sid": store_id, "uid": cashier_id},
        )
        _set_rls_user(pg_conn, cashier_id)
        assert pg_conn.execute(
            text("SELECT public.has_store_permission(:sid, 'product:write')"),
            {"sid": store_id},
        ).scalar() is False

    # 3b. NULL arguments safely return False
    assert pg_conn.execute(
        text("SELECT public.has_store_permission(NULL, 'product:read')")
    ).scalar() is False
    assert pg_conn.execute(
        text("SELECT public.has_store_permission(:sid, NULL)"),
        {"sid": store_id},
    ).scalar() is False

    # 4. Inactive member and unauthenticated context return False
    _set_rls_user(pg_conn, inactive_id)
    assert pg_conn.execute(
        text("SELECT public.has_store_permission(:sid, 'product:write')"),
        {"sid": store_id},
    ).scalar() is False

    _set_rls_user(pg_conn, None)
    assert pg_conn.execute(
        text("SELECT public.has_store_permission(:sid, 'product:read')"),
        {"sid": store_id},
    ).scalar() is False


def test_rls_operational_writes_by_role_custom_permissions_and_cross_tenant(pg_conn):
    import json

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "ops-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "ops-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "ops-cashier")
    custom_cashier_id, _, _, custom_email = _provision_tenant(pg_conn, "ops-custom")
    other_owner_id, _, _, _ = _provision_tenant(pg_conn, "ops-other")

    for uid, email, role in (
        (mgr_id, mgr_email, "manager"),
        (cashier_id, cashier_email, "cashier"),
        (custom_cashier_id, custom_email, "cashier"),
    ):
        _add_store_member(
            pg_conn,
            owner_id=owner_id,
            store_id=store_a,
            user_id=uid,
            email=email,
            role=role,
        )

    def _set_custom_perms(perms: list[str]) -> None:
        _set_rls_user(pg_conn, owner_id)
        pg_conn.execute(
            text(
                """
                UPDATE public.members
                SET custom_permissions_json = :perms
                WHERE store_id = :sid AND user_id = :uid
                """
            ),
            {"perms": json.dumps(perms), "sid": store_a, "uid": custom_cashier_id},
        )

    # --- Products: INSERT requires product:write; UPDATE allows product:write | pos:checkout | ai:approve ---
    seed_prod_id = uuid.uuid4()
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.products (id, store_id, name, sku, category, unit_type, price, cost_price, stock, low_stock_threshold)
            VALUES (:id, :sid, 'Seed Tea', :sku, 'Beverages', 'pcs', 50.00, 30.00, 100, 5)
            """
        ),
        {"id": seed_prod_id, "sid": store_a, "sku": f"SEED-{uuid.uuid4().hex[:6]}"},
    )

    # Owner and manager can INSERT and UPDATE products
    for uid, label in ((owner_id, "owner"), (mgr_id, "manager")):
        _set_rls_user(pg_conn, uid)
        pid = uuid.uuid4()
        pg_conn.execute(
            text(
                """
                INSERT INTO public.products (id, store_id, name, sku, category, unit_type, price, cost_price, stock, low_stock_threshold)
                VALUES (:id, :sid, :name, :sku, 'Beverages', 'pcs', 40.00, 20.00, 10, 2)
                """
            ),
            {"id": pid, "sid": store_a, "name": f"Prod-{label}", "sku": f"SKU-{uuid.uuid4().hex[:6]}"},
        )
        assert pg_conn.execute(
            text("UPDATE public.products SET stock = 12 WHERE id = :id"),
            {"id": pid},
        ).rowcount == 1

    # Default cashier cannot INSERT products, but can UPDATE stock (pos:checkout)
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.products (id, store_id, name, sku, category, unit_type, price, cost_price, stock, low_stock_threshold)
                    VALUES (:id, :sid, 'Cashier Blocked', :sku, 'General', 'pcs', 10.00, 5.00, 1, 1)
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "sku": f"NO-{uuid.uuid4().hex[:6]}"},
            )
    assert pg_conn.execute(
        text("UPDATE public.products SET stock = 99 WHERE id = :id"),
        {"id": seed_prod_id},
    ).rowcount == 1

    # Cashier with custom product:write can INSERT products
    _set_custom_perms(["product:write"])
    _set_rls_user(pg_conn, custom_cashier_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.products (id, store_id, name, sku, category, unit_type, price, cost_price, stock, low_stock_threshold)
            VALUES (:id, :sid, 'Custom Cashier Prod', :sku, 'General', 'pcs', 15.00, 8.00, 5, 1)
            """
        ),
        {"id": uuid.uuid4(), "sid": store_a, "sku": f"CC-{uuid.uuid4().hex[:6]}"},
    )

    # --- Stock movements: INSERT allows pos:checkout | product:write | ai:approve ---
    for uid in (owner_id, mgr_id, cashier_id):
        _set_rls_user(pg_conn, uid)
        pg_conn.execute(
            text(
                """
                INSERT INTO public.stock_movements (id, store_id, product_id, quantity_change, movement_type, balance_after)
                VALUES (:id, :sid, :pid, -1, 'sale', 98)
                """
            ),
            {"id": uuid.uuid4(), "sid": store_a, "pid": seed_prod_id},
        )

    # Cashier with custom product:write can INSERT restock/adjustment movements (e.g. import-csv, adjust-stock)
    _set_rls_user(pg_conn, custom_cashier_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.stock_movements (id, store_id, product_id, quantity_change, movement_type, reference_type, balance_after)
            VALUES (:id, :sid, :pid, 5, 'restock', 'csv_import', 103)
            """
        ),
        {"id": uuid.uuid4(), "sid": store_a, "pid": seed_prod_id},
    )

    _set_rls_user(pg_conn, other_owner_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.stock_movements (id, store_id, product_id, quantity_change, movement_type, balance_after)
                    VALUES (:id, :sid, :pid, -1, 'sale', 97)
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "pid": seed_prod_id},
            )

    # --- Invoices & Payments: INSERT + UPDATE allowed for every active member; cross-tenant denied ---
    for uid, role_tag in ((owner_id, "own"), (mgr_id, "mgr"), (cashier_id, "csh")):
        _set_rls_user(pg_conn, uid)
        inv_id = uuid.uuid4()
        pay_id = uuid.uuid4()
        pg_conn.execute(
            text(
                """
                INSERT INTO public.invoices (id, store_id, cashier_user_id, invoice_number, subtotal, discount, total, status)
                VALUES (:id, :sid, :uid, :num, 100.00, 0.00, 100.00, 'draft')
                """
            ),
            {"id": inv_id, "sid": store_a, "uid": uid, "num": f"INV-{role_tag}-{uuid.uuid4().hex[:6]}"},
        )
        assert pg_conn.execute(
            text("UPDATE public.invoices SET status = 'paid' WHERE id = :id"),
            {"id": inv_id},
        ).rowcount == 1

        pg_conn.execute(
            text(
                """
                INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
                VALUES (:id, :sid, :iid, 100.00, 'cash', 'initiated')
                """
            ),
            {"id": pay_id, "sid": store_a, "iid": inv_id},
        )
        assert pg_conn.execute(
            text("UPDATE public.payments SET status = 'failed' WHERE id = :id"),
            {"id": pay_id},
        ).rowcount == 1

    # Cross-tenant denial on invoices and payments
    _set_rls_user(pg_conn, other_owner_id)
    assert pg_conn.execute(
        text("UPDATE public.invoices SET status = 'cancelled' WHERE store_id = :sid"),
        {"sid": store_a},
    ).rowcount == 0
    assert pg_conn.execute(
        text("UPDATE public.payments SET status = 'failed' WHERE store_id = :sid"),
        {"sid": store_a},
    ).rowcount == 0
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.invoices (id, store_id, cashier_user_id, invoice_number, subtotal, discount, total, status)
                    VALUES (:id, :sid, :uid, :num, 10.00, 0.00, 10.00, 'draft')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": other_owner_id, "num": f"BAD-{uuid.uuid4().hex[:6]}"},
            )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
                    VALUES (:id, :sid, :iid, 10.00, 'cash', 'initiated')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "iid": inv_id},
            )

    # --- Restock batches & lines: INSERT requires ai:propose; UPDATE requires ai:approve ---
    for uid in (owner_id, mgr_id):
        _set_rls_user(pg_conn, uid)
        batch_id = uuid.uuid4()
        line_id = uuid.uuid4()
        pg_conn.execute(
            text(
                """
                INSERT INTO public.restock_batches (id, store_id, created_by, prompt, status)
                VALUES (:id, :sid, :uid, 'Restock tea', 'pending_review')
                """
            ),
            {"id": batch_id, "sid": store_a, "uid": uid},
        )
        pg_conn.execute(
            text(
                """
                INSERT INTO public.restock_lines (id, store_id, batch_id, product_id, ai_product_name, suggested_quantity, status)
                VALUES (:id, :sid, :bid, :pid, 'Seed Tea', 10, 'pending')
                """
            ),
            {"id": line_id, "sid": store_a, "bid": batch_id, "pid": seed_prod_id},
        )
        assert pg_conn.execute(
            text("UPDATE public.restock_batches SET status = 'approved' WHERE id = :id"),
            {"id": batch_id},
        ).rowcount == 1
        assert pg_conn.execute(
            text("UPDATE public.restock_lines SET status = 'approved' WHERE id = :id"),
            {"id": line_id},
        ).rowcount == 1

    # Default cashier cannot INSERT or UPDATE restock_batches / restock_lines
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.restock_batches (id, store_id, created_by, prompt, status)
                    VALUES (:id, :sid, :uid, 'Blocked', 'pending_review')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": cashier_id},
            )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.restock_lines (id, store_id, batch_id, product_id, ai_product_name, suggested_quantity, status)
                    VALUES (:id, :sid, :bid, :pid, 'Blocked', 5, 'pending')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "bid": batch_id, "pid": seed_prod_id},
            )
    assert pg_conn.execute(
        text("UPDATE public.restock_batches SET status = 'rejected' WHERE id = :id"),
        {"id": batch_id},
    ).rowcount == 0
    assert pg_conn.execute(
        text("UPDATE public.restock_lines SET status = 'rejected' WHERE id = :id"),
        {"id": line_id},
    ).rowcount == 0

    # Custom cashier with ai:propose can INSERT, but still cannot UPDATE
    _set_custom_perms(["ai:propose"])
    _set_rls_user(pg_conn, custom_cashier_id)
    prop_batch_id = uuid.uuid4()
    prop_line_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.restock_batches (id, store_id, created_by, prompt, status)
            VALUES (:id, :sid, :uid, 'Custom propose', 'pending_review')
            """
        ),
        {"id": prop_batch_id, "sid": store_a, "uid": custom_cashier_id},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.restock_lines (id, store_id, batch_id, product_id, ai_product_name, suggested_quantity, status)
            VALUES (:id, :sid, :bid, :pid, 'Seed Tea', 5, 'pending')
            """
        ),
        {"id": prop_line_id, "sid": store_a, "bid": prop_batch_id, "pid": seed_prod_id},
    )
    assert pg_conn.execute(
        text("UPDATE public.restock_batches SET status = 'approved' WHERE id = :id"),
        {"id": prop_batch_id},
    ).rowcount == 0
    assert pg_conn.execute(
        text("UPDATE public.restock_lines SET status = 'approved' WHERE id = :id"),
        {"id": prop_line_id},
    ).rowcount == 0

    # Custom cashier with ai:approve can UPDATE, but cannot INSERT
    _set_custom_perms(["ai:approve"])
    _set_rls_user(pg_conn, custom_cashier_id)
    assert pg_conn.execute(
        text("UPDATE public.restock_batches SET status = 'approved' WHERE id = :id"),
        {"id": prop_batch_id},
    ).rowcount == 1
    assert pg_conn.execute(
        text("UPDATE public.restock_lines SET status = 'approved' WHERE id = :id"),
        {"id": prop_line_id},
    ).rowcount == 1
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.restock_batches (id, store_id, created_by, prompt, status)
                    VALUES (:id, :sid, :uid, 'Blocked approve-only', 'pending_review')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": custom_cashier_id},
            )

    # Cross-tenant denial on restock_batches & restock_lines
    _set_rls_user(pg_conn, other_owner_id)
    assert pg_conn.execute(
        text("UPDATE public.restock_batches SET status = 'rejected' WHERE id = :id"),
        {"id": prop_batch_id},
    ).rowcount == 0
    assert pg_conn.execute(
        text("UPDATE public.restock_lines SET status = 'rejected' WHERE id = :id"),
        {"id": prop_line_id},
    ).rowcount == 0
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.restock_batches (id, store_id, created_by, prompt, status)
                    VALUES (:id, :sid, :uid, 'Cross tenant', 'pending_review')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": other_owner_id},
            )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.restock_lines (id, store_id, batch_id, product_id, ai_product_name, suggested_quantity, status)
                    VALUES (:id, :sid, :bid, :pid, 'Cross tenant', 5, 'pending')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "bid": prop_batch_id, "pid": seed_prod_id},
            )


def test_rls_owner_select_for_update_on_members(pg_conn):
    from app.security import hash_token

    owner_id, store_id, owner_member_id, _ = _provision_tenant(pg_conn, "rls-owner-lock")
    co_owner_id, _, _, co_owner_email = _provision_tenant(pg_conn, "rls-coowner-lock")
    outsider_id, _, _, _ = _provision_tenant(pg_conn, "rls-outsider-lock")

    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :store_id, :email, 'owner', :token_hash, :created_by, :expires_at)
            """
        ),
        {
            "id": uuid.uuid4(),
            "store_id": store_id,
            "email": co_owner_email,
            "token_hash": hash_token(uuid.uuid4().hex),
            "created_by": owner_id,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )

    co_owner_member_id = uuid.uuid4()
    _set_rls_user(pg_conn, co_owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.members (id, user_id, store_id, role, status)
            VALUES (:id, :user_id, :store_id, 'owner', 'active')
            """
        ),
        {"id": co_owner_member_id, "user_id": co_owner_id, "store_id": store_id},
    )

    # Active owner under pasaley_app can lock all active owner rows via SELECT ... FOR UPDATE
    _set_rls_user(pg_conn, owner_id)
    locked_ids = pg_conn.execute(
        text(
            """
            SELECT id FROM public.members
            WHERE store_id = :sid AND role = 'owner' AND status = 'active'
            ORDER BY id ASC
            FOR UPDATE
            """
        ),
        {"sid": store_id},
    ).scalars().all()
    assert set(locked_ids) == {owner_member_id, co_owner_member_id}

    # Cross-tenant user sees zero rows under SELECT ... FOR UPDATE
    _set_rls_user(pg_conn, outsider_id)
    outsider_locked = pg_conn.execute(
        text(
            """
            SELECT id FROM public.members
            WHERE store_id = :sid AND role = 'owner' AND status = 'active'
            ORDER BY id ASC
            FOR UPDATE
            """
        ),
        {"sid": store_id},
    ).scalars().all()
    assert outsider_locked == []


def test_rls_products_permanent_delete_permissions_and_fk_guard(pg_conn):
    import json

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "pdel-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "pdel-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "pdel-cashier")
    custom_cashier_id, _, _, custom_email = _provision_tenant(pg_conn, "pdel-custom")
    other_owner_id, _, _, _ = _provision_tenant(pg_conn, "pdel-other")

    for uid, email, role, perms in (
        (mgr_id, mgr_email, "manager", None),
        (cashier_id, cashier_email, "cashier", None),
        (custom_cashier_id, custom_email, "cashier", json.dumps(["product:write"])),
    ):
        _add_store_member(
            pg_conn,
            owner_id=owner_id,
            store_id=store_a,
            user_id=uid,
            email=email,
            role=role,
            custom_permissions_json=perms,
        )

    _set_rls_user(pg_conn, owner_id)
    prod_ids: dict[str, uuid.UUID] = {}
    for key in ("owner", "mgr", "custom", "referenced"):
        pid = uuid.uuid4()
        pg_conn.execute(
            text(
                """
                INSERT INTO public.products (
                    id, store_id, name, sku, category, unit_type,
                    price, cost_price, stock, low_stock_threshold
                )
                VALUES (
                    :id, :sid, :name, :sku, 'General', 'pcs',
                    20.00, 10.00, 5, 1
                )
                """
            ),
            {"id": pid, "sid": store_a, "name": f"Del-{key}", "sku": f"DEL-{key}-{uuid.uuid4().hex[:6]}"},
        )
        prod_ids[key] = pid

    pg_conn.execute(
        text(
            """
            INSERT INTO public.stock_movements (id, store_id, product_id, quantity_change, movement_type, balance_after)
            VALUES (:id, :sid, :pid, 5, 'restock', 5)
            """
        ),
        {"id": uuid.uuid4(), "sid": store_a, "pid": prod_ids["referenced"]},
    )

    # Default cashier and cross-tenant owner cannot delete products
    _set_rls_user(pg_conn, cashier_id)
    assert (
        pg_conn.execute(
            text("DELETE FROM public.products WHERE id = :pid"),
            {"pid": prod_ids["owner"]},
        ).rowcount
        == 0
    )

    _set_rls_user(pg_conn, other_owner_id)
    assert (
        pg_conn.execute(
            text("DELETE FROM public.products WHERE id = :pid"),
            {"pid": prod_ids["owner"]},
        ).rowcount
        == 0
    )

    # Owner, manager, and cashier with custom product:write can delete unreferenced products
    for uid, key in ((owner_id, "owner"), (mgr_id, "mgr"), (custom_cashier_id, "custom")):
        _set_rls_user(pg_conn, uid)
        assert (
            pg_conn.execute(
                text("DELETE FROM public.products WHERE id = :pid"),
                {"pid": prod_ids[key]},
            ).rowcount
            == 1
        )

    # Referenced product delete is still blocked by DB foreign key constraints
    _set_rls_user(pg_conn, owner_id)
    with pytest.raises(IntegrityError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("DELETE FROM public.products WHERE id = :pid"),
                {"pid": prod_ids["referenced"]},
            )


def test_rls_owner_only_governance_on_stores_members_and_invites(pg_conn):
    from app.security import hash_token

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "gov-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "gov-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "gov-cashier")
    invitee_id, _, _, invitee_email = _provision_tenant(pg_conn, "gov-invitee")

    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=mgr_id,
        email=mgr_email,
        role="manager",
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=cashier_id,
        email=cashier_email,
        role="cashier",
    )

    _set_rls_user(pg_conn, owner_id)
    invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'cashier', :th, :cb, :exp)
            """
        ),
        {
            "id": invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_id,
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )

    # Manager cannot update store, update members, or read/insert/update invites
    _set_rls_user(pg_conn, mgr_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.stores SET name = 'Manager Renamed' WHERE id = :sid"),
            {"sid": store_a},
        ).rowcount
        == 0
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.members SET role = 'owner' WHERE store_id = :sid AND user_id = :uid"),
            {"sid": store_a, "uid": cashier_id},
        ).rowcount
        == 0
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.invites WHERE id = :iid"),
            {"iid": invite_id},
        ).scalar()
        == 0
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET revoked_at = now() WHERE id = :iid"),
            {"iid": invite_id},
        ).rowcount
        == 0
    )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
                    VALUES (:id, :sid, 'blocked@example.com', 'cashier', :th, :cb, :exp)
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "sid": store_a,
                    "th": hash_token(uuid.uuid4().hex),
                    "cb": mgr_id,
                    "exp": datetime.now(timezone.utc) + timedelta(days=1),
                },
            )

    # Owner can update store, update member, and read/update invites
    _set_rls_user(pg_conn, owner_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.stores SET name = 'Owner Renamed' WHERE id = :sid"),
            {"sid": store_a},
        ).rowcount
        == 1
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.members SET salary_amount = 15000.00 WHERE store_id = :sid AND user_id = :uid"),
            {"sid": store_a, "uid": cashier_id},
        ).rowcount
        == 1
    )
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.invites WHERE id = :iid"),
            {"iid": invite_id},
        ).scalar()
        == 1
    )
    revokable_invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, 'revoke-check@example.com', 'cashier', :th, :cb, :exp)
            """
        ),
        {
            "id": revokable_invite_id,
            "sid": store_a,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_id,
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET revoked_at = now() WHERE id = :iid"),
            {"iid": revokable_invite_id},
        ).rowcount
        == 1
    )

    # Invitee can still view and accept their own invite and insert their membership
    _set_rls_user(pg_conn, invitee_id)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.invites WHERE id = :iid"),
            {"iid": invite_id},
        ).scalar()
        == 1
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.members (id, user_id, store_id, role, status)
            VALUES (:id, :uid, :sid, 'cashier', 'active')
            """
        ),
        {"id": uuid.uuid4(), "uid": invitee_id, "sid": store_a},
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET accepted_at = now() WHERE id = :iid"),
            {"iid": invite_id},
        ).rowcount
        == 1
    )


def test_schema_drift_constraints_enforced_on_postgres(pg_conn):
    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "drift-owner")
    _set_rls_user(pg_conn, owner_id)

    # 1. ck_invoice_amounts_nonnegative rejects negative tax_amount
    with pytest.raises(IntegrityError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.invoices (
                        id, store_id, cashier_user_id, invoice_number,
                        subtotal, discount, tax_rate, tax_amount, total, status
                    )
                    VALUES (
                        :id, :sid, :uid, :num,
                        100.00, 0.00, 13.00, -1.00, 99.00, 'draft'
                    )
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "sid": store_a,
                    "uid": owner_id,
                    "num": f"NEG-TAX-{uuid.uuid4().hex[:6]}",
                },
            )

    # 2. invoices_party_id_fkey rejects nonexistent party_id
    with pytest.raises(IntegrityError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.invoices (
                        id, store_id, cashier_user_id, invoice_number,
                        subtotal, discount, tax_rate, tax_amount, total, status, party_id
                    )
                    VALUES (
                        :id, :sid, :uid, :num,
                        100.00, 0.00, 0.00, 0.00, 100.00, 'draft', :pid
                    )
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "sid": store_a,
                    "uid": owner_id,
                    "num": f"BAD-PARTY-{uuid.uuid4().hex[:6]}",
                    "pid": uuid.uuid4(),
                },
            )

    # 3. uq_notification_preferences_store_user rejects duplicate (store_id, user_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_preferences (id, store_id, user_id)
            VALUES (:id, :sid, :uid)
            """
        ),
        {"id": uuid.uuid4(), "sid": store_a, "uid": owner_id},
    )
    with pytest.raises(IntegrityError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.notification_preferences (id, store_id, user_id)
                    VALUES (:id, :sid, :uid)
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": owner_id},
            )


def test_notification_preference_enforcement_under_pasaley_app_rls(pg_conn):
    from sqlalchemy.orm import Session
    from app.services.audit_service import create_notification

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "notif-rls-owner")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "notif-rls-cashier")
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=cashier_id,
        email=cashier_email,
        role="cashier",
    )

    # Owner disables transaction_alerts; cashier has no preference row (defaults enabled).
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_preferences (
                id, store_id, user_id, transaction_alerts, stock_alerts, in_app_enabled
            )
            VALUES (:id, :sid, :uid, false, true, true)
            """
        ),
        {"id": uuid.uuid4(), "sid": store_a, "uid": owner_id},
    )

    # Under cashier RLS context, create_notification reads members + notification_preferences
    # and still creates the notification because cashier has not opted out.
    _set_rls_user(pg_conn, cashier_id)
    session = Session(bind=pg_conn, autoflush=False, autocommit=False)
    created = create_notification(
        session,
        store_id=store_a,
        category="transaction",
        title="Sale Completed",
        message="INV-100 finalized",
    )
    session.flush()
    assert created is not None

    # Cashier also disables transaction_alerts -> all active members opted out -> suppressed.
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_preferences (
                id, store_id, user_id, transaction_alerts, stock_alerts, in_app_enabled
            )
            VALUES (:id, :sid, :uid, false, true, true)
            """
        ),
        {"id": uuid.uuid4(), "sid": store_a, "uid": cashier_id},
    )
    suppressed = create_notification(
        session,
        store_id=store_a,
        category="transaction",
        title="Sale Completed",
        message="INV-101 finalized",
    )
    assert suppressed is None
    session.close()


def test_create_store_seeds_accounting_and_audit_under_pasaley_app_rls(pg_conn):
    from sqlalchemy.orm import Session
    from app.database import set_rls_creating_store_context
    from app.models.accounting import CashAccount, LedgerCategory
    from app.models.member import StockMember
    from app.models.store import Store
    from app.routes.accounting import seed_store_accounting_defaults
    from app.services.audit_service import log_audit

    owner_id, _, _, _ = _provision_tenant(pg_conn, "create-store-rls")
    _set_rls_user(pg_conn, owner_id)

    session = Session(bind=pg_conn, autoflush=False, autocommit=False)
    new_store_id = uuid.uuid4()
    set_rls_creating_store_context(session, new_store_id)
    try:
        store = Store(
            id=new_store_id,
            name="RLS Created Store",
            theme_color="#D81B60",
            currency_code="NPR",
            setup_completed=True,
        )
        session.add(store)
        session.flush()

        session.add(StockMember(user_id=owner_id, store_id=store.id, role="owner", is_active=True))
        # Must flush owner StockMember before seeding accounting defaults under pasaley_app RLS.
        session.flush()

        seed_store_accounting_defaults(session, store.id)
        log_audit(
            session,
            store_id=store.id,
            actor_user_id=owner_id,
            actor_name="Create Store Owner",
            action="store.create",
            entity_type="store",
            entity_id=str(store.id),
            summary="Created workspace 'RLS Created Store'",
        )
        session.flush()
    finally:
        set_rls_creating_store_context(session, None)

    assert "rls_creating_store_id" not in session.info
    assert session.query(CashAccount).filter(CashAccount.store_id == new_store_id).count() == 1
    assert session.query(LedgerCategory).filter(LedgerCategory.store_id == new_store_id).count() >= 1
    session.close()


def test_rls_audit_events_select_and_append_only(pg_conn):
    import json
    from sqlalchemy.orm import Session
    from app.services.audit_service import log_audit

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "audit-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "audit-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "audit-cashier")
    auditor_cashier_id, _, _, auditor_email = _provision_tenant(pg_conn, "audit-custom")
    outsider_id, _, _, _ = _provision_tenant(pg_conn, "audit-outsider")

    _add_store_member(pg_conn, owner_id=owner_id, store_id=store_a, user_id=mgr_id, email=mgr_email, role="manager")
    _add_store_member(
        pg_conn, owner_id=owner_id, store_id=store_a, user_id=cashier_id, email=cashier_email, role="cashier"
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=auditor_cashier_id,
        email=auditor_email,
        role="cashier",
        custom_permissions_json=json.dumps(["audit:read"]),
    )

    # Cashier can INSERT via log_audit() + flush() without SELECT visibility (no RETURNING failure)
    _set_rls_user(pg_conn, cashier_id)
    session = Session(bind=pg_conn, autoflush=False, autocommit=False)
    event = log_audit(
        session,
        store_id=store_a,
        actor_user_id=cashier_id,
        actor_name="Cashier",
        action="pos.checkout",
        entity_type="invoice",
        summary="Cashier POS sale",
    )
    session.flush()
    event_id = event.id
    session.close()

    # Regular cashier and outsider cannot SELECT audit_events; outsider cannot INSERT cross-tenant
    for uid in (cashier_id, outsider_id):
        _set_rls_user(pg_conn, uid)
        assert (
            pg_conn.execute(
                text("SELECT count(*) FROM public.audit_events WHERE id = :eid"),
                {"eid": event_id},
            ).scalar()
            == 0
        )

    _set_rls_user(pg_conn, outsider_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.audit_events (id, store_id, actor_user_id, action, entity_type, summary)
                    VALUES (:id, :sid, :uid, 'pos.checkout', 'invoice', 'Cross-tenant')
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": outsider_id},
            )

    # Owner, manager, and cashier with custom audit:read can SELECT
    for uid in (owner_id, mgr_id, auditor_cashier_id):
        _set_rls_user(pg_conn, uid)
        assert (
            pg_conn.execute(
                text("SELECT count(*) FROM public.audit_events WHERE id = :eid"),
                {"eid": event_id},
            ).scalar()
            == 1
        )

    # UPDATE is revoked for pasaley_app (append-only) even for owner
    for uid in (owner_id, mgr_id, cashier_id):
        _set_rls_user(pg_conn, uid)
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(
                    text("UPDATE public.audit_events SET summary = 'tampered' WHERE id = :eid"),
                    {"eid": event_id},
                )


def test_rls_registered_devices_owner_manage_only(pg_conn):
    import json

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "dev-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "dev-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "dev-cashier")
    escalated_cashier_id, _, _, esc_email = _provision_tenant(pg_conn, "dev-esc")
    outsider_id, _, _, _ = _provision_tenant(pg_conn, "dev-outsider")

    _add_store_member(pg_conn, owner_id=owner_id, store_id=store_a, user_id=mgr_id, email=mgr_email, role="manager")
    _add_store_member(
        pg_conn, owner_id=owner_id, store_id=store_a, user_id=cashier_id, email=cashier_email, role="cashier"
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=escalated_cashier_id,
        email=esc_email,
        role="cashier",
        custom_permissions_json=json.dumps(["devices:manage"]),
    )

    device_id = uuid.uuid4()
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.registered_devices (id, store_id, user_id, device_name, device_type, sync_mode)
            VALUES (:id, :sid, :uid, 'Main POS', 'pos_terminal', 'cloud')
            """
        ),
        {"id": device_id, "sid": store_a, "uid": owner_id},
    )

    # Owner, manager, and cashier (reports:read) can SELECT; outsider cannot
    for uid in (owner_id, mgr_id, cashier_id):
        _set_rls_user(pg_conn, uid)
        assert (
            pg_conn.execute(
                text("SELECT count(*) FROM public.registered_devices WHERE id = :did"),
                {"did": device_id},
            ).scalar()
            == 1
        )
    _set_rls_user(pg_conn, outsider_id)
    assert (
        pg_conn.execute(
            text("SELECT count(*) FROM public.registered_devices WHERE id = :did"),
            {"did": device_id},
        ).scalar()
        == 0
    )

    # Manager, cashier, and cashier with injected devices:manage cannot INSERT or UPDATE
    for uid in (mgr_id, cashier_id, escalated_cashier_id, outsider_id):
        _set_rls_user(pg_conn, uid)
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(
                    text(
                        """
                        INSERT INTO public.registered_devices (id, store_id, user_id, device_name)
                        VALUES (:id, :sid, :uid, 'Unauthorized Device')
                        """
                    ),
                    {"id": uuid.uuid4(), "sid": store_a, "uid": uid},
                )
        assert (
            pg_conn.execute(
                text("UPDATE public.registered_devices SET sync_mode = 'offline' WHERE id = :did"),
                {"did": device_id},
            ).rowcount
            == 0
        )

    # Owner can UPDATE
    _set_rls_user(pg_conn, owner_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.registered_devices SET sync_mode = 'lan' WHERE id = :did"),
            {"did": device_id},
        ).rowcount
        == 1
    )


def test_rls_accounting_tables_and_append_only_entries(pg_conn):
    import json

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "acct-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "acct-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "acct-cashier")
    ro_cashier_id, _, _, ro_email = _provision_tenant(pg_conn, "acct-ro")
    rw_cashier_id, _, _, rw_email = _provision_tenant(pg_conn, "acct-rw")
    outsider_id, _, _, _ = _provision_tenant(pg_conn, "acct-outsider")

    _add_store_member(pg_conn, owner_id=owner_id, store_id=store_a, user_id=mgr_id, email=mgr_email, role="manager")
    _add_store_member(
        pg_conn, owner_id=owner_id, store_id=store_a, user_id=cashier_id, email=cashier_email, role="cashier"
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=ro_cashier_id,
        email=ro_email,
        role="cashier",
        custom_permissions_json=json.dumps(["accounting:read"]),
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=rw_cashier_id,
        email=rw_email,
        role="cashier",
        custom_permissions_json=json.dumps(["accounting:read", "accounting:write"]),
    )

    cat_id = uuid.uuid4()
    acc_id = uuid.uuid4()
    entry_id = uuid.uuid4()
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.ledger_categories (id, store_id, name, kind)
            VALUES (:id, :sid, 'Supplies', 'expense')
            """
        ),
        {"id": cat_id, "sid": store_a},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.cash_accounts (id, store_id, name, account_type, balance)
            VALUES (:id, :sid, 'Register', 'cash', 1000.00)
            """
        ),
        {"id": acc_id, "sid": store_a},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.financial_entries (id, store_id, entry_type, category_id, cash_account_id, amount, description)
            VALUES (:id, :sid, 'expense', :cid, :aid, 100.00, 'Paper rolls')
            """
        ),
        {"id": entry_id, "sid": store_a, "cid": cat_id, "aid": acc_id},
    )

    # Regular cashier cannot SELECT ledger_categories or cash_accounts, but CAN SELECT financial_entries (reports:read)
    _set_rls_user(pg_conn, cashier_id)
    assert pg_conn.execute(text("SELECT count(*) FROM public.ledger_categories WHERE id = :id"), {"id": cat_id}).scalar() == 0
    assert pg_conn.execute(text("SELECT count(*) FROM public.cash_accounts WHERE id = :id"), {"id": acc_id}).scalar() == 0
    assert pg_conn.execute(text("SELECT count(*) FROM public.financial_entries WHERE id = :id"), {"id": entry_id}).scalar() == 1

    # Outsider sees nothing across all three tables
    _set_rls_user(pg_conn, outsider_id)
    assert pg_conn.execute(text("SELECT count(*) FROM public.ledger_categories WHERE id = :id"), {"id": cat_id}).scalar() == 0
    assert pg_conn.execute(text("SELECT count(*) FROM public.cash_accounts WHERE id = :id"), {"id": acc_id}).scalar() == 0
    assert pg_conn.execute(text("SELECT count(*) FROM public.financial_entries WHERE id = :id"), {"id": entry_id}).scalar() == 0

    # Read-only accounting:read cashier can SELECT categories/accounts/entries, but cannot INSERT/UPDATE
    _set_rls_user(pg_conn, ro_cashier_id)
    assert pg_conn.execute(text("SELECT count(*) FROM public.ledger_categories WHERE id = :id"), {"id": cat_id}).scalar() == 1
    assert pg_conn.execute(text("SELECT count(*) FROM public.cash_accounts WHERE id = :id"), {"id": acc_id}).scalar() == 1
    assert pg_conn.execute(text("SELECT count(*) FROM public.financial_entries WHERE id = :id"), {"id": entry_id}).scalar() == 1
    for sql, params in (
        (
            "INSERT INTO public.ledger_categories (id, store_id, name, kind) VALUES (:id, :sid, 'Blocked', 'income')",
            {"id": uuid.uuid4(), "sid": store_a},
        ),
        (
            "INSERT INTO public.cash_accounts (id, store_id, name) VALUES (:id, :sid, 'Blocked Drawer')",
            {"id": uuid.uuid4(), "sid": store_a},
        ),
        (
            "INSERT INTO public.financial_entries (id, store_id, entry_type, amount, description) VALUES (:id, :sid, 'income', 10.00, 'Blocked')",
            {"id": uuid.uuid4(), "sid": store_a},
        ),
    ):
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(text(sql), params)
    assert pg_conn.execute(text("UPDATE public.ledger_categories SET name = 'X' WHERE id = :id"), {"id": cat_id}).rowcount == 0
    assert pg_conn.execute(text("UPDATE public.cash_accounts SET balance = 0 WHERE id = :id"), {"id": acc_id}).rowcount == 0

    # Owner, manager, and custom accounting:write cashier can INSERT/UPDATE categories & accounts, and INSERT entries
    for idx, uid in enumerate((owner_id, mgr_id, rw_cashier_id)):
        _set_rls_user(pg_conn, uid)
        pg_conn.execute(
            text("INSERT INTO public.ledger_categories (id, store_id, name, kind) VALUES (:id, :sid, :name, 'income')"),
            {"id": uuid.uuid4(), "sid": store_a, "name": f"Extra Cat {idx}"},
        )
        pg_conn.execute(
            text("INSERT INTO public.cash_accounts (id, store_id, name) VALUES (:id, :sid, :name)"),
            {"id": uuid.uuid4(), "sid": store_a, "name": f"Extra Acc {idx}"},
        )
        pg_conn.execute(
            text("INSERT INTO public.financial_entries (id, store_id, entry_type, amount, description) VALUES (:id, :sid, 'income', 25.00, 'OK')"),
            {"id": uuid.uuid4(), "sid": store_a},
        )
        pg_conn.execute(
            text("SELECT id FROM public.cash_accounts WHERE id = :id FOR UPDATE"),
            {"id": acc_id},
        ).fetchone()
        assert pg_conn.execute(
            text("UPDATE public.cash_accounts SET balance = 1000.00, is_default = FALSE WHERE id = :id"),
            {"id": acc_id},
        ).rowcount == 1
        pg_conn.execute(
            text(
                "INSERT INTO public.audit_events (id, store_id, actor_user_id, actor_name, device_name, action, entity_type, entity_id, summary) "
                "VALUES (:id, :sid, :uid, 'Tester', 'Web Browser', 'accounting.account_created', 'cash_account', :eid, 'Created account')"
            ),
            {"id": uuid.uuid4(), "sid": store_a, "uid": uid, "eid": str(acc_id)},
        )

    # financial_entries UPDATE is revoked (append-only) even for owner
    for uid in (owner_id, mgr_id, rw_cashier_id):
        _set_rls_user(pg_conn, uid)
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(
                    text("UPDATE public.financial_entries SET amount = 9999.00 WHERE id = :id"),
                    {"id": entry_id},
                )


def test_rls_parties_and_stock_counts_permissions(pg_conn):
    import json

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "ps-owner")
    mgr_id, _, _, mgr_email = _provision_tenant(pg_conn, "ps-mgr")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "ps-cashier")
    writer_cashier_id, _, _, writer_email = _provision_tenant(pg_conn, "ps-writer")
    outsider_id, _, _, _ = _provision_tenant(pg_conn, "ps-outsider")

    _add_store_member(pg_conn, owner_id=owner_id, store_id=store_a, user_id=mgr_id, email=mgr_email, role="manager")
    _add_store_member(
        pg_conn, owner_id=owner_id, store_id=store_a, user_id=cashier_id, email=cashier_email, role="cashier"
    )
    _add_store_member(
        pg_conn,
        owner_id=owner_id,
        store_id=store_a,
        user_id=writer_cashier_id,
        email=writer_email,
        role="cashier",
        custom_permissions_json=json.dumps(["parties:write", "product:write"]),
    )

    party_id = uuid.uuid4()
    sc_id = uuid.uuid4()
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text("INSERT INTO public.parties (id, store_id, party_type, name) VALUES (:id, :sid, 'supplier', 'ABC')"),
        {"id": party_id, "sid": store_a},
    )
    pg_conn.execute(
        text("INSERT INTO public.stock_counts (id, store_id, title) VALUES (:id, :sid, 'Monthly Count')"),
        {"id": sc_id, "sid": store_a},
    )

    # Regular cashier can SELECT both (parties:read, product:read) but cannot INSERT/UPDATE
    _set_rls_user(pg_conn, cashier_id)
    assert pg_conn.execute(text("SELECT count(*) FROM public.parties WHERE id = :id"), {"id": party_id}).scalar() == 1
    assert pg_conn.execute(text("SELECT count(*) FROM public.stock_counts WHERE id = :id"), {"id": sc_id}).scalar() == 1
    for sql, params in (
        ("INSERT INTO public.parties (id, store_id, party_type, name) VALUES (:id, :sid, 'customer', 'Nope')", {"id": uuid.uuid4(), "sid": store_a}),
        ("INSERT INTO public.stock_counts (id, store_id, title) VALUES (:id, :sid, 'Nope')", {"id": uuid.uuid4(), "sid": store_a}),
    ):
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(text(sql), params)
    assert pg_conn.execute(text("UPDATE public.parties SET name = 'Nope' WHERE id = :id"), {"id": party_id}).rowcount == 0
    assert pg_conn.execute(text("UPDATE public.stock_counts SET title = 'Nope' WHERE id = :id"), {"id": sc_id}).rowcount == 0

    # Outsider cannot SELECT or write
    _set_rls_user(pg_conn, outsider_id)
    assert pg_conn.execute(text("SELECT count(*) FROM public.parties WHERE id = :id"), {"id": party_id}).scalar() == 0
    assert pg_conn.execute(text("SELECT count(*) FROM public.stock_counts WHERE id = :id"), {"id": sc_id}).scalar() == 0

    # Owner, manager, and custom-write cashier can INSERT and UPDATE
    for idx, uid in enumerate((owner_id, mgr_id, writer_cashier_id)):
        _set_rls_user(pg_conn, uid)
        pg_conn.execute(
            text("INSERT INTO public.parties (id, store_id, party_type, name) VALUES (:id, :sid, 'customer', :name)"),
            {"id": uuid.uuid4(), "sid": store_a, "name": f"Party {idx}"},
        )
        pg_conn.execute(
            text("INSERT INTO public.stock_counts (id, store_id, title) VALUES (:id, :sid, :title)"),
            {"id": uuid.uuid4(), "sid": store_a, "title": f"Count {idx}"},
        )
        assert pg_conn.execute(text("UPDATE public.parties SET name = 'Updated' WHERE id = :id"), {"id": party_id}).rowcount == 1
        assert pg_conn.execute(text("UPDATE public.stock_counts SET notes = 'Checked' WHERE id = :id"), {"id": sc_id}).rowcount == 1


def test_rls_notification_preferences_own_row_writes_only(pg_conn):
    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "np-owner")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "np-cashier")
    outsider_id, store_b, _, _ = _provision_tenant(pg_conn, "np-outsider")

    _add_store_member(
        pg_conn, owner_id=owner_id, store_id=store_a, user_id=cashier_id, email=cashier_email, role="cashier"
    )

    owner_pref_id = uuid.uuid4()
    _set_rls_user(pg_conn, owner_id)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_preferences (id, store_id, user_id, transaction_alerts)
            VALUES (:id, :sid, :uid, true)
            """
        ),
        {"id": owner_pref_id, "sid": store_a, "uid": owner_id},
    )

    # Cashier cannot INSERT a preference row for owner or for another store
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.notification_preferences (id, store_id, user_id, transaction_alerts)
                    VALUES (:id, :sid, :uid, false)
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_a, "uid": owner_id},
            )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.notification_preferences (id, store_id, user_id, transaction_alerts)
                    VALUES (:id, :sid, :uid, false)
                    """
                ),
                {"id": uuid.uuid4(), "sid": store_b, "uid": cashier_id},
            )

    # Cashier cannot UPDATE owner's preference row in the same store
    assert (
        pg_conn.execute(
            text("UPDATE public.notification_preferences SET transaction_alerts = false WHERE id = :id"),
            {"id": owner_pref_id},
        ).rowcount
        == 0
    )

    # Cashier can INSERT and UPDATE their own preference row in store_a
    cashier_pref_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_preferences (id, store_id, user_id, transaction_alerts)
            VALUES (:id, :sid, :uid, true)
            """
        ),
        {"id": cashier_pref_id, "sid": store_a, "uid": cashier_id},
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.notification_preferences SET transaction_alerts = false WHERE id = :id"),
            {"id": cashier_pref_id},
        ).rowcount
        == 1
    )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("UPDATE public.notification_preferences SET user_id = :owner_id WHERE id = :id"),
                {"owner_id": owner_id, "id": cashier_pref_id},
            )

    # Outsider cannot UPDATE store_a preferences
    _set_rls_user(pg_conn, outsider_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.notification_preferences SET transaction_alerts = false WHERE id = :id"),
            {"id": owner_pref_id},
        ).rowcount
        == 0
    )


def test_rls_invite_role_escalation_blocked_on_insert_and_update(pg_conn):
    from app.security import hash_token

    owner_id, store_a, _, _ = _provision_tenant(pg_conn, "inv-owner")
    invitee_id, _, _, invitee_email = _provision_tenant(pg_conn, "inv-target")

    # 1. Owner invites invitee as 'cashier'
    _set_rls_user(pg_conn, owner_id)
    first_invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'cashier', :th, :cb, :exp)
            """
        ),
        {
            "id": first_invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_id,
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )

    # Invitee cannot INSERT themselves as 'owner' or 'manager', nor inject custom_permissions_json
    _set_rls_user(pg_conn, invitee_id)
    for bad_role in ("owner", "manager"):
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(
                    text(
                        """
                        INSERT INTO public.members (id, user_id, store_id, role, status)
                        VALUES (:id, :uid, :sid, :role, 'active')
                        """
                    ),
                    {"id": uuid.uuid4(), "uid": invitee_id, "sid": store_a, "role": bad_role},
                )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.members (id, user_id, store_id, role, status, custom_permissions_json)
                    VALUES (:id, :uid, :sid, 'cashier', 'active', '["product:write"]')
                    """
                ),
                {"id": uuid.uuid4(), "uid": invitee_id, "sid": store_a},
            )

    # Invitee CAN INSERT with matching role = 'cashier' and NULL custom_permissions_json
    member_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.members (id, user_id, store_id, role, status)
            VALUES (:id, :uid, :sid, 'cashier', 'active')
            """
        ),
        {"id": member_id, "uid": invitee_id, "sid": store_a},
    )
    pg_conn.execute(
        text("UPDATE public.invites SET accepted_at = now() WHERE id = :iid"),
        {"iid": first_invite_id},
    )

    # 2. Owner issues a second invite upgrading the member to 'manager'
    _set_rls_user(pg_conn, owner_id)
    second_invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'manager', :th, :cb, :exp)
            """
        ),
        {
            "id": second_invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_id,
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )

    # Invitee cannot UPDATE their membership to 'owner' or inject custom_permissions_json,
    # but CAN update 'cashier' -> 'manager' with clean permissions
    _set_rls_user(pg_conn, invitee_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("UPDATE public.members SET role = 'owner' WHERE id = :mid"),
                {"mid": member_id},
            )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    UPDATE public.members
                    SET role = 'manager', custom_permissions_json = '["product:write"]'
                    WHERE id = :mid
                    """
                ),
                {"mid": member_id},
            )
    assert (
        pg_conn.execute(
            text("UPDATE public.members SET role = 'manager' WHERE id = :mid"),
            {"mid": member_id},
        ).rowcount
        == 1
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

    # 4. Cashier in Store A cannot transition another store's invoice
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.mark_invoice_pending_payment(:sid, :iid)"),
                {"sid": store_a, "iid": inv_b},
            )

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

    # 3. Inactive member and cross-store owner are denied mark_payment_verified / finalize_verified_invoice
    owner_b, _, _, _ = _provision_tenant(pg_conn, "fin-owner-b")
    inactive_id, _, _, inactive_email = _provision_tenant(pg_conn, "fin-inactive")
    _add_store_member(
        pg_conn,
        owner_id=owner_a,
        store_id=store_a,
        user_id=inactive_id,
        email=inactive_email,
        role="cashier",
        status="inactive",
    )
    _set_rls_user(pg_conn, owner_a)
    inv_perm = _seed_invoice("sale", 1, 100.00)
    pay_perm = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, amount, payment_method, status)
            VALUES (:id, :sid, :iid, 100.00, 'khalti_test', 'initiated')
            """
        ),
        {"id": pay_perm, "sid": store_a, "iid": inv_perm},
    )

    for denied_uid in (inactive_id, owner_b):
        _set_rls_user(pg_conn, denied_uid)
        for stmt, params in (
            ("SELECT public.mark_invoice_pending_payment(:sid, :iid)", {"sid": store_a, "iid": inv_perm}),
            ("SELECT public.mark_payment_verified(:sid, :pid, NULL)", {"sid": store_a, "pid": pay_perm}),
            ("SELECT public.finalize_verified_invoice(:sid, :iid)", {"sid": store_a, "iid": inv_perm}),
        ):
            with pytest.raises(ProgrammingError):
                with pg_conn.begin_nested():
                    pg_conn.execute(text(stmt), params)


def test_notification_reads_rls_per_user_isolation(pg_conn):
    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "nread-owner")
    staff_b, _, _, staff_b_email = _provision_tenant(pg_conn, "nread-staff")
    outsider, _, _, _ = _provision_tenant(pg_conn, "nread-outsider")

    _add_store_member(
        pg_conn,
        owner_id=owner_a,
        store_id=store_a,
        user_id=staff_b,
        email=staff_b_email,
        role="cashier",
        status="active",
    )

    _set_rls_user(pg_conn, owner_a)
    notif_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_items (id, store_id, category, title, message, is_read)
            VALUES (:id, :sid, 'transaction', 'Sale', 'Sale completed', FALSE)
            """
        ),
        {"id": notif_id, "sid": store_a},
    )

    # Owner marks notification read for self
    pg_conn.execute(
        text(
            """
            INSERT INTO public.notification_reads (notification_id, user_id, store_id)
            VALUES (:nid, :uid, :sid)
            """
        ),
        {"nid": notif_id, "uid": owner_a, "sid": store_a},
    )
    owner_reads = pg_conn.execute(
        text("SELECT user_id FROM public.notification_reads WHERE notification_id = :nid"),
        {"nid": notif_id},
    ).fetchall()
    assert [r.user_id for r in owner_reads] == [owner_a]

    # Staff B in the same store cannot see Owner's read row or insert a read row for Owner
    _set_rls_user(pg_conn, staff_b)
    staff_reads = pg_conn.execute(
        text("SELECT user_id FROM public.notification_reads WHERE notification_id = :nid"),
        {"nid": notif_id},
    ).fetchall()
    assert staff_reads == []

    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.notification_reads (notification_id, user_id, store_id)
                    VALUES (:nid, :uid, :sid)
                    """
                ),
                {"nid": notif_id, "uid": owner_a, "sid": store_a},
            )

    # Outsider cannot insert read row into Store A
    _set_rls_user(pg_conn, outsider)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.notification_reads (notification_id, user_id, store_id)
                    VALUES (:nid, :uid, :sid)
                    """
                ),
                {"nid": notif_id, "uid": outsider, "sid": store_a},
            )


def test_members_update_via_invite_allows_clearing_custom_permissions_on_role_change(pg_conn):
    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "invrls-owner")
    staff_u, _, staff_member_id, staff_email = _provision_tenant(pg_conn, "invrls-staff")

    _add_store_member(
        pg_conn,
        owner_id=owner_a,
        store_id=store_a,
        user_id=staff_u,
        email=staff_email,
        role="cashier",
        status="active",
        custom_permissions_json='["audit:read"]',
    )

    _set_rls_user(pg_conn, owner_a)
    invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'manager', :th, :cb, now() + interval '1 day')
            """
        ),
        {
            "id": invite_id,
            "sid": store_a,
            "email": staff_email,
            "th": uuid.uuid4().hex,
            "cb": owner_a,
        },
    )

    _set_rls_user(pg_conn, staff_u)
    # Updating role to invited role ('manager') while clearing custom_permissions_json to '[]' succeeds
    pg_conn.execute(
        text(
            """
            UPDATE public.members
            SET role = 'manager', custom_permissions_json = '[]'
            WHERE store_id = :sid AND user_id = :uid
            """
        ),
        {"sid": store_a, "uid": staff_u},
    )

    # Attempting to escalate custom_permissions_json via invite update is still blocked by RLS
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    UPDATE public.members
                    SET role = 'manager', custom_permissions_json = '["store:manage"]'
                    WHERE store_id = :sid AND user_id = :uid
                    """
                ),
                {"sid": store_a, "uid": staff_u},
            )


def test_rls_invites_update_column_privileges_restricted(pg_conn):
    """Meta-test: pasaley_app may only UPDATE accepted_at and revoked_at on public.invites."""
    rows = pg_conn.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.column_privileges
            WHERE grantee = 'pasaley_app'
              AND table_schema = 'public'
              AND table_name = 'invites'
              AND privilege_type = 'UPDATE'
            """
        )
    ).scalars().all()
    assert set(rows) == {"accepted_at", "revoked_at"}


def test_rls_invites_update_privilege_escalation_blocked(pg_conn):
    """Adversarial test: invitees and owners cannot tamper with invite columns or lifecycle states."""
    from app.security import hash_token

    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "inv-hard-a")
    _owner_b, store_b, _, _ = _provision_tenant(pg_conn, "inv-hard-b")
    invitee_id, _, _, invitee_email = _provision_tenant(pg_conn, "inv-hard-target")

    # 1. Owner A creates a pending cashier invite
    _set_rls_user(pg_conn, owner_a)
    invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'cashier', :th, :cb, now() + interval '1 day')
            """
        ),
        {
            "id": invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_a,
        },
    )

    # 2. Invitee cannot mutate role, store_id, expires_at, email, token_hash, or set revoked_at
    _set_rls_user(pg_conn, invitee_id)
    for sql, params in (
        ("UPDATE public.invites SET role = 'owner' WHERE id = :iid", {"iid": invite_id}),
        ("UPDATE public.invites SET store_id = :sb WHERE id = :iid", {"iid": invite_id, "sb": store_b}),
        (
            "UPDATE public.invites SET expires_at = now() + interval '10 days' WHERE id = :iid",
            {"iid": invite_id},
        ),
        ("UPDATE public.invites SET email = 'other@example.com' WHERE id = :iid", {"iid": invite_id}),
        ("UPDATE public.invites SET token_hash = 'tampered' WHERE id = :iid", {"iid": invite_id}),
        ("UPDATE public.invites SET revoked_at = now() WHERE id = :iid", {"iid": invite_id}),
    ):
        with pytest.raises(ProgrammingError):
            with pg_conn.begin_nested():
                pg_conn.execute(text(sql), params)

    # Cross-tenant owner takeover exploit chain must fail
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text(
                    """
                    INSERT INTO public.members (id, user_id, store_id, role, status)
                    VALUES (:id, :uid, :sb, 'owner', 'active')
                    """
                ),
                {"id": uuid.uuid4(), "uid": invitee_id, "sb": store_b},
            )

    # 3. Legitimate invitee accept succeeds, and un-accepting afterward is blocked
    pg_conn.execute(
        text(
            """
            INSERT INTO public.members (id, user_id, store_id, role, status)
            VALUES (:id, :uid, :sid, 'cashier', 'active')
            """
        ),
        {"id": uuid.uuid4(), "uid": invitee_id, "sid": store_a},
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET accepted_at = now() WHERE id = :iid"),
            {"iid": invite_id},
        ).rowcount
        == 1
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET accepted_at = NULL WHERE id = :iid"),
            {"iid": invite_id},
        ).rowcount
        == 0
    )

    # 4. Owner revokes a second invite; neither owner nor invitee can un-revoke or accept it
    _set_rls_user(pg_conn, owner_a)
    revoked_invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'manager', :th, :cb, now() + interval '1 day')
            """
        ),
        {
            "id": revoked_invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_a,
        },
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET revoked_at = now() WHERE id = :iid"),
            {"iid": revoked_invite_id},
        ).rowcount
        == 1
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET revoked_at = NULL WHERE id = :iid"),
            {"iid": revoked_invite_id},
        ).rowcount
        == 0
    )

    _set_rls_user(pg_conn, invitee_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET accepted_at = now() WHERE id = :iid"),
            {"iid": revoked_invite_id},
        ).rowcount
        == 0
    )
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET revoked_at = NULL, accepted_at = now() WHERE id = :iid"),
            {"iid": revoked_invite_id},
        ).rowcount
        == 0
    )

    # 5. Expired invite cannot be accepted by invitee
    _set_rls_user(pg_conn, owner_a)
    expired_invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'manager', :th, :cb, now() - interval '1 hour')
            """
        ),
        {
            "id": expired_invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_a,
        },
    )
    _set_rls_user(pg_conn, invitee_id)
    assert (
        pg_conn.execute(
            text("UPDATE public.invites SET accepted_at = now() WHERE id = :iid"),
            {"iid": expired_invite_id},
        ).rowcount
        == 0
    )

    # 6. Owner cannot forge acceptance on a pending invite addressed to another user
    _set_rls_user(pg_conn, owner_a)
    pending_invite_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invites (id, store_id, email, role, token_hash, created_by_user_id, expires_at)
            VALUES (:id, :sid, :email, 'manager', :th, :cb, now() + interval '1 day')
            """
        ),
        {
            "id": pending_invite_id,
            "sid": store_a,
            "email": invitee_email,
            "th": hash_token(uuid.uuid4().hex),
            "cb": owner_a,
        },
    )
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("UPDATE public.invites SET accepted_at = now() WHERE id = :iid"),
                {"iid": pending_invite_id},
            )


def test_rls_pos_finalize_and_void_syncs_cash_account_and_payment_method(pg_conn):
    """Verify cashier finalize_verified_invoice and manager reverse_invoice_cash_account under pasaley_app RLS."""
    from app.security import hash_token

    owner_id, store_id, _, _ = _provision_tenant(pg_conn, "cash_sync_owner")
    cashier_id, _, _, cashier_email = _provision_tenant(pg_conn, "cash_sync_cashier")
    manager_id, _, _, manager_email = _provision_tenant(pg_conn, "cash_sync_manager")

    _set_rls_user(pg_conn, owner_id)
    for email, role in ((cashier_email, "cashier"), (manager_email, "manager")):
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

    for uid, role in ((cashier_id, "cashier"), (manager_id, "manager")):
        _set_rls_user(pg_conn, uid)
        pg_conn.execute(
            text(
                """
                INSERT INTO public.members (id, user_id, store_id, role, status)
                VALUES (:id, :uid, :sid, :role, 'active')
                """
            ),
            {"id": uuid.uuid4(), "uid": uid, "sid": store_id, "role": role},
        )

    _set_rls_user(pg_conn, owner_id)

    cash_acc_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.cash_accounts (id, store_id, name, account_type, balance, is_default)
            VALUES (:id, :sid, 'Main Cash Drawer', 'cash', 0.00, true)
            """
        ),
        {"id": cash_acc_id, "sid": store_id},
    )
    prod_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.products (id, store_id, name, price, cost_price, stock)
            VALUES (:pid, :sid, 'RLS Tea', 125.00, 80.00, 10)
            """
        ),
        {"pid": prod_id, "sid": store_id},
    )

    def _get_balance() -> float:
        _set_rls_user(pg_conn, owner_id)
        val = pg_conn.execute(
            text("SELECT balance FROM public.cash_accounts WHERE id = :id"),
            {"id": cash_acc_id},
        ).scalar_one()
        return float(val)

    # 1. Cashier creates & finalizes a cash sale (250.00) -> balance becomes 250.00
    _set_rls_user(pg_conn, cashier_id)
    sale_inv_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invoices (id, store_id, cashier_user_id, invoice_number, subtotal, discount, total, status, order_type, payment_method)
            VALUES (:iid, :sid, :cid, :num, 250.00, 0.00, 250.00, 'pending_payment', 'sale', 'cash')
            """
        ),
        {"iid": sale_inv_id, "sid": store_id, "cid": cashier_id, "num": f"INV-{uuid.uuid4().hex[:6]}"},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.items (id, store_id, invoice_id, product_id, qty, unit_price, product_name_snapshot, unit_type_snapshot, cost_price_snapshot, line_total)
            VALUES (:itid, :sid, :iid, :pid, 2, 125.00, 'RLS Tea', 'pcs', 80.00, 250.00)
            """
        ),
        {"itid": uuid.uuid4(), "sid": store_id, "iid": sale_inv_id, "pid": prod_id},
    )
    sale_pay_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, provider_ref, amount, payment_method, status)
            VALUES (:pid, :sid, :iid, :pref, 250.00, 'cash', 'initiated')
            """
        ),
        {"pid": sale_pay_id, "sid": store_id, "iid": sale_inv_id, "pref": f"CASH-{uuid.uuid4().hex[:8]}"},
    )
    pg_conn.execute(
        text("SELECT public.mark_payment_verified(:sid, :pid, NULL)"),
        {"sid": store_id, "pid": sale_pay_id},
    )
    pg_conn.execute(
        text("SELECT public.finalize_verified_invoice(:sid, :iid)"),
        {"sid": store_id, "iid": sale_inv_id},
    )
    assert _get_balance() == 250.0

    # 2. Cashier finalizes a Khalti sale (with invoice.payment_method initially 'cash') ->
    #    invoice.payment_method syncs to 'khalti' and cash_accounts.balance stays 250.00
    _set_rls_user(pg_conn, cashier_id)
    khalti_inv_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invoices (id, store_id, cashier_user_id, invoice_number, subtotal, discount, total, status, order_type, payment_method)
            VALUES (:iid, :sid, :cid, :num, 100.00, 0.00, 100.00, 'pending_payment', 'sale', 'cash')
            """
        ),
        {"iid": khalti_inv_id, "sid": store_id, "cid": cashier_id, "num": f"INV-{uuid.uuid4().hex[:6]}"},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.items (id, store_id, invoice_id, product_id, qty, unit_price, product_name_snapshot, unit_type_snapshot, cost_price_snapshot, line_total)
            VALUES (:itid, :sid, :iid, :pid, 1, 100.00, 'RLS Tea', 'pcs', 80.00, 100.00)
            """
        ),
        {"itid": uuid.uuid4(), "sid": store_id, "iid": khalti_inv_id, "pid": prod_id},
    )
    khalti_pay_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, provider_ref, amount, payment_method, status)
            VALUES (:pid, :sid, :iid, :pref, 100.00, 'khalti_test', 'initiated')
            """
        ),
        {"pid": khalti_pay_id, "sid": store_id, "iid": khalti_inv_id, "pref": f"KHALTI-{uuid.uuid4().hex[:8]}"},
    )
    pg_conn.execute(
        text("SELECT public.mark_payment_verified(:sid, :pid, NULL)"),
        {"sid": store_id, "pid": khalti_pay_id},
    )
    pg_conn.execute(
        text("SELECT public.finalize_verified_invoice(:sid, :iid)"),
        {"sid": store_id, "iid": khalti_inv_id},
    )
    synced_method = pg_conn.execute(
        text("SELECT payment_method FROM public.invoices WHERE id = :iid"),
        {"iid": khalti_inv_id},
    ).scalar_one()
    assert synced_method == "khalti"
    assert _get_balance() == 250.0

    # 3. Cashier lacks orders:manage -> reverse_invoice_cash_account must deny (42501)
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.reverse_invoice_cash_account(:sid, :iid)"),
                {"sid": store_id, "iid": sale_inv_id},
            )

    # 4. Manager reverses paid cash sale -> balance returns to 0.00
    _set_rls_user(pg_conn, manager_id)
    pg_conn.execute(
        text("SELECT public.reverse_invoice_cash_account(:sid, :iid)"),
        {"sid": store_id, "iid": sale_inv_id},
    )
    assert _get_balance() == 0.0

    # 5. BUG-29: Cashier lacks orders:manage -> reverse_invoice_payments must deny (42501)
    _set_rls_user(pg_conn, cashier_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.reverse_invoice_payments(:sid, :iid)"),
                {"sid": store_id, "iid": sale_inv_id},
            )

    # Cross-tenant owner/manager cannot reverse payments on another store's invoice (42501)
    other_owner_id, _, _, _ = _provision_tenant(pg_conn, "rls_other_pay_owner")
    _set_rls_user(pg_conn, other_owner_id)
    with pytest.raises(ProgrammingError):
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.reverse_invoice_payments(:sid, :iid)"),
                {"sid": store_id, "iid": sale_inv_id},
            )

    # 6. BUG-29: Manager reverses payments on paid invoice -> verified becomes 'refunded' and initiated becomes 'failed'
    _set_rls_user(pg_conn, cashier_id)
    extra_init_pay_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, provider_ref, amount, payment_method, status)
            VALUES (:pid, :sid, :iid, :pref, 250.00, 'cash', 'initiated')
            """
        ),
        {"pid": extra_init_pay_id, "sid": store_id, "iid": sale_inv_id, "pref": f"CASH-INIT-{uuid.uuid4().hex[:8]}"},
    )
    _set_rls_user(pg_conn, manager_id)
    pg_conn.execute(
        text("SELECT public.reverse_invoice_payments(:sid, :iid)"),
        {"sid": store_id, "iid": sale_inv_id},
    )
    reversed_status = pg_conn.execute(
        text("SELECT status FROM public.payments WHERE id = :pid"),
        {"pid": sale_pay_id},
    ).scalar_one()
    init_reversed_status = pg_conn.execute(
        text("SELECT status FROM public.payments WHERE id = :pid"),
        {"pid": extra_init_pay_id},
    ).scalar_one()
    assert reversed_status == "refunded"
    assert init_reversed_status == "failed"


def test_rls_parties_summary_and_purchase_overflow_migration(pg_conn):
    """Verify parties summary aggregation is tenant-isolated under pasaley_app RLS and migration guards stock overflow."""
    from sqlalchemy.exc import DBAPIError

    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "rls_party_sum_a")
    owner_b, store_b, _, _ = _provision_tenant(pg_conn, "rls_party_sum_b")

    _set_rls_user(pg_conn, owner_a)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.parties (id, store_id, party_type, name, receivable_balance, payable_balance)
            VALUES
              (:id1, :sid, 'customer', 'Cust A', 150.25, 0.00),
              (:id2, :sid, 'supplier', 'Supp A', 0.00, 320.50)
            """
        ),
        {"id1": uuid.uuid4(), "id2": uuid.uuid4(), "sid": store_a},
    )

    _set_rls_user(pg_conn, owner_b)
    pg_conn.execute(
        text(
            """
            INSERT INTO public.parties (id, store_id, party_type, name, receivable_balance, payable_balance)
            VALUES (:id1, :sid, 'customer', 'Cust B', 9999.00, 0.00)
            """
        ),
        {"id1": uuid.uuid4(), "sid": store_b},
    )

    # Under pasaley_app + owner_a context, aggregation must only see store_a rows
    pg_conn.execute(text("SET LOCAL ROLE pasaley_app"))
    _set_rls_user(pg_conn, owner_a)
    row_a = pg_conn.execute(
        text(
            """
            SELECT
                COALESCE(SUM(receivable_balance), 0),
                COALESCE(SUM(payable_balance), 0)
            FROM public.parties
            """
        )
    ).one()
    assert float(row_a[0]) == 150.25
    assert float(row_a[1]) == 320.50

    # Verify purchase stock overflow inside finalize_verified_invoice raises DBAPIError (P0006 or 22003)
    pg_conn.execute(text("RESET ROLE"))
    _set_rls_user(pg_conn, owner_a)
    prod_id = uuid.uuid4()
    inv_id = uuid.uuid4()
    pay_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.products (id, store_id, name, category, unit_type, price, cost_price, stock, low_stock_threshold)
            VALUES (:pid, :sid, 'Overflow Item', 'General', 'pcs', 10.00, 5.00, 2147483646, 5)
            """
        ),
        {"pid": prod_id, "sid": store_a},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.invoices (id, store_id, cashier_user_id, invoice_number, status, order_type, payment_method, subtotal, discount, total)
            VALUES (:iid, :sid, :uid, :inum, 'draft', 'purchase', 'cash', 50.00, 0.00, 50.00)
            """
        ),
        {"iid": inv_id, "sid": store_a, "uid": owner_a, "inum": f"PUR-{uuid.uuid4().hex[:8]}"},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.items (id, store_id, invoice_id, product_id, product_name_snapshot, unit_type_snapshot, cost_price_snapshot, qty, unit_price, line_total)
            VALUES (:itid, :sid, :iid, :pid, 'Overflow Item', 'pcs', 5.00, 5, 10.00, 50.00)
            """
        ),
        {"itid": uuid.uuid4(), "sid": store_a, "iid": inv_id, "pid": prod_id},
    )
    pg_conn.execute(
        text(
            """
            INSERT INTO public.payments (id, store_id, invoice_id, provider_ref, amount, payment_method, status)
            VALUES (:pid, :sid, :iid, :pref, 50.00, 'cash', 'pending')
            """
        ),
        {"pid": pay_id, "sid": store_a, "iid": inv_id, "pref": f"CASH-{uuid.uuid4().hex[:8]}"},
    )
    pg_conn.execute(
        text("SELECT public.mark_payment_verified(:sid, :pid, NULL)"),
        {"sid": store_a, "pid": pay_id},
    )
    pg_conn.execute(text("SET LOCAL ROLE pasaley_app"))
    with pytest.raises(DBAPIError) as exc_info:
        with pg_conn.begin_nested():
            pg_conn.execute(
                text("SELECT public.finalize_verified_invoice(:sid, :iid)"),
                {"sid": store_a, "iid": inv_id},
            )
    sqlstate = getattr(exc_info.value.orig, "sqlstate", None) or getattr(
        exc_info.value.orig, "pgcode", None
    )
    assert sqlstate == "P0006"
    pg_conn.execute(text("RESET ROLE"))

    # Static check on the new migration file
    mig_path = (
        BACKEND_DIR
        / "migrations"
        / "versions"
        / "g3b8e5a1c4d9_guard_finalize_purchase_stock_overflow.py"
    )
    mig_text = mig_path.read_text(encoding="utf-8")
    assert "stock <= 2147483647 - v_item.qty" in mig_text
    assert "ERRCODE = 'P0006'" in mig_text
    assert "ALTER FUNCTION public.finalize_verified_invoice(uuid, uuid) OWNER TO postgres" in mig_text
    assert "REVOKE ALL ON FUNCTION public.finalize_verified_invoice(uuid, uuid) FROM PUBLIC" in mig_text
    assert "GRANT EXECUTE ON FUNCTION public.finalize_verified_invoice(uuid, uuid) TO pasaley_app" in mig_text


def test_rls_notification_preferences_upsert_and_open_stock_count_delete_guard(pg_conn):
    """Verify notification_preferences ON CONFLICT upsert and stock_counts SELECT under pasaley_app."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.models.operations import NotificationPreference

    owner_a, store_a, _, _ = _provision_tenant(pg_conn, "notif_upsert_owner")
    _set_rls_user(pg_conn, owner_a)
    pg_conn.execute(text("SET LOCAL ROLE pasaley_app"))

    # 1. First insert + conflict update on notification_preferences under pasaley_app
    for tx_val in (False, True):
        stmt = (
            pg_insert(NotificationPreference)
            .values(
                store_id=store_a,
                user_id=owner_a,
                transaction_alerts=tx_val,
                stock_alerts=True,
                in_app_enabled=True,
                email_enabled=False,
                sound_enabled=False,
            )
            .on_conflict_do_update(
                index_elements=["store_id", "user_id"],
                set_={"transaction_alerts": tx_val, "sound_enabled": False},
            )
        )
        pg_conn.execute(stmt)

    row = pg_conn.execute(
        text(
            "SELECT transaction_alerts, sound_enabled FROM public.notification_preferences "
            "WHERE store_id = :sid AND user_id = :uid"
        ),
        {"sid": store_a, "uid": owner_a},
    ).one()
    assert row.transaction_alerts is True
    assert row.sound_enabled is False

    # 2. Owner with product:write can query open stock_counts with FOR UPDATE under pasaley_app
    sc_id = uuid.uuid4()
    prod_id = uuid.uuid4()
    pg_conn.execute(
        text(
            """
            INSERT INTO public.stock_counts (id, store_id, title, status, items_json, created_by_user_id)
            VALUES (:id, :sid, 'Open Check', 'open', :items, :uid)
            """
        ),
        {
            "id": sc_id,
            "sid": store_a,
            "items": f'[{{"product_id": "{prod_id}"}}]',
            "uid": owner_a,
        },
    )
    locked = pg_conn.execute(
        text(
            "SELECT items_json FROM public.stock_counts "
            "WHERE store_id = :sid AND status = 'open' FOR UPDATE"
        ),
        {"sid": store_a},
    ).fetchall()
    assert len(locked) == 1
    assert str(prod_id) in locked[0][0]
    pg_conn.execute(text("RESET ROLE"))
