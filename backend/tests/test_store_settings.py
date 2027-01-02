def _setup_owner_store(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@store.np", "full_name": "Store Owner", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post(
        "/api/v1/stores",
        json={
            "name": "Initial Mart",
            "address": "Patan",
            "phone": "9800000000",
            "business_category": "Retail",
        },
        headers=headers,
    )
    assert store.status_code == 201
    return headers, store.json()


def test_patch_store_updates_profile_fields_and_syncs_summaries(client):
    headers, store = _setup_owner_store(client)
    store_id = store["id"]

    patch_res = client.patch(
        f"/api/v1/stores/{store_id}",
        json={
            "address": "New Road, Kathmandu",
            "phone": "+977-9801234567",
            "business_category": "Electronics",
            "tax_rate": "13.00",
        },
        headers=headers,
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["address"] == "New Road, Kathmandu"
    assert updated["phone"] == "+977-9801234567"
    assert updated["business_category"] == "Electronics"
    assert float(updated["tax_rate"]) == 13.0

    get_res = client.get(f"/api/v1/stores/{store_id}", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["address"] == "New Road, Kathmandu"
    assert get_res.json()["phone"] == "+977-9801234567"
    assert get_res.json()["business_category"] == "Electronics"
    assert float(get_res.json()["tax_rate"]) == 13.0

    list_res = client.get("/api/v1/stores", headers=headers)
    assert list_res.status_code == 200
    summary = list_res.json()[0]
    assert summary["address"] == "New Road, Kathmandu"
    assert summary["phone"] == "+977-9801234567"
    assert summary["business_category"] == "Electronics"
    assert float(summary["tax_rate"]) == 13.0

    me_res = client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    me_summary = me_res.json()["stores"][0]
    assert me_summary["address"] == "New Road, Kathmandu"
    assert me_summary["phone"] == "+977-9801234567"
    assert me_summary["business_category"] == "Electronics"
    assert float(me_summary["tax_rate"]) == 13.0


def test_patch_store_clears_nullable_fields_without_overwriting_omitted(client):
    headers, store = _setup_owner_store(client)
    store_id = store["id"]

    # First set a non-zero tax_rate
    res1 = client.patch(
        f"/api/v1/stores/{store_id}",
        json={"tax_rate": "10.50"},
        headers=headers,
    )
    assert res1.status_code == 200

    # Clear address via null, phone via empty string, business_category via null
    res2 = client.patch(
        f"/api/v1/stores/{store_id}",
        json={"address": None, "phone": "", "business_category": None},
        headers=headers,
    )
    assert res2.status_code == 200
    data = res2.json()
    assert data["address"] is None
    assert data["phone"] is None
    assert data["business_category"] is None
    # Omitted fields remain intact
    assert data["name"] == "Initial Mart"
    assert float(data["tax_rate"]) == 10.5


def test_patch_store_validation_errors(client):
    headers, store = _setup_owner_store(client)
    store_id = store["id"]

    assert client.patch(f"/api/v1/stores/{store_id}", json={"tax_rate": -1}, headers=headers).status_code == 422
    assert client.patch(f"/api/v1/stores/{store_id}", json={"tax_rate": 100.5}, headers=headers).status_code == 422
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}",
            json={"phone": "1234567890123456789012345678901"},
            headers=headers,
        ).status_code
        == 422
    )
    for bad_currency in ("USDT", "RUPEES", "NP", "12!"):
        assert (
            client.post("/api/v1/stores", json={"name": "Bad Currency", "currency_code": bad_currency}, headers=headers).status_code
            == 422
        )
        assert (
            client.patch(f"/api/v1/stores/{store_id}", json={"currency_code": bad_currency}, headers=headers).status_code
            == 422
        )


