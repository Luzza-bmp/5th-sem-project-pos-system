from app.dependencies import ALL_PERMISSIONS, ROLE_PERMISSIONS


def _register_and_token(client, email: str, name: str) -> str:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "Password123!"},
    )
    assert res.status_code == 201
    return res.json()["access_token"]


def test_cross_tenant_isolation_and_role_permissions(client):
    owner_a_token = _register_and_token(client, "ownera@shop.np", "Owner A")
    owner_b_token = _register_and_token(client, "ownerb@shop.np", "Owner B")
    cashier_token = _register_and_token(client, "cashier@shop.np", "Cashier A")

    store_a = client.post(
        "/api/v1/stores",
        json={"name": "Shop Alpha"},
        headers={"Authorization": f"Bearer {owner_a_token}"},
    ).json()
    store_b = client.post(
        "/api/v1/stores",
        json={"name": "Shop Beta"},
        headers={"Authorization": f"Bearer {owner_b_token}"},
    ).json()

    # Owner A creates a product in Store A
    prod_a = client.post(
        f"/api/v1/stores/{store_a['id']}/products",
        json={"name": "Wai Wai Noodles", "unit_price": "25.00", "stock_qty": 40},
        headers={"Authorization": f"Bearer {owner_a_token}"},
    )
    assert prod_a.status_code == 201

    # Owner B cannot access Store A products or reports
    cross_read = client.get(
        f"/api/v1/stores/{store_a['id']}/products",
        headers={"Authorization": f"Bearer {owner_b_token}"},
    )
    assert cross_read.status_code == 403

    # Owner A invites Cashier A
    invite = client.post(
        f"/api/v1/stores/{store_a['id']}/invites",
        json={"email": "cashier@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner_a_token}"},
    )
    assert invite.status_code == 201
    invite_token = invite.json()["invite_token"]

    # Owner B cannot accept Cashier A's invite
    wrong_user_accept = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": invite_token},
        headers={"Authorization": f"Bearer {owner_b_token}"},
    )
    assert wrong_user_accept.status_code == 403

    # Cashier A accepts invite
    accepted = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": invite_token},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["role"] == "cashier"

    # Cashier can read products, but CANNOT create products or approve AI restock
    assert (
        client.get(
            f"/api/v1/stores/{store_a['id']}/products",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_a['id']}/products",
            json={"name": "Unauthorized Item", "unit_price": "10.00", "stock_qty": 5},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )

    # Deactivating cashier membership blocks further access, keeps member visible to owner/manager,
    # hides from other cashiers, and can be re-enabled
    members = client.get(
        f"/api/v1/stores/{store_a['id']}/members",
        headers={"Authorization": f"Bearer {owner_a_token}"},
    ).json()
    cashier_member = next(m for m in members if m["email"] == "cashier@shop.np")
    disable_res = client.patch(
        f"/api/v1/stores/{store_a['id']}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": False},
        headers={"Authorization": f"Bearer {owner_a_token}"},
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["is_active"] is False

    owner_members_after_disable = client.get(
        f"/api/v1/stores/{store_a['id']}/members",
        headers={"Authorization": f"Bearer {owner_a_token}"},
    ).json()
    disabled_entry = next((m for m in owner_members_after_disable if m["id"] == cashier_member["id"]), None)
    assert disabled_entry is not None
    assert disabled_entry["is_active"] is False

    assert (
        client.get(
            f"/api/v1/stores/{store_a['id']}/products",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )

    # Re-enabling restores access
    enable_res = client.patch(
        f"/api/v1/stores/{store_a['id']}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True},
        headers={"Authorization": f"Bearer {owner_a_token}"},
    )
    assert enable_res.status_code == 200
    assert enable_res.json()["is_active"] is True
    assert (
        client.get(
            f"/api/v1/stores/{store_a['id']}/products",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )
    assert store_b["id"] != store_a["id"]


def test_cashier_blocked_from_price_override_and_custom_items(client):
    owner_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pos-owner@shop.np", "full_name": "POS Owner", "password": "Password123"},
    )
    owner_token = owner_reg.json()["access_token"]
    store = client.post(
        "/api/v1/stores",
        json={"name": "POS Role Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    prod = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Catalog Tea", "unit_price": "100.00", "stock_qty": 20},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    invite = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "pos-cashier@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    cashier_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pos-cashier@shop.np", "full_name": "POS Cashier", "password": "Password123"},
    )
    cashier_token = cashier_reg.json()["access_token"]
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            json={"token": invite["invite_token"]},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )

    override_res = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1, "unit_price": "50.00"}]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert override_res.status_code == 403

    custom_res = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [], "custom_items": [{"name": "Carry Bag", "qty": 1, "unit_price": "10.00"}]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert custom_res.status_code == 403

    cashier_ok = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 2}]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert cashier_ok.status_code == 201
    assert cashier_ok.json()["total"] == "200.00"

    owner_ok = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={
            "items": [{"product_id": prod["id"], "qty": 1, "unit_price": "80.00"}],
            "custom_items": [{"name": "Gift Wrap", "qty": 1, "unit_price": "20.00"}],
        },
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert owner_ok.status_code == 201
    assert owner_ok.json()["total"] == "100.00"


