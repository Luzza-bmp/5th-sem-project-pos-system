def _setup_store_with_product(client, stock_qty: int = 3):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pos@shop.np", "full_name": "POS Owner", "password": "Password123!"},
    )
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    store = client.post("/api/v1/stores", json={"name": "POS Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Dairy Milk", "unit_price": "120.00", "stock_qty": stock_qty},
        headers=headers,
    ).json()
    return headers, store, product


def test_server_totals_atomic_stock_and_idempotent_finalization(client):
    headers, store, product = _setup_store_with_product(client, stock_qty=3)

    # Insufficient stock is rejected upfront
    too_many = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 5}]},
        headers=headers,
    )
    assert too_many.status_code == 409

    # Create two competing invoices for the last 2 units each (stock is 3)
    inv1 = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 2}], "discount": "10.00"},
        headers=headers,
    ).json()
    assert inv1["subtotal"] == "240.00"
    assert inv1["total"] == "230.00"

    inv2 = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 2}]},
        headers=headers,
    ).json()

    # Finalizing without payment verification must fail (402)
    unpaid_finalize = client.post(
        f"/api/v1/stores/{store['id']}/invoices/{inv1['id']}/finalize",
        headers=headers,
    )
    assert unpaid_finalize.status_code == 402

    # Pay and verify inv1 -> stock becomes 1
    p1 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": inv1["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    v1 = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p1["provider_ref"], "paid_amount": "230.00"},
        headers=headers,
    )
    assert v1.status_code == 200
    assert v1.json()["invoice"]["status"] == "paid"

    # Idempotent re-finalization of inv1 does NOT deduct stock twice
    refinalize = client.post(
        f"/api/v1/stores/{store['id']}/invoices/{inv1['id']}/finalize",
        headers=headers,
    )
    assert refinalize.status_code == 200

    # Competing inv2 (needs 2 units, only 1 left) must fail cleanly on verification/finalization
    p2 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": inv2["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    v2 = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p2["provider_ref"], "paid_amount": "240.00"},
        headers=headers,
    )
    assert v2.status_code == 409

    # Verify final stock is exactly 1
    products = client.get(f"/api/v1/stores/{store['id']}/products", headers=headers).json()
    assert products[0]["stock_qty"] == 1
