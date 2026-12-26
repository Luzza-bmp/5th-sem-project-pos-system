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