def test_role_promotion_demotion_custom_perms_and_last_owner_guard(client):
    owner_token = _register_and_token(client, "role-owner@shop.np", "Role Owner")
    staff_token = _register_and_token(client, "role-staff@shop.np", "Role Staff")

    store = client.post(
        "/api/v1/stores",
        json={"name": "Role Management Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    invite = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "role-staff@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            json={"token": invite["invite_token"]},
            headers={"Authorization": f"Bearer {staff_token}"},
        ).status_code
        == 200
    )

    members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    owner_member = next(m for m in members if m["email"] == "role-owner@shop.np")
    staff_member = next(m for m in members if m["email"] == "role-staff@shop.np")

    # Cashier cannot create products initially
    assert (
        client.post(
            f"/api/v1/stores/{store['id']}/products",
            json={"name": "Before Promo", "unit_price": "10.00", "stock_qty": 5},
            headers={"Authorization": f"Bearer {staff_token}"},
        ).status_code
        == 403
    )

    # Promote cashier -> manager (passing a base perm + an extra grantable perm strips the base perm)
    promo_res = client.patch(
        f"/api/v1/stores/{store['id']}/members/{staff_member['id']}",
        json={
            "role": "manager",
            "is_active": True,
            "custom_permissions": ["product:write", "audit:read"],
        },
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert promo_res.status_code == 200
    assert promo_res.json()["role"] == "manager"
    assert promo_res.json()["custom_permissions"] == []

    # Promoted manager can now create products
    assert (
        client.post(
            f"/api/v1/stores/{store['id']}/products",
            json={"name": "After Promo", "unit_price": "15.00", "stock_qty": 5},
            headers={"Authorization": f"Bearer {staff_token}"},
        ).status_code
        == 201
    )

    # Demote manager -> cashier with custom_permissions=[] revokes product:write
    demo_res = client.patch(
        f"/api/v1/stores/{store['id']}/members/{staff_member['id']}",
        json={"role": "cashier", "is_active": True, "custom_permissions": []},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert demo_res.status_code == 200
    assert demo_res.json()["role"] == "cashier"
    assert demo_res.json()["custom_permissions"] == []
    assert (
        client.post(
            f"/api/v1/stores/{store['id']}/products",
            json={"name": "After Demo", "unit_price": "20.00", "stock_qty": 5},
            headers={"Authorization": f"Bearer {staff_token}"},
        ).status_code
        == 403
    )

    # Sole active owner cannot be demoted
    sole_owner_res = client.patch(
        f"/api/v1/stores/{store['id']}/members/{owner_member['id']}",
        json={"role": "manager", "is_active": True},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert sole_owner_res.status_code == 400
    assert sole_owner_res.json()["detail"] == "Store must have at least one active owner"

    # Promoting staff to owner allows demoting the original owner
    promote_owner_res = client.patch(
        f"/api/v1/stores/{store['id']}/members/{staff_member['id']}",
        json={"role": "owner", "is_active": True, "custom_permissions": []},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert promote_owner_res.status_code == 200
    assert promote_owner_res.json()["role"] == "owner"

    demote_orig_res = client.patch(
        f"/api/v1/stores/{store['id']}/members/{owner_member['id']}",
        json={"role": "manager", "is_active": True, "custom_permissions": []},
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert demote_orig_res.status_code == 200
    assert demote_orig_res.json()["role"] == "manager"


def test_owner_disable_and_permanent_remove_rules(client):
    owner1_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner1-rm@shop.np", "full_name": "Owner One", "password": "Password123"},
    )
    owner1_token = owner1_reg.json()["access_token"]
    store = client.post(
        "/api/v1/stores",
        json={"name": "Owner Remove Store"},
        headers={"Authorization": f"Bearer {owner1_token}"},
    ).json()

    # Invite second user and promote to owner; invite two cashiers
    inv_o2 = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "owner2-rm@shop.np", "role": "manager"},
        headers={"Authorization": f"Bearer {owner1_token}"},
    ).json()
    owner2_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner2-rm@shop.np", "full_name": "Owner Two", "password": "Password123"},
    )
    owner2_token = owner2_reg.json()["access_token"]
    client.post(
        "/api/v1/stores/invites/accept",
        json={"token": inv_o2["invite_token"]},
        headers={"Authorization": f"Bearer {owner2_token}"},
    )

    inv_c1 = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "cashier1-rm@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner1_token}"},
    ).json()
    c1_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cashier1-rm@shop.np", "full_name": "Cashier One", "password": "Password123"},
    )
    c1_token = c1_reg.json()["access_token"]
    client.post(
        "/api/v1/stores/invites/accept",
        json={"token": inv_c1["invite_token"]},
        headers={"Authorization": f"Bearer {c1_token}"},
    )

    inv_c2 = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "cashier2-rm@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner1_token}"},
    ).json()
    c2_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cashier2-rm@shop.np", "full_name": "Cashier Two", "password": "Password123"},
    )
    c2_token = c2_reg.json()["access_token"]
    client.post(
        "/api/v1/stores/invites/accept",
        json={"token": inv_c2["invite_token"]},
        headers={"Authorization": f"Bearer {c2_token}"},
    )

    members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner1_token}"},
    ).json()
    owner1_member = next(m for m in members if m["email"] == "owner1-rm@shop.np")
    owner2_member = next(m for m in members if m["email"] == "owner2-rm@shop.np")
    c1_member = next(m for m in members if m["email"] == "cashier1-rm@shop.np")
    c2_member = next(m for m in members if m["email"] == "cashier2-rm@shop.np")

    # Promote owner2 to owner
    assert (
        client.patch(
            f"/api/v1/stores/{store['id']}/members/{owner2_member['id']}",
            json={"role": "owner", "is_active": True},
            headers={"Authorization": f"Bearer {owner1_token}"},
        ).status_code
        == 200
    )

    # Owner1 cannot disable Owner2
    dis_owner2 = client.patch(
        f"/api/v1/stores/{store['id']}/members/{owner2_member['id']}",
        json={"role": "owner", "is_active": False},
        headers={"Authorization": f"Bearer {owner1_token}"},
    )
    assert dis_owner2.status_code == 400
    assert dis_owner2.json()["detail"] == "Owner accounts cannot be disabled"

    # Owner1 cannot remove self or Owner2
    rm_self = client.delete(
        f"/api/v1/stores/{store['id']}/members/{owner1_member['id']}",
        headers={"Authorization": f"Bearer {owner1_token}"},
    )
    assert rm_self.status_code == 400
    assert rm_self.json()["detail"] == "Owner cannot remove self"

    rm_owner2 = client.delete(
        f"/api/v1/stores/{store['id']}/members/{owner2_member['id']}",
        headers={"Authorization": f"Bearer {owner1_token}"},
    )
    assert rm_owner2.status_code == 400
    assert rm_owner2.json()["detail"] == "Owner accounts cannot be removed"

    # Disable Cashier1: visible to owner, hidden from Cashier2
    assert (
        client.patch(
            f"/api/v1/stores/{store['id']}/members/{c1_member['id']}",
            json={"role": "cashier", "is_active": False},
            headers={"Authorization": f"Bearer {owner1_token}"},
        ).status_code
        == 200
    )
    c2_visible_members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {c2_token}"},
    ).json()
    assert all(m["id"] != c1_member["id"] for m in c2_visible_members)

    # Permanently remove Cashier1
    rm_c1 = client.delete(
        f"/api/v1/stores/{store['id']}/members/{c1_member['id']}",
        headers={"Authorization": f"Bearer {owner1_token}"},
    )
    assert rm_c1.status_code == 204

    owner_members_after_rm = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner1_token}"},
    ).json()
    assert all(m["id"] != c1_member["id"] for m in owner_members_after_rm)
    assert (
        client.get(
            f"/api/v1/stores/{store['id']}/products",
            headers={"Authorization": f"Bearer {c1_token}"},
        ).status_code
        == 403
    )


