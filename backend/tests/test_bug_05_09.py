"""Regression tests for BUG-05, BUG-06, BUG-07, BUG-08, and BUG-09."""

import json
import uuid

from app.dependencies import resolve_member_permissions
from app.models.accounting import CashAccount, LedgerCategory
from app.models.member import StockMember
from app.models.user import User


def _register_and_create_store(client, email: str, password: str = "StrongPass123"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Test Owner", "password": password},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    refresh = reg.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {token}"}
    store_res = client.post(
        "/api/v1/stores",
        headers=headers,
        json={"name": "Regression Mart", "theme_color": "#D81B60", "currency_code": "NPR"},
    )
    assert store_res.status_code == 201
    return token, refresh, headers, store_res.json()["id"], reg.json()["user"]["id"]


def test_bug05_url_scheme_validation_blocks_xss_and_allows_safe_urls(client):
    _, _, headers, store_id, _ = _register_and_create_store(client, "bug05@pasaley.np")

    # javascript: in download_url -> 422
    bad_dl = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": "Bad Download",
            "unit_price": "10.00",
            "is_downloadable": True,
            "download_url": "javascript:alert(1)",
        },
    )
    assert bad_dl.status_code == 422

    # data:text/html and data:image/svg+xml in photo_url -> 422
    for bad_photo in ("javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "data:image/svg+xml;base64,PHN2Zz4="):
        res = client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": "Bad Photo", "unit_price": "10.00", "photo_url": bad_photo},
        )
        assert res.status_code == 422

    # javascript: in store_photo_url -> 422
    bad_store = client.patch(
        f"/api/v1/stores/{store_id}",
        headers=headers,
        json={"store_photo_url": "javascript:alert(document.cookie)"},
    )
    assert bad_store.status_code == 422

    # Valid https:// and raster data:image/png;base64,... -> 201
    good_prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": "Good Digital Product",
            "unit_price": "25.00",
            "is_downloadable": True,
            "download_url": "https://cdn.example.com/file.pdf",
            "photo_url": "data:image/png;base64,iVBORw0KGgo=",
        },
    )
    assert good_prod.status_code == 201
    assert good_prod.json()["download_url"] == "https://cdn.example.com/file.pdf"


def test_bug06_duplicate_sku_and_csv_validation_never_crash_500(client):
    _, _, headers, store_id, _ = _register_and_create_store(client, "bug06@pasaley.np")

    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Wai Wai", "sku": "WAI-01", "unit_price": "20.00"},
    )
    assert p1.status_code == 201

    # Duplicate SKU on create -> 409 Conflict
    p_dup = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Wai Wai Copy", "sku": "WAI-01", "unit_price": "20.00"},
    )
    assert p_dup.status_code == 409

    # Two products with whitespace-only SKUs normalize to NULL (no unique conflict)
    p2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Blank One", "sku": "   ", "unit_price": "10.00"},
    )
    p3 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Blank Two", "sku": "", "unit_price": "15.00"},
    )
    assert p2.status_code == 201 and p2.json()["sku"] is None
    assert p3.status_code == 201 and p3.json()["sku"] is None

    # Updating p2 to duplicate SKU -> 409 Conflict
    upd_dup = client.patch(
        f"/api/v1/stores/{store_id}/products/{p2.json()['id']}",
        headers=headers,
        json={"sku": "WAI-01"},
    )
    assert upd_dup.status_code == 409

    # CSV import with negative price, negative stock, NaN, and duplicate in-batch SKU -> 200 with row errors
    csv_res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={
            "csv_text": (
                "name,sku,unit_price,cost_price,stock_qty\n"
                "BadPrice,BAD-1,-10,5,5\n"
                "BadStock,BAD-2,10,5,-3\n"
                "NanPrice,BAD-3,NaN,5,5\n"
                "GoodOne,DUP-1,10,5,5\n"
                "DupInCsv,DUP-1,12,6,2\n"
            )
        },
    )
    assert csv_res.status_code == 200
    body = csv_res.json()
    assert body["created"] == 1
    assert len(body["errors"]) == 4


