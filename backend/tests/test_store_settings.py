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