def test_accept_invite_last_owner_guard(client):
    owner_token = _register_and_token(client, "invite-sole-owner@shop.np", "Sole Owner")
    second_token = _register_and_token(client, "invite-second-owner@shop.np", "Second Owner")

    store = client.post(
        "/api/v1/stores",
        json={"name": "Invite Last Owner Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    # Sole owner invites their own email as cashier and tries to accept it
    self_invite = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "invite-sole-owner@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert self_invite.status_code == 201
    self_token = self_invite.json()["invite_token"]

    demote_attempt = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": self_token},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert demote_attempt.status_code == 400
    assert demote_attempt.json()["detail"] == "Store must have at least one active owner"

    # Owner retains owner role and remains active
    members_after_reject = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    owner_member = next(m for m in members_after_reject if m["email"] == "invite-sole-owner@shop.np")
    assert owner_member["role"] == "owner"
    assert owner_member["is_active"] is True

    # Invite second user and promote them to owner
    second_invite = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "invite-second-owner@shop.np", "role": "manager"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert second_invite.status_code == 201
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            json={"token": second_invite.json()["invite_token"]},
            headers={"Authorization": f"Bearer {second_token}"},
        ).status_code
        == 200
    )

    members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    second_member = next(m for m in members if m["email"] == "invite-second-owner@shop.np")
    assert (
        client.patch(
            f"/api/v1/stores/{store['id']}/members/{second_member['id']}",
            json={"role": "owner", "is_active": True},
            headers={"Authorization": f"Bearer {owner_token}"},
        ).status_code
        == 200
    )

    # With another active owner present, the same earlier self-invite can now be accepted
    accepted = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": self_token},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["role"] == "cashier"

    final_members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {second_token}"},
    ).json()
    orig_final = next(m for m in final_members if m["email"] == "invite-sole-owner@shop.np")
    second_final = next(m for m in final_members if m["email"] == "invite-second-owner@shop.np")
    assert orig_final["role"] == "cashier"
    assert second_final["role"] == "owner"

    # Re-accepting the now-consumed invite returns 409
    re_accept = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": self_token},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert re_accept.status_code == 409