def test_bug07_accounting_defaults_never_duplicate(client, db_session):
    _, _, headers, store_id, _ = _register_and_create_store(client, "bug07@pasaley.np")

    # Call endpoints multiple times
    for _ in range(3):
        assert client.get(f"/api/v1/stores/{store_id}/accounting/categories", headers=headers).status_code == 200
        assert client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).status_code == 200
        assert client.get(f"/api/v1/stores/{store_id}/accounting/statement", headers=headers).status_code == 200

    cats = client.get(f"/api/v1/stores/{store_id}/accounting/categories", headers=headers).json()
    accs = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert len(accs) == 1
    assert len(cats) == 5

    # Duplicate manual account/category -> 409
    dup_acc = client.post(
        f"/api/v1/stores/{store_id}/accounting/accounts",
        headers=headers,
        json={"name": "Main Cash Drawer", "account_type": "cash", "balance": "0"},
    )
    assert dup_acc.status_code == 409
    assert db_session.query(CashAccount).count() == 1
    assert db_session.query(LedgerCategory).count() == 5


def test_bug08_rbac_prevents_privilege_escalation_and_validates_permissions(client, db_session):
    _, _, owner_headers, store_id, _ = _register_and_create_store(client, "bug08owner@pasaley.np")

    staff_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "bug08staff@pasaley.np", "full_name": "Staff Member", "password": "StrongPass123"},
    )
    assert staff_reg.status_code == 201
    staff_headers = {"Authorization": f"Bearer {staff_reg.json()['access_token']}"}
    staff_user_id = staff_reg.json()["user"]["id"]

    inv = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "bug08staff@pasaley.np", "role": "cashier"},
    )
    assert inv.status_code == 201
    assert client.post("/api/v1/stores/invites/accept", headers=staff_headers, json={"token": inv.json()["invite_token"]}).status_code == 200

    members = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    owner_member = next(m for m in members if m["role"] == "owner")
    staff_member = next(m for m in members if m["email"] == "bug08staff@pasaley.np")

    # Unknown permission -> 422
    bad_perm = client.patch(
        f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
        headers=owner_headers,
        json={"role": "cashier", "is_active": True, "custom_permissions": ["fake:admin"]},
    )
    assert bad_perm.status_code == 422

    # Owner-only permission in custom_permissions -> 422
    owner_perm = client.patch(
        f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
        headers=owner_headers,
        json={"role": "manager", "is_active": True, "custom_permissions": ["staff:manage"]},
    )
    assert owner_perm.status_code == 422

    # Defense-in-depth: even if legacy DB row had staff:manage, resolver strips owner-only perms for non-owners
    assert "staff:manage" not in resolve_member_permissions("manager", json.dumps(["staff:manage", "audit:read"]))

    # Simulate legacy DB row where staff had staff:manage in custom_permissions_json:
    # wait: resolver strips it, so staff gets 403! Even if tested via direct role check,
    # non-owner cannot promote self or modify owner.
    db_staff = db_session.query(StockMember).filter(StockMember.user_id == uuid.UUID(staff_user_id)).first()
    assert db_staff is not None
    assert client.patch(
        f"/api/v1/stores/{store_id}/members/{owner_member['id']}",
        headers=staff_headers,
        json={"role": "cashier", "is_active": True},
    ).status_code == 403


def test_bug09_access_token_revocation_and_pin_backoff_and_reauth(client, db_session):
    token, refresh, headers, _, user_id = _register_and_create_store(client, "bug09@pasaley.np", "StrongPass123")

    # 1. Single-session logout revokes access token immediately
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    logout_res = client.post("/api/v1/auth/logout", headers=headers, json={"refresh_token": refresh})
    assert logout_res.status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401

    # Re-login and verify user
    user = db_session.get(User, uuid.UUID(user_id))
    user.is_verified = True
    db_session.commit()

    login_res = client.post("/api/v1/auth/login", json={"email": "bug09@pasaley.np", "password": "StrongPass123"})
    assert login_res.status_code == 200
    token2 = login_res.json()["access_token"]
    headers2 = {"Authorization": f"Bearer {token2}"}

    # 2. PIN setup requires re-authentication
    no_auth_pin = client.post("/api/v1/auth/pin", headers=headers2, json={"pin": "4321", "app_lock_enabled": True})
    assert no_auth_pin.status_code == 422

    wrong_pw_pin = client.post(
        "/api/v1/auth/pin",
        headers=headers2,
        json={"pin": "4321", "app_lock_enabled": True, "current_password": "WrongPassword1"},
    )
    assert wrong_pw_pin.status_code == 401

    good_pin = client.post(
        "/api/v1/auth/pin",
        headers=headers2,
        json={"pin": "4321", "app_lock_enabled": True, "current_password": "StrongPass123"},
    )
    assert good_pin.status_code == 200

    # 3. PIN verify exponential backoff: 1st & 2nd wrong -> 401, 3rd wrong -> 429 with Retry-After
    assert client.post("/api/v1/auth/pin/verify", headers=headers2, json={"pin": "0000"}).status_code == 401
    assert client.post("/api/v1/auth/pin/verify", headers=headers2, json={"pin": "0000"}).status_code == 401
    third = client.post("/api/v1/auth/pin/verify", headers=headers2, json={"pin": "0000"})
    assert third.status_code == 429
    assert int(third.headers["Retry-After"]) >= 1

    # Even the correct PIN is blocked while locked out
    assert client.post("/api/v1/auth/pin/verify", headers=headers2, json={"pin": "4321"}).status_code == 429

    # 4. change-password increments token_version and invalidates access token
    chg = client.post(
        "/api/v1/auth/change-password",
        headers=headers2,
        json={"current_password": "StrongPass123", "new_password": "NewStrongPass123"},
    )
    assert chg.status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers2).status_code == 401


