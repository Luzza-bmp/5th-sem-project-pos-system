import json
import uuid

from app.models.stock_count import StockCount


def _register_and_token(client, email: str, name: str) -> str:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123!"},
    )
    assert res.status_code == 201
    return res.json()["access_token"]


def _setup_store_and_owner(client, email: str = "owner-movements@pasaley.np", name: str = "Movement Owner"):
    token = _register_and_token(client, email, name)
    headers = {"Authorization": f"Bearer {token}"}
    store_res = client.post(
        "/api/v1/stores",
        json={"name": "Ledger Mart", "theme_color": "#1E88E5", "currency_code": "NPR"},
        headers=headers,
    )
    assert store_res.status_code == 201
    return store_res.json()["id"], headers


def test_list_stock_movements_enriches_names_and_serializes_uuid_references(client):
    store_id, headers = _setup_store_and_owner(client)

    # 1. Opening stock creates a "restock" movement with UUID reference_id
    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Jasmine Tea", "unit_price": "120.00", "stock_qty": 10},
    ).json()

    # 2. Manual adjustment creates an "adjustment" movement
    adj_res = client.post(
        f"/api/v1/stores/{store_id}/products/{p1['id']}/adjust-stock",
        headers=headers,
        json={"delta_qty": 5, "note": "Restocked shelf"},
    )
    assert adj_res.status_code == 200

    # 3. Stock count reconciliation creates an "adjustment" movement
    sc_res = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={"title": "Cycle Count", "items": [{"product_id": p1["id"], "counted_qty": 12}]},
    )
    assert sc_res.status_code == 201
    rec_res = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts/{sc_res.json()['id']}/reconcile",
        headers=headers,
    )
    assert rec_res.status_code == 200

    res = client.get(f"/api/v1/stores/{store_id}/products/movements", headers=headers)
    assert res.status_code == 200
    rows = res.json()
    assert len(rows) == 3

    # All 3 movements may share the same second-resolution timestamp in SQLite
    by_ref = {r["reference_type"]: r for r in rows}
    assert set(by_ref.keys()) == {"stock_count", "manual_adjustment", "initial_stock"}

    sc_row = by_ref["stock_count"]
    assert sc_row["delta_qty"] == -3
    assert sc_row["balance_after"] == 12
    assert sc_row["movement_type"] == "adjustment"
    assert sc_row["reference_id"] == sc_res.json()["id"]
    assert sc_row["product_name"] == "Jasmine Tea"
    assert sc_row["actor_name"] == "Movement Owner"
    assert "Physical count: Cycle Count" in sc_row["note"]

    adj_row = by_ref["manual_adjustment"]
    assert adj_row["delta_qty"] == 5
    assert adj_row["balance_after"] == 15
    assert adj_row["movement_type"] == "adjustment"
    assert adj_row["note"] == "Restocked shelf"
    assert adj_row["product_name"] == "Jasmine Tea"

    init_row = by_ref["initial_stock"]
    assert init_row["delta_qty"] == 10
    assert init_row["balance_after"] == 10
    assert init_row["movement_type"] == "restock"
    assert init_row["product_name"] == "Jasmine Tea"


def test_list_stock_movements_filters_and_pagination(client):
    store_id, headers = _setup_store_and_owner(client, email="owner-filter@pasaley.np", name="Filter Owner")

    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Coffee Beans", "unit_price": "450.00", "stock_qty": 20},
    ).json()
    p2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Oat Milk", "unit_price": "280.00", "stock_qty": 15},
    ).json()

    client.post(
        f"/api/v1/stores/{store_id}/products/{p1['id']}/adjust-stock",
        headers=headers,
        json={"delta_qty": -2, "note": "Damaged bag"},
    )

    # Filter by product_id
    by_p1 = client.get(f"/api/v1/stores/{store_id}/products/movements?product_id={p1['id']}", headers=headers)
    assert by_p1.status_code == 200
    assert len(by_p1.json()) == 2
    assert all(r["product_id"] == p1["id"] for r in by_p1.json())

    # Filter by movement_type
    by_adj = client.get(f"/api/v1/stores/{store_id}/products/movements?movement_type=adjustment", headers=headers)
    assert by_adj.status_code == 200
    assert len(by_adj.json()) == 1
    assert by_adj.json()[0]["product_id"] == p1["id"]

    # Combined filter: p2 + adjustment -> empty
    combined_empty = client.get(
        f"/api/v1/stores/{store_id}/products/movements?product_id={p2['id']}&movement_type=adjustment",
        headers=headers,
    )
    assert combined_empty.status_code == 200
    assert combined_empty.json() == []

    # Invalid movement_type -> 422
    invalid = client.get(f"/api/v1/stores/{store_id}/products/movements?movement_type=invalid_type", headers=headers)
    assert invalid.status_code == 422

    # Pagination: 3 total rows, limit=2 offset=0 and limit=2 offset=2
    page1 = client.get(f"/api/v1/stores/{store_id}/products/movements?limit=2&offset=0", headers=headers).json()
    page2 = client.get(f"/api/v1/stores/{store_id}/products/movements?limit=2&offset=2", headers=headers).json()
    assert len(page1) == 2
    assert len(page2) == 1
    assert {r["id"] for r in page1}.isdisjoint({r["id"] for r in page2})