def test_members_salary_visibility_and_invite_accept_permissions_summary(client):
    owner_headers, store = _setup_owner_store(client)
    store_id = store["id"]

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cashier@store.np", "full_name": "Store Cashier", "password": "Password123!"},
    )
    assert reg.status_code == 201
    cashier_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    invite_res = client.post(
        f"/api/v1/stores/{store_id}/invites",
        json={"email": "cashier@store.np", "role": "cashier"},
        headers=owner_headers,
    )
    assert invite_res.status_code == 201

    accept_res = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": invite_res.json()["invite_token"]},
        headers=cashier_headers,
    )
    assert accept_res.status_code == 200
    accepted_summary = accept_res.json()
    assert accepted_summary["role"] == "cashier"
    assert len(accepted_summary["permissions"]) > 0

    stores_res = client.get("/api/v1/stores", headers=cashier_headers)
    assert stores_res.status_code == 200
    assert accepted_summary["permissions"] == stores_res.json()[0]["permissions"]

    owner_members = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers)
    assert owner_members.status_code == 200
    cashier_member = next(m for m in owner_members.json() if m["email"] == "cashier@store.np")
    patch_res = client.patch(
        f"/api/v1/stores/{store_id}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True, "salary_amount": "18500.00", "salary_cycle": "monthly"},
        headers=owner_headers,
    )
    assert patch_res.status_code == 200

    owner_after = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    owner_cashier_row = next(m for m in owner_after if m["email"] == "cashier@store.np")
    assert float(owner_cashier_row["salary_amount"]) == 18500.0
    assert owner_cashier_row["salary_cycle"] == "monthly"

    cashier_view = client.get(f"/api/v1/stores/{store_id}/members", headers=cashier_headers)
    assert cashier_view.status_code == 200
    for row in cashier_view.json():
        assert row["salary_amount"] is None
        assert row["salary_cycle"] is None