def test_member_salary_masked_without_staff_manage_permission(client):
    owner_token = _register_and_token(client, "salary-owner@shop.np", "Salary Owner")
    manager_token = _register_and_token(client, "salary-mgr@shop.np", "Salary Manager")
    cashier_token = _register_and_token(client, "salary-cashier@shop.np", "Salary Cashier")

    store = client.post(
        "/api/v1/stores",
        json={"name": "Salary Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    for email, role, user_token in (
        ("salary-mgr@shop.np", "manager", manager_token),
        ("salary-cashier@shop.np", "cashier", cashier_token),
    ):
        inv = client.post(
            f"/api/v1/stores/{store['id']}/invites",
            json={"email": email, "role": role},
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert inv.status_code == 201
        acc = client.post(
            "/api/v1/stores/invites/accept",
            json={"token": inv.json()["invite_token"]},
            headers={"Authorization": f"Bearer {user_token}"},
        )
        assert acc.status_code == 200

    members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    by_email = {m["email"]: m for m in members}

    for email, role, amount, cycle in (
        ("salary-owner@shop.np", "owner", "50000.00", "monthly"),
        ("salary-mgr@shop.np", "manager", "25000.00", "weekly"),
        ("salary-cashier@shop.np", "cashier", "12000.00", "daily"),
    ):
        patch_res = client.patch(
            f"/api/v1/stores/{store['id']}/members/{by_email[email]['id']}",
            json={
                "role": role,
                "is_active": True,
                "salary_amount": amount,
                "salary_cycle": cycle,
            },
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert patch_res.status_code == 200

    owner_view = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert owner_view.status_code == 200
    owner_by_email = {m["email"]: m for m in owner_view.json()}
    assert float(owner_by_email["salary-owner@shop.np"]["salary_amount"]) == 50000.0
    assert owner_by_email["salary-owner@shop.np"]["salary_cycle"] == "monthly"
    assert float(owner_by_email["salary-mgr@shop.np"]["salary_amount"]) == 25000.0
    assert owner_by_email["salary-mgr@shop.np"]["salary_cycle"] == "weekly"
    assert float(owner_by_email["salary-cashier@shop.np"]["salary_amount"]) == 12000.0
    assert owner_by_email["salary-cashier@shop.np"]["salary_cycle"] == "daily"

    for token in (manager_token, cashier_token):
        res = client.get(
            f"/api/v1/stores/{store['id']}/members",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        rows = res.json()
        assert len(rows) == 3
        for row in rows:
            assert row["salary_amount"] is None
            assert row["salary_cycle"] is None


def test_accept_invite_returns_resolved_permissions(client):
    owner_token = _register_and_token(client, "perm-owner@shop.np", "Perm Owner")
    cashier_token = _register_and_token(client, "perm-cashier@shop.np", "Perm Cashier")
    manager_token = _register_and_token(client, "perm-mgr@shop.np", "Perm Manager")

    store = client.post(
        "/api/v1/stores",
        json={"name": "Invite Perms Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    cashier_inv = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "perm-cashier@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    cashier_accept = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": cashier_inv["invite_token"]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert cashier_accept.status_code == 200
    assert cashier_accept.json()["role"] == "cashier"
    assert cashier_accept.json()["permissions"] == sorted(ROLE_PERMISSIONS["cashier"])

    cashier_stores = client.get(
        "/api/v1/stores",
        headers={"Authorization": f"Bearer {cashier_token}"},
    ).json()
    assert cashier_accept.json()["permissions"] == cashier_stores[0]["permissions"]

    mgr_inv = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "perm-mgr@shop.np", "role": "manager"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    mgr_accept = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": mgr_inv["invite_token"]},
        headers={"Authorization": f"Bearer {manager_token}"},
    )
    assert mgr_accept.status_code == 200
    assert mgr_accept.json()["role"] == "manager"
    assert mgr_accept.json()["permissions"] == sorted(ROLE_PERMISSIONS["manager"])

    mgr_stores = client.get(
        "/api/v1/stores",
        headers={"Authorization": f"Bearer {manager_token}"},
    ).json()
    assert mgr_accept.json()["permissions"] == mgr_stores[0]["permissions"]

    # Grant custom permission to existing cashier, then re-invite as cashier
    members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    cashier_member = next(m for m in members if m["email"] == "perm-cashier@shop.np")
    patch_res = client.patch(
        f"/api/v1/stores/{store['id']}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True, "custom_permissions": ["product:write"]},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert patch_res.status_code == 200

    re_inv = client.post(
        f"/api/v1/stores/{store['id']}/invites",
        json={"email": "perm-cashier@shop.np", "role": "cashier"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    re_accept = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": re_inv["invite_token"]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert re_accept.status_code == 200
    expected_custom = sorted(ROLE_PERMISSIONS["cashier"] | {"product:write"})
    assert re_accept.json()["permissions"] == expected_custom
    cashier_stores_after = client.get(
        "/api/v1/stores",
        headers={"Authorization": f"Bearer {cashier_token}"},
    ).json()
    assert re_accept.json()["permissions"] == cashier_stores_after[0]["permissions"]


def _setup_roles_store(client, prefix: str):
    owner_token = _register_and_token(client, f"{prefix}-owner@shop.np", "Owner")
    manager_token = _register_and_token(client, f"{prefix}-mgr@shop.np", "Manager")
    cashier_token = _register_and_token(client, f"{prefix}-cashier@shop.np", "Cashier")

    store = client.post(
        "/api/v1/stores",
        json={"name": f"{prefix} Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    for email, role, token in [
        (f"{prefix}-mgr@shop.np", "manager", manager_token),
        (f"{prefix}-cashier@shop.np", "cashier", cashier_token),
    ]:
        inv = client.post(
            f"/api/v1/stores/{store['id']}/invites",
            json={"email": email, "role": role},
            headers={"Authorization": f"Bearer {owner_token}"},
        ).json()
        acc = client.post(
            "/api/v1/stores/invites/accept",
            json={"token": inv["invite_token"]},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert acc.status_code == 200

    members = client.get(
        f"/api/v1/stores/{store['id']}/members",
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    cashier_member = next(m for m in members if m["email"] == f"{prefix}-cashier@shop.np")
    manager_member = next(m for m in members if m["email"] == f"{prefix}-mgr@shop.np")
    return store, owner_token, manager_token, cashier_token, manager_member, cashier_member


def _create_paid_invoice(client, store_id: str, product_id: str, token: str) -> str:
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": product_id, "qty": 1}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert inv.status_code == 201
    inv_id = inv.json()["id"]
    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": inv_id, "provider": "cash"},
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    ver = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"], "simulate_outcome": "success"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ver.status_code == 200
    return inv_id


def test_orders_manage_permission_and_cashier_cancel_draft(client):
    store, owner_token, manager_token, cashier_token, _mgr_m, cashier_member = _setup_roles_store(client, "h02")
    store_id = store["id"]
    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        json={"name": "Masala Tea", "unit_price": "50.00", "stock_qty": 30},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    paid_inv_id = _create_paid_invoice(client, store_id, prod["id"], cashier_token)

    # Cashier without orders:manage is blocked from edit, void, and return
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv_id}",
            json={"customer_name": "Denied"},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv_id}/void",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv_id}/return",
            json={"reason": "Test"},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )

    # Cashier CAN cancel their own unpaid draft via /cancel-draft, but NOT a paid invoice or another user's draft
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv_id}/cancel-draft",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 409
    )

    cashier_draft = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    ).json()
    init_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": cashier_draft["id"], "provider": "khalti_test"},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert init_pay.status_code == 201
    owner_draft = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()

    # Cross-store cancel-draft is blocked with 403
    other_store = client.post(
        "/api/v1/stores",
        json={"name": "Other Tenant Store"},
        headers={"Authorization": f"Bearer {owner_token}"},
    ).json()
    assert (
        client.post(
            f"/api/v1/stores/{other_store['id']}/invoices/{cashier_draft['id']}/cancel-draft",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{owner_draft['id']}/cancel-draft",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )
    cancel_own = client.post(
        f"/api/v1/stores/{store_id}/invoices/{cashier_draft['id']}/cancel-draft",
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert cancel_own.status_code == 200
    assert cancel_own.json()["status"] == "cancelled"
    assert all(p["status"] == "failed" for p in cancel_own.json()["payments"])
    # Idempotent repeat
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{cashier_draft['id']}/cancel-draft",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )

    # Verified payment blocks /cancel-draft even if invoice status were still draft/pending_payment
    ver_draft = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    ).json()
    ver_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": ver_draft["id"], "provider": "cash"},
        headers={"Authorization": f"Bearer {cashier_token}"},
    ).json()
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/payments/verify",
            json={"provider_ref": ver_pay["provider_ref"], "paid_amount": ver_pay["amount"], "simulate_outcome": "success"},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{ver_draft['id']}/cancel-draft",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 409
    )

    # Manager and Owner succeed on edit, void, and return
    mgr_inv = _create_paid_invoice(client, store_id, prod["id"], cashier_token)
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/invoices/{mgr_inv}",
            json={"customer_name": "Mgr Edited"},
            headers={"Authorization": f"Bearer {manager_token}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{mgr_inv}/void",
            headers={"Authorization": f"Bearer {manager_token}"},
        ).status_code
        == 200
    )
    owner_inv = _create_paid_invoice(client, store_id, prod["id"], cashier_token)
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{owner_inv}/return",
            json={"reason": "Owner return"},
            headers={"Authorization": f"Bearer {owner_token}"},
        ).status_code
        == 200
    )

    # Granting custom_permissions=["orders:manage"] to cashier enables edit/void/return; revoking restores 403
    grant = client.patch(
        f"/api/v1/stores/{store_id}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True, "custom_permissions": ["orders:manage"]},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert grant.status_code == 200

    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv_id}",
            json={"customer_name": "Cashier Edited"},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv_id}/return",
            json={"reason": "Cashier custom return"},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )
    cashier_void_inv = _create_paid_invoice(client, store_id, prod["id"], cashier_token)
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{cashier_void_inv}/void",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )

    revoke = client.patch(
        f"/api/v1/stores/{store_id}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True, "custom_permissions": []},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert revoke.status_code == 200
    after_revoke_inv = _create_paid_invoice(client, store_id, prod["id"], cashier_token)
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{after_revoke_inv}/void",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
    )