def test_list_stock_movements_archived_product_keeps_name_and_store_isolation(client):
    store1_id, headers1 = _setup_store_and_owner(client, email="owner-s1@pasaley.np", name="Store One")
    store2_id, headers2 = _setup_store_and_owner(client, email="owner-s2@pasaley.np", name="Store Two")

    p1 = client.post(
        f"/api/v1/stores/{store1_id}/products",
        headers=headers1,
        json={"name": "Archived Spice", "unit_price": "80.00", "stock_qty": 8},
    ).json()

    arch_res = client.delete(f"/api/v1/stores/{store1_id}/products/{p1['id']}", headers=headers1)
    assert arch_res.status_code == 200

    res1 = client.get(f"/api/v1/stores/{store1_id}/products/movements", headers=headers1)
    assert res1.status_code == 200
    assert len(res1.json()) == 1
    assert res1.json()[0]["product_name"] == "Archived Spice"

    # Store 2 cannot see Store 1's movements and Store 2's own list is empty
    res2 = client.get(f"/api/v1/stores/{store2_id}/products/movements", headers=headers2)
    assert res2.status_code == 200
    assert res2.json() == []

    forbidden = client.get(f"/api/v1/stores/{store1_id}/products/movements", headers=headers2)
    assert forbidden.status_code == 403


def test_atomic_adjust_stock_and_idempotent_reconcile_stock_count(client, db_session):
    store_id, headers = _setup_store_and_owner(client, email="owner-atomic@pasaley.np", name="Atomic Owner")

    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Matcha Tin", "unit_price": "300.00", "stock_qty": 4},
    ).json()

    # Over-deduction is rejected with 409 and leaves stock unchanged
    neg_res = client.post(
        f"/api/v1/stores/{store_id}/products/{p1['id']}/adjust-stock",
        headers=headers,
        json={"delta_qty": -5, "note": "Too much deduction"},
    )
    assert neg_res.status_code == 409
    prods = client.get(f"/api/v1/stores/{store_id}/products", headers=headers).json()
    assert prods[0]["stock_qty"] == 4

    # Valid adjustment updates stock and records accurate balance_after
    ok_res = client.post(
        f"/api/v1/stores/{store_id}/products/{p1['id']}/adjust-stock",
        headers=headers,
        json={"delta_qty": -2, "note": "Damaged tins"},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["stock_qty"] == 2

    # Stock count reconciliation is idempotent on repeat calls
    sc = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={"title": "Weekly Audit", "items": [{"product_id": p1["id"], "counted_qty": 7}]},
    ).json()

    r1 = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts/{sc['id']}/reconcile",
        headers=headers,
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "reconciled"

    r2 = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts/{sc['id']}/reconcile",
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "reconciled"

    movements = client.get(f"/api/v1/stores/{store_id}/products/movements", headers=headers).json()
    sc_movements = [m for m in movements if m["reference_type"] == "stock_count"]
    assert len(sc_movements) == 1
    assert sc_movements[0]["delta_qty"] == 5
    assert sc_movements[0]["balance_after"] == 7

    # Missing product_id on adjust-stock returns 404
    missing_res = client.post(
        f"/api/v1/stores/{store_id}/products/00000000-0000-0000-0000-000000000000/adjust-stock",
        headers=headers,
        json={"delta_qty": 1, "note": "Missing product"},
    )
    assert missing_res.status_code == 404

    # Duplicate product_id in stock count is rejected at creation with 422
    dup_create = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={
            "title": "Dup Audit",
            "items": [
                {"product_id": p1["id"], "counted_qty": 8},
                {"product_id": p1["id"], "counted_qty": 9},
            ],
        },
    )
    assert dup_create.status_code == 422

    # Defense-in-depth: legacy DB StockCount with duplicate product_id fails reconcile with 400 and rolls back status
    legacy_dup_sc = StockCount(
        store_id=uuid.UUID(store_id),
        title="Legacy Dup Audit",
        items_json=json.dumps([
            {"product_id": p1["id"], "product_name": "Matcha Tin", "system_qty": 7, "counted_qty": 8, "variance": 1},
            {"product_id": p1["id"], "product_name": "Matcha Tin", "system_qty": 7, "counted_qty": 9, "variance": 2},
        ]),
    )
    db_session.add(legacy_dup_sc)
    db_session.commit()
    db_session.refresh(legacy_dup_sc)

    dup_rec = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts/{legacy_dup_sc.id}/reconcile",
        headers=headers,
    )
    assert dup_rec.status_code == 400
    db_session.refresh(legacy_dup_sc)
    assert legacy_dup_sc.status == "open"