def test_patch_member_omitting_is_active_preserves_disabled_state_and_rejects_null(client):
    owner_headers, store = _setup_owner_store(client)
    store_id = store["id"]

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "staff-inactive@store.np", "full_name": "Inactive Staff", "password": "Password123!"},
    )
    assert reg.status_code == 201
    staff_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    invite_res = client.post(
        f"/api/v1/stores/{store_id}/invites",
        json={"email": "staff-inactive@store.np", "role": "cashier"},
        headers=owner_headers,
    )
    assert invite_res.status_code == 201
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            json={"token": invite_res.json()["invite_token"]},
            headers=staff_headers,
        ).status_code
        == 200
    )

    members = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    staff_member = next(m for m in members if m["email"] == "staff-inactive@store.np")
    owner_member = next(m for m in members if m["email"] == "owner@store.np")

    # Disable staff member
    disable_res = client.patch(
        f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
        json={"role": "cashier", "is_active": False},
        headers=owner_headers,
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["is_active"] is False

    # Updating role/salary while omitting is_active must NOT re-activate disabled staff
    patch_role_res = client.patch(
        f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
        json={"role": "manager", "salary_amount": "22000.00", "salary_cycle": "monthly"},
        headers=owner_headers,
    )
    assert patch_role_res.status_code == 200
    assert patch_role_res.json()["role"] == "manager"
    assert patch_role_res.json()["is_active"] is False
    assert float(patch_role_res.json()["salary_amount"]) == 22000.0

    # Promoting a disabled member to owner without activating (or with is_active=False) is blocked
    for owner_promote_payload in (
        {"role": "owner"},
        {"role": "owner", "is_active": False},
    ):
        assert (
            client.patch(
                f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
                json=owner_promote_payload,
                headers=owner_headers,
            ).status_code
            == 400
        )

    # Explicit null is_active, salary_amount, or salary_cycle must be rejected with 422
    for bad_payload in (
        {"role": "manager", "is_active": None},
        {"role": "manager", "salary_amount": None},
        {"role": "manager", "salary_cycle": None},
    ):
        assert (
            client.patch(
                f"/api/v1/stores/{store_id}/members/{staff_member['id']}",
                json=bad_payload,
                headers=owner_headers,
            ).status_code
            == 422
        )

    # Owner self-patch omitting is_active succeeds (does not trigger self-deactivation guard)
    owner_patch_res = client.patch(
        f"/api/v1/stores/{store_id}/members/{owner_member['id']}",
        json={"role": "owner", "salary_amount": "50000.00", "salary_cycle": "monthly"},
        headers=owner_headers,
    )
    assert owner_patch_res.status_code == 200
    assert owner_patch_res.json()["is_active"] is True


def test_invite_list_revoke_and_audit_logs(client):
    owner_headers, store = _setup_owner_store(client)
    store_id = store["id"]

    # Register a manager & cashier to verify RBAC on invite endpoints
    mgr_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "mgr-inv@store.np", "full_name": "Manager", "password": "Password123!"},
    )
    assert mgr_reg.status_code == 201
    mgr_headers = {"Authorization": f"Bearer {mgr_reg.json()['access_token']}"}

    mgr_invite = client.post(
        f"/api/v1/stores/{store_id}/invites",
        json={"email": "mgr-inv@store.np", "role": "manager"},
        headers=owner_headers,
    )
    assert mgr_invite.status_code == 201
    mgr_invite_id = mgr_invite.json()["id"]

    # Accept valid invite -> audit events recorded
    accept_res = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": mgr_invite.json()["invite_token"]},
        headers=mgr_headers,
    )
    assert accept_res.status_code == 200

    # Create a second invite and revoke it
    revoke_target = client.post(
        f"/api/v1/stores/{store_id}/invites",
        json={"email": "revoked@store.np", "role": "cashier"},
        headers=owner_headers,
    )
    assert revoke_target.status_code == 201
    revoke_id = revoke_target.json()["id"]

    # Manager lacks staff:invite permission -> 403 on list & revoke
    assert client.get(f"/api/v1/stores/{store_id}/invites", headers=mgr_headers).status_code == 403
    assert (
        client.post(f"/api/v1/stores/{store_id}/invites/{revoke_id}/revoke", headers=mgr_headers).status_code == 403
    )

    # Owner lists invites: sees both without exposing token_hash
    list_res = client.get(f"/api/v1/stores/{store_id}/invites", headers=owner_headers)
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) == 2
    by_id = {item["id"]: item for item in items}
    assert by_id[mgr_invite_id]["status"] == "accepted"
    assert by_id[revoke_id]["status"] == "pending"
    assert "token_hash" not in by_id[revoke_id]
    assert "invite_token" not in by_id[revoke_id]

    # Revoke pending invite -> 200, revoking again -> 409, revoking accepted -> 409
    revoked_res = client.post(f"/api/v1/stores/{store_id}/invites/{revoke_id}/revoke", headers=owner_headers)
    assert revoked_res.status_code == 200
    assert revoked_res.json()["status"] == "revoked"
    assert revoked_res.json()["revoked_at"] is not None

    assert (
        client.post(f"/api/v1/stores/{store_id}/invites/{revoke_id}/revoke", headers=owner_headers).status_code == 409
    )
    assert (
        client.post(f"/api/v1/stores/{store_id}/invites/{mgr_invite_id}/revoke", headers=owner_headers).status_code
        == 409
    )

    # Accepting a revoked invite returns 410
    rev_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "revoked@store.np", "full_name": "Revoked User", "password": "Password123!"},
    )
    assert rev_reg.status_code == 201
    rev_headers = {"Authorization": f"Bearer {rev_reg.json()['access_token']}"}
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            json={"token": revoke_target.json()["invite_token"]},
            headers=rev_headers,
        ).status_code
        == 410
    )

    # Verify audit events were logged for invite.create, invite.accept, invite.revoke
    audit_res = client.get(f"/api/v1/stores/{store_id}/audit", headers=owner_headers)
    assert audit_res.status_code == 200
    actions = {ev["action"] for ev in audit_res.json()["items"]}
    assert {"invite.create", "invite.accept", "invite.revoke"}.issubset(actions)


def test_store_photo_url_allows_safe_data_image_and_blocks_xss(client):
    headers, store = _setup_owner_store(client)
    store_id = store["id"]

    data_png = "data:image/png;base64,iVBORw0KGgo="
    patch_ok = client.patch(
        f"/api/v1/stores/{store_id}",
        json={"store_photo_url": data_png},
        headers=headers,
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["store_photo_url"] == data_png

    create_ok = client.post(
        "/api/v1/stores",
        json={"name": "Logo Store", "store_photo_url": data_png},
        headers=headers,
    )
    assert create_ok.status_code == 201
    assert create_ok.json()["store_photo_url"] == data_png

    for bad_url in (
        "javascript:alert(1)",
        "data:image/svg+xml;base64,PHN2Zz4=",
        "data:text/html,<script>alert(1)</script>",
    ):
        assert (
            client.patch(
                f"/api/v1/stores/{store_id}",
                json={"store_photo_url": bad_url},
                headers=headers,
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/stores",
                json={"name": "Bad Logo Store", "store_photo_url": bad_url},
                headers=headers,
            ).status_code
            == 422
        )
