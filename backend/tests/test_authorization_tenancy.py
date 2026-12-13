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

    # Deactivating cashier membership blocks further access
    members = client.get(
        f"/api/v1/stores/{store_a['id']}/members",
        headers={"Authorization": f"Bearer {owner_a_token}"},
    ).json()
    cashier_member = next(m for m in members if m["email"] == "cashier@shop.np")
    client.patch(
        f"/api/v1/stores/{store_a['id']}/members/{cashier_member['id']}",
        json={"role": "cashier", "is_active": False},
        headers={"Authorization": f"Bearer {owner_a_token}"},
    )
    assert (
        client.get(
            f"/api/v1/stores/{store_a['id']}/products",
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 403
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