def test_bug09_repeated_logout_logout_all_and_current_pin_reauth(client, db_session, monkeypatch):
    token, refresh, headers, _, user_id = _register_and_create_store(client, "bug09extra@pasaley.np", "StrongPass123")
    user = db_session.get(User, uuid.UUID(user_id))
    user.is_verified = True
    db_session.commit()

    # Repeated logout with the same Bearer token must stay idempotent (204, never 500)
    assert client.post("/api/v1/auth/logout", headers=headers, json={"refresh_token": refresh}).status_code == 204
    assert client.post("/api/v1/auth/logout", headers=headers, json={"refresh_token": refresh}).status_code == 204

    # logout-all invalidates all issued access tokens via token_version
    login_res = client.post("/api/v1/auth/login", json={"email": "bug09extra@pasaley.np", "password": "StrongPass123"})
    assert login_res.status_code == 200
    headers_all = {"Authorization": f"Bearer {login_res.json()['access_token']}"}
    assert client.post("/api/v1/auth/logout-all", headers=headers_all).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers_all).status_code == 401

    # Re-login, set PIN with current_password, then change PIN using current_pin and trigger lockout
    login2 = client.post("/api/v1/auth/login", json={"email": "bug09extra@pasaley.np", "password": "StrongPass123"})
    headers2 = {"Authorization": f"Bearer {login2.json()['access_token']}"}
    assert client.post(
        "/api/v1/auth/pin",
        headers=headers2,
        json={"pin": "1234", "app_lock_enabled": True, "current_password": "StrongPass123"},
    ).status_code == 200

    assert client.post(
        "/api/v1/auth/pin",
        headers=headers2,
        json={"pin": "5678", "app_lock_enabled": True, "current_pin": "1234"},
    ).status_code == 200

    # Wrong current_pin 3 times triggers 429 lockout
    assert client.post("/api/v1/auth/pin", headers=headers2, json={"pin": "9999", "current_pin": "0000"}).status_code == 401
    assert client.post("/api/v1/auth/pin", headers=headers2, json={"pin": "9999", "current_pin": "0000"}).status_code == 401
    assert client.post("/api/v1/auth/pin", headers=headers2, json={"pin": "9999", "current_pin": "0000"}).status_code == 429

    # reset-password increments token_version and invalidates active access tokens
    reset_tokens = []
    monkeypatch.setattr("app.routes.auth.send_password_reset_email", lambda _e, t: reset_tokens.append(t))
    assert client.post("/api/v1/auth/forgot-password", json={"email": "bug09extra@pasaley.np"}).status_code == 200
    assert client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_tokens[0], "new_password": "ResetStrong123"},
    ).status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers2).status_code == 401


def test_bug08_route_guard_blocks_non_owner_even_with_staff_manage(client, monkeypatch):
    _, _, owner_headers, store_id, _ = _register_and_create_store(client, "bug08guard@pasaley.np")
    staff_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "bug08guardstaff@pasaley.np", "full_name": "Guard Staff", "password": "StrongPass123"},
    )
    staff_headers = {"Authorization": f"Bearer {staff_reg.json()['access_token']}"}
    inv = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "bug08guardstaff@pasaley.np", "role": "manager"},
    )
    client.post("/api/v1/stores/invites/accept", headers=staff_headers, json={"token": inv.json()["invite_token"]})

    members = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    staff_member = next(m for m in members if m["email"] == "bug08guardstaff@pasaley.np")

    # Even if resolve_member_permissions were bypassed to grant staff:manage, route guard blocks self-promotion to owner
    monkeypatch.setattr(
        "app.dependencies.resolve_member_permissions",
        lambda role, custom_json: {"staff:manage"},
    )
    res = client.patch(
        f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
        headers=staff_headers,
        json={"role": "owner", "is_active": True},
    )
    assert res.status_code == 403


