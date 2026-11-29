def test_ai_restock_store_scoped_matching_resolution_and_idempotent_approval(client):
    reg_a = client.post(
        "/api/v1/auth/register",
        json={"email": "a@store.np", "full_name": "Owner A", "password": "Password123!"},
    )
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
    store_a = client.post("/api/v1/stores", json={"name": "Store A"}, headers=headers_a).json()

    reg_b = client.post(
        "/api/v1/auth/register",
        json={"email": "b@store.np", "full_name": "Owner B", "password": "Password123!"},
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}
    store_b = client.post("/api/v1/stores", json={"name": "Store B"}, headers=headers_b).json()

    prod_a1 = client.post(
        f"/api/v1/stores/{store_a['id']}/products",
        json={"name": "Wai Wai Chicken", "unit_price": "25.00", "stock_qty": 10},
        headers=headers_a,
    ).json()
    prod_a2 = client.post(
        f"/api/v1/stores/{store_a['id']}/products",
        json={"name": "Basmati Rice 5kg", "unit_price": "850.00", "stock_qty": 5},
        headers=headers_a,
    ).json()
    # Product in Store B must NEVER be matched for Store A
    client.post(
        f"/api/v1/stores/{store_b['id']}/products",
        json={"name": "Galaxy Chocolate", "unit_price": "150.00", "stock_qty": 20},
        headers=headers_b,
    )

    # Unparseable instruction returns 422
    bad_ai = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/propose",
        json={"instruction_text": "hello there how are you"},
        headers=headers_a,
    )
    assert bad_ai.status_code == 422

    # Propose restock with one matchable item and one unmatched item (that only exists in Store B)
    batch = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/propose",
        json={"instruction_text": "Add 20 Wai Wai Chicken and 10 Galaxy Chocolate"},
        headers=headers_a,
    )
    assert batch.status_code == 201
    batch_data = batch.json()
    assert len(batch_data["lines"]) == 2

    matched_line = next(l for l in batch_data["lines"] if "Wai Wai" in l["raw_item_name"])
    unmatched_line = next(l for l in batch_data["lines"] if "Galaxy" in l["raw_item_name"])
    assert matched_line["matched_product_id"] == prod_a1["id"]
    assert matched_line["status"] == "pending"
    assert unmatched_line["matched_product_id"] is None
    assert unmatched_line["status"] == "unmatched"

    # Stock MUST NOT have changed before approval
    prods_before = client.get(f"/api/v1/stores/{store_a['id']}/products", headers=headers_a).json()
    assert next(p for p in prods_before if p["id"] == prod_a1["id"])["stock_qty"] == 10

    # Approving an unmatched line fails until resolved
    bad_approve = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/review",
        json={"decisions": [{"line_id": unmatched_line["id"], "action": "approve"}]},
        headers=headers_a,
    )
    assert bad_approve.status_code == 400

    # Resolve unmatched line to prod_a2 in Store A, then approve both
    resolved = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/lines/{unmatched_line['id']}/resolve",
        json={"product_id": prod_a2["id"]},
        headers=headers_a,
    )
    assert resolved.status_code == 200

    approved = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/review",
        json={
            "decisions": [
                {"line_id": matched_line["id"], "action": "approve"},
                {"line_id": unmatched_line["id"], "action": "reject"},
            ]
        },
        headers=headers_a,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "partially_approved"

    # Repeated approval call must be idempotent (stock stays 30, not 50!)
    client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/review",
        json={"decisions": [{"line_id": matched_line["id"], "action": "approve"}]},
        headers=headers_a,
    )

    prods_after = client.get(f"/api/v1/stores/{store_a['id']}/products", headers=headers_a).json()
    assert next(p for p in prods_after if p["id"] == prod_a1["id"])["stock_qty"] == 30
    assert next(p for p in prods_after if p["id"] == prod_a2["id"])["stock_qty"] == 5