def test_audit_read_permission_roles_and_custom_grant(client):
    store, owner_token, manager_token, cashier_token, _mgr_m, cashier_member = _setup_roles_store(client, "h03")
    store_id = store["id"]

    assert client.get(f"/api/v1/stores/{store_id}/audit", headers={"Authorization": f"Bearer {cashier_token}"}).status_code == 403
    assert client.get(f"/api/v1/stores/{store_id}/audit", headers={"Authorization": f"Bearer {manager_token}"}).status_code == 200
    assert client.get(f"/api/v1/stores/{store_id}/audit", headers={"Authorization": f"Bearer {owner_token}"}).status_code == 200

    grant = client.patch(
        f"/api/v1/stores/{store_id}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True, "custom_permissions": ["audit:read"]},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert grant.status_code == 200
    assert client.get(f"/api/v1/stores/{store_id}/audit", headers={"Authorization": f"Bearer {cashier_token}"}).status_code == 200

    revoke = client.patch(
        f"/api/v1/stores/{store_id}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": True, "custom_permissions": []},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert revoke.status_code == 200
    assert client.get(f"/api/v1/stores/{store_id}/audit", headers={"Authorization": f"Bearer {cashier_token}"}).status_code == 403


def test_devices_manage_is_owner_only(client):
    store, owner_token, manager_token, cashier_token, manager_member, cashier_member = _setup_roles_store(client, "h04")
    store_id = store["id"]

    # Owner registers and syncs a device
    created = client.post(
        f"/api/v1/stores/{store_id}/devices",
        json={"device_name": "Main Counter", "device_type": "pos_terminal", "sync_mode": "cloud"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert created.status_code == 201
    device_id = created.json()["id"]
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/devices/{device_id}/sync",
            headers={"Authorization": f"Bearer {owner_token}"},
        ).status_code
        == 200
    )

    # Manager and Cashier can list devices (reports:read), but cannot register or sync
    for token in (manager_token, cashier_token):
        assert client.get(f"/api/v1/stores/{store_id}/devices", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        assert (
            client.post(
                f"/api/v1/stores/{store_id}/devices",
                json={"device_name": "Rogue POS", "device_type": "pos_terminal", "sync_mode": "cloud"},
                headers={"Authorization": f"Bearer {token}"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/stores/{store_id}/devices/{device_id}/sync",
                headers={"Authorization": f"Bearer {token}"},
            ).status_code
            == 403
        )

    # Attempting to grant owner-only devices:manage to manager or cashier is rejected/stripped
    for member, role in [(manager_member, "manager"), (cashier_member, "cashier")]:
        res = client.patch(
            f"/api/v1/stores/{store_id}/members/{member['id']}",
            json={"role": role, "is_active": True, "custom_permissions": ["devices:manage"]},
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert res.status_code in (200, 400, 422)
        if res.status_code == 200:
            assert "devices:manage" not in res.json()["custom_permissions"]

    for token in (manager_token, cashier_token):
        assert (
            client.post(
                f"/api/v1/stores/{store_id}/devices",
                json={"device_name": "Escalated POS", "device_type": "pos_terminal", "sync_mode": "cloud"},
                headers={"Authorization": f"Bearer {token}"},
            ).status_code
            == 403
        )


def test_all_role_permissions_are_enforced_on_routes():
    from app.main import app

    enforced: set[str] = set()

    def _walk_routes(routes):
        for r in routes:
            if hasattr(r, "original_router"):
                yield from _walk_routes(r.original_router.routes)
            elif hasattr(r, "routes"):
                yield from _walk_routes(r.routes)
            elif hasattr(r, "dependant"):
                yield r

    def _collect(dependant):
        call = getattr(dependant, "call", None)
        if call is not None and getattr(call, "__closure__", None):
            for cell in call.__closure__:
                val = cell.cell_contents
                if isinstance(val, str) and val in ALL_PERMISSIONS:
                    enforced.add(val)
        for sub in getattr(dependant, "dependencies", []) or []:
            _collect(sub)

    for route in _walk_routes(app.routes):
        dependant = getattr(route, "dependant", None)
        if dependant is not None:
            _collect(dependant)

    missing = ALL_PERMISSIONS - enforced
    assert missing == set(), f"Unenforced permissions in ROLE_PERMISSIONS: {sorted(missing)}"


def test_global_search_gates_invoices_and_parties_by_permission(client, monkeypatch):
    from app.dependencies import ROLE_PERMISSIONS

    store, owner_token, _mgr_token, cashier_token, _mgr_m, _cashier_m = _setup_roles_store(client, "searchrbac")
    store_id = store["id"]
    owner_h = {"Authorization": f"Bearer {owner_token}"}
    cashier_h = {"Authorization": f"Bearer {cashier_token}"}

    # Seed a product, party, and invoice all matching "Alpha"
    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=owner_h,
        json={"name": "Alpha Tea", "sku": "ALP-1", "category": "Tea", "unit_type": "pcs", "unit_price": "100.00", "cost_price": "50.00", "stock_qty": 10},
    )
    assert prod.status_code == 201
    party = client.post(
        f"/api/v1/stores/{store_id}/parties",
        headers=owner_h,
        json={"party_type": "customer", "name": "Alpha Customer"},
    )
    assert party.status_code == 201
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=owner_h,
        json={"items": [{"product_id": prod.json()["id"], "qty": 1}], "customer_name": "Alpha Customer", "payment_method": "cash"},
    )
    assert inv.status_code == 201

    # Restrict cashier role to only product:read (without reports:read or parties:read)
    monkeypatch.setitem(ROLE_PERMISSIONS, "cashier", {"product:read"})

    restricted_res = client.get(f"/api/v1/stores/{store_id}/search?q=Alpha", headers=cashier_h)
    assert restricted_res.status_code == 200
    body = restricted_res.json()
    assert len(body["products"]) == 1
    assert body["invoices"] == []
    assert body["parties"] == []

    # Owner with all permissions sees all three buckets
    owner_res = client.get(f"/api/v1/stores/{store_id}/search?q=Alpha", headers=owner_h)
    assert owner_res.status_code == 200
    obody = owner_res.json()
    assert len(obody["products"]) == 1
    assert len(obody["invoices"]) == 1
    assert len(obody["parties"]) == 1