def test_h05_sole_owner_cannot_self_demote_via_invite_accept(client):
    _, _, owner_headers, store_id, _ = _register_and_create_store(client, "h05owner@pasaley.np")

    # Sole owner cannot self-demote to either manager or cashier via invite acceptance
    self_tokens = {}
    for target_role in ("manager", "cashier"):
        inv = client.post(
            f"/api/v1/stores/{store_id}/invites",
            headers=owner_headers,
            json={"email": "h05owner@pasaley.np", "role": target_role},
        )
        assert inv.status_code == 201
        self_tokens[target_role] = inv.json()["invite_token"]

        demote_res = client.post(
            "/api/v1/stores/invites/accept",
            headers=owner_headers,
            json={"token": self_tokens[target_role]},
        )
        assert demote_res.status_code == 400
        assert demote_res.json()["detail"] == "Store must have at least one active owner"

    # Owner still holds owner role and can manage store invites/members
    members = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    owner_member = next(m for m in members if m["email"] == "h05owner@pasaley.np")
    assert owner_member["role"] == "owner"

    # Add a second user and promote them to owner
    co_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "h05coowner@pasaley.np", "full_name": "Co Owner", "password": "StrongPass123"},
    )
    assert co_reg.status_code == 201
    co_headers = {"Authorization": f"Bearer {co_reg.json()['access_token']}"}
    co_inv = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "h05coowner@pasaley.np", "role": "manager"},
    )
    assert co_inv.status_code == 201
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            headers=co_headers,
            json={"token": co_inv.json()["invite_token"]},
        ).status_code
        == 200
    )

    members_with_co = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    co_member = next(m for m in members_with_co if m["email"] == "h05coowner@pasaley.np")
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/members/{co_member['id']}",
            headers=owner_headers,
            json={"role": "owner", "is_active": True},
        ).status_code
        == 200
    )

    # Now that another active owner exists, the previously rejected manager self-invite succeeds
    accept_res = client.post(
        "/api/v1/stores/invites/accept",
        headers=owner_headers,
        json={"token": self_tokens["manager"]},
    )
    assert accept_res.status_code == 200
    assert accept_res.json()["role"] == "manager"


def test_m05_patch_product_rejects_explicit_null_for_non_nullable_fields(client):
    _, _, headers, store_id, _ = _register_and_create_store(client, "m05null@pasaley.np")

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": "Rice Bag",
            "sku": "RICE-01",
            "category": "Grains",
            "unit_type": "kg",
            "unit_price": "120.00",
            "cost_price": "100.00",
            "mrp": "135.00",
            "stock_qty": 5,
        },
    )
    assert prod.status_code == 201
    pid = prod.json()["id"]

    # Explicit null for every non-nullable field -> 422 (not 409 Duplicate SKU)
    for field in (
        "name",
        "category",
        "unit_type",
        "unit_price",
        "cost_price",
        "low_stock_threshold",
        "is_active",
        "is_downloadable",
    ):
        res = client.patch(
            f"/api/v1/stores/{store_id}/products/{pid}",
            headers=headers,
            json={field: None},
        )
        assert res.status_code == 422, f"Expected 422 for {field}=null, got {res.status_code}: {res.text}"

    # Whitespace-only name -> 422
    blank_name = client.patch(
        f"/api/v1/stores/{store_id}/products/{pid}",
        headers=headers,
        json={"name": "   "},
    )
    assert blank_name.status_code == 422

    # Explicit null for nullable fields (sku, mrp, photo_url) -> 200
    clear_nullable = client.patch(
        f"/api/v1/stores/{store_id}/products/{pid}",
        headers=headers,
        json={"sku": None, "mrp": None, "photo_url": None},
    )
    assert clear_nullable.status_code == 200
    body = clear_nullable.json()
    assert body["sku"] is None
    assert body["mrp"] is None
    assert body["photo_url"] is None


def test_m06_csv_import_bom_stock_movements_bounds_and_caps(client):
    _, _, headers, store_id, _ = _register_and_create_store(client, "m06csv@pasaley.np")

    # 1. Excel UTF-8 BOM (\ufeff) + valid create with stock_qty > 0 + zero-stock create + invalid bounds
    bom_csv = (
        "\ufeffname,sku,unit_price,cost_price,stock_qty,mrp\n"
        "BOM Tea,BOM-1,55.50,40.00,12,60.00\n"
        "Zero Stock Item,BOM-0,20.00,10.00,0,\n"
        "Too Many Stock,BAD-INT,10.00,5.00,2147483648,\n"
        "Too High Price,BAD-DEC,10000000000.00,5.00,1,\n"
        "Three Decimals,BAD-3DP,10.125,5.00,1,\n"
    )
    res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": bom_csv},
    )
    assert res.status_code == 200
    assert res.json()["created"] == 2
    assert len(res.json()["errors"]) == 3

    # Verify StockMovement recorded for BOM-1 (restock +12) and not for BOM-0 (stock_qty=0)
    movements = client.get(f"/api/v1/stores/{store_id}/products/movements", headers=headers).json()
    assert len(movements) == 1
    assert movements[0]["movement_type"] == "restock"
    assert movements[0]["delta_qty"] == 12
    assert movements[0]["balance_after"] == 12
    assert movements[0]["reference_type"] == "csv_import"

    # 2. CSV update on BOM-1 (12 -> 17) records adjustment +5; update with same qty (0 -> 0) records no movement
    upd_csv = (
        "name,sku,unit_price,cost_price,stock_qty\n"
        "BOM Tea Updated,BOM-1,58.00,42.00,17\n"
        "Zero Stock Same,BOM-0,22.00,11.00,0\n"
    )
    upd_res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": upd_csv},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["updated"] == 2
    assert upd_res.json()["errors"] == []

    movements_after = client.get(f"/api/v1/stores/{store_id}/products/movements", headers=headers).json()
    assert len(movements_after) == 2
    adj_move = next(m for m in movements_after if m["movement_type"] == "adjustment")
    assert adj_move["delta_qty"] == 5
    assert adj_move["balance_after"] == 17
    assert adj_move["reference_type"] == "csv_import"

    # 3. Updating an archived product via SKU returns a row error
    prods = client.get(f"/api/v1/stores/{store_id}/products", headers=headers).json()
    bom_zero_id = next(p["id"] for p in prods if p["sku"] == "BOM-0")
    assert client.delete(f"/api/v1/stores/{store_id}/products/{bom_zero_id}", headers=headers).status_code == 200

    arch_csv = "name,sku,unit_price,cost_price,stock_qty\nZero Stock Archived,BOM-0,22.00,11.00,3\n"
    arch_res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": arch_csv},
    )
    assert arch_res.status_code == 200
    assert arch_res.json()["updated"] == 0
    assert len(arch_res.json()["errors"]) == 1
    assert "archived" in arch_res.json()["errors"][0].lower()

    # 4. >5,000 rows returns 422 and commits nothing
    many_rows = "name,sku,unit_price,cost_price,stock_qty\n" + "".join(
        f"Item {i},MANY-{i},10.00,5.00,1\n" for i in range(5001)
    )
    over_rows = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": many_rows},
    )
    assert over_rows.status_code == 422
    prods_after_cap = client.get(f"/api/v1/stores/{store_id}/products?limit=500", headers=headers).json()
    assert all(not (p["sku"] or "").startswith("MANY-") for p in prods_after_cap)

    # 5. >2MB CSV payload returns 422
    huge_csv = "name,unit_price\n" + ("A" * 2_000_100) + ",10.00\n"
    over_size = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": huge_csv},
    )
    assert over_size.status_code == 422

    # 6. NUL byte in CSV returns 422 instead of 500
    nul_csv = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": "name,unit_price\nBad\x00Name,10.00\n"},
    )
    assert nul_csv.status_code == 422


def test_m05_non_sku_integrity_error_not_misclassified_as_duplicate_sku(client, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    _, _, headers, store_id, _ = _register_and_create_store(client, "m05nonsku@pasaley.np")
    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Check Item", "unit_price": "10.00"},
    )
    assert prod.status_code == 201
    pid = prod.json()["id"]

    # Simulate a non-SKU IntegrityError (e.g. CHECK constraint) on commit
    orig_commit = None

    def _raise_check_integrity(*args, **kwargs):
        raise IntegrityError("UPDATE products", {}, Exception("CHECK constraint failed: ck_product_price_nonnegative"))

    from sqlalchemy.orm import Session

    monkeypatch.setattr(Session, "commit", _raise_check_integrity)
    res = client.patch(
        f"/api/v1/stores/{store_id}/products/{pid}",
        headers=headers,
        json={"name": "Updated Name"},
    )
    assert res.status_code == 409
    assert res.json()["detail"] == "Product violates a database constraint."
