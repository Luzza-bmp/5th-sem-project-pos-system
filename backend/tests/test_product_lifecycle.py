import uuid

from app.models.restock_batch import RestockBatch
from app.models.restock_line import RestockLine
from app.models.user import User


def _register_and_token(client, email: str, name: str) -> str:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123!"},
    )
    assert res.status_code == 201
    return res.json()["access_token"]


def _setup_store_and_owner(client, email: str = "owner-prod@pasaley.np"):
    token = _register_and_token(client, email, "Store Owner")
    headers = {"Authorization": f"Bearer {token}"}
    store_res = client.post(
        "/api/v1/stores",
        json={"name": "Lifecycle Mart", "theme_color": "#1E88E5", "currency_code": "NPR"},
        headers=headers,
    )
    assert store_res.status_code == 201
    return store_res.json()["id"], headers


def test_archive_restore_and_permanent_delete_unused_product(client):
    store_id, headers = _setup_store_and_owner(client)

    create_res = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Test Tea", "sku": "TEA-001", "unit_price": "50.00", "stock_qty": 0},
    )
    assert create_res.status_code == 201
    product_id = create_res.json()["id"]

    # Archive (soft-delete)
    archive_res = client.delete(f"/api/v1/stores/{store_id}/products/{product_id}", headers=headers)
    assert archive_res.status_code == 200
    assert archive_res.json() == {"status": "archived", "product_id": product_id, "permanent": False}

    # Hidden from default list
    active_list = client.get(f"/api/v1/stores/{store_id}/products", headers=headers)
    assert active_list.status_code == 200
    assert all(p["id"] != product_id for p in active_list.json())

    # Visible when include_inactive=true
    all_list = client.get(f"/api/v1/stores/{store_id}/products?include_inactive=true", headers=headers)
    assert all_list.status_code == 200
    archived = next(p for p in all_list.json() if p["id"] == product_id)
    assert archived["is_active"] is False

    # Restore
    restore_res = client.post(f"/api/v1/stores/{store_id}/products/{product_id}/restore", headers=headers)
    assert restore_res.status_code == 200
    assert restore_res.json()["is_active"] is True

    active_after_restore = client.get(f"/api/v1/stores/{store_id}/products", headers=headers)
    assert any(p["id"] == product_id for p in active_after_restore.json())

    # Permanent delete on unreferenced product (stock_qty=0, no invoices/movements/restock lines)
    perm_res = client.delete(
        f"/api/v1/stores/{store_id}/products/{product_id}?permanent=true",
        headers=headers,
    )
    assert perm_res.status_code == 200
    assert perm_res.json() == {"status": "deleted", "product_id": product_id, "permanent": True}

    all_after_delete = client.get(f"/api/v1/stores/{store_id}/products?include_inactive=true", headers=headers)
    assert all(p["id"] != product_id for p in all_after_delete.json())


def test_permanent_delete_blocked_when_product_has_stock_movements_or_invoices(client):
    store_id, headers = _setup_store_and_owner(client, "owner-ref@pasaley.np")

    # Opening stock > 0 creates an initial StockMovement row
    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Stocked Sugar", "unit_price": "95.00", "stock_qty": 10},
    ).json()

    conflict_movement = client.delete(
        f"/api/v1/stores/{store_id}/products/{p1['id']}?permanent=true",
        headers=headers,
    )
    assert conflict_movement.status_code == 409
    assert "stock movements" in conflict_movement.json()["detail"]

    # Product still exists
    still_there = client.get(f"/api/v1/stores/{store_id}/products", headers=headers).json()
    assert any(p["id"] == p1["id"] for p in still_there)

    # Also test invoice item reference (and stock movement from sale)
    inv_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "customer_name": "Walk-in",
            "order_type": "sale",
            "payment_method": "cash",
            "items": [{"product_id": p1["id"], "qty": 1, "unit_price": "95.00"}],
        },
    )
    assert inv_res.status_code == 201

    conflict_both = client.delete(
        f"/api/v1/stores/{store_id}/products/{p1['id']}?permanent=true",
        headers=headers,
    )
    assert conflict_both.status_code == 409
    assert "sales/invoices" in conflict_both.json()["detail"]


def test_permanent_delete_blocked_when_product_referenced_by_restock_line(client, db_session):
    store_id, headers = _setup_store_and_owner(client, "owner-restock@pasaley.np")

    # Create product with stock_qty=0 so it has no StockMovement
    p = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Restock Salt", "unit_price": "30.00", "stock_qty": 0},
    ).json()

    user = db_session.query(User).filter(User.email == "owner-restock@pasaley.np").one()

    batch = RestockBatch(
        store_id=uuid.UUID(store_id),
        created_by=user.id,
        prompt="invoice.jpg",
        status="pending",
    )
    db_session.add(batch)
    db_session.flush()
    db_session.add(
        RestockLine(
            store_id=uuid.UUID(store_id),
            batch_id=batch.id,
            product_id=uuid.UUID(p["id"]),
            ai_product_name="Restock Salt",
            suggested_quantity=12,
            status="pending",
        )
    )
    db_session.commit()

    conflict_restock = client.delete(
        f"/api/v1/stores/{store_id}/products/{p['id']}?permanent=true",
        headers=headers,
    )
    assert conflict_restock.status_code == 409
    assert "restock lines" in conflict_restock.json()["detail"]


def test_cashier_cannot_delete_or_restore_product(client):
    store_id, owner_headers = _setup_store_and_owner(client, "owner-auth@pasaley.np")
    cashier_token = _register_and_token(client, "cashier-auth@pasaley.np", "Cashier")

    invite = client.post(
        f"/api/v1/stores/{store_id}/invites",
        json={"email": "cashier-auth@pasaley.np", "role": "cashier"},
        headers=owner_headers,
    )
    assert invite.status_code == 201
    accept = client.post(
        "/api/v1/stores/invites/accept",
        json={"token": invite.json()["invite_token"]},
        headers={"Authorization": f"Bearer {cashier_token}"},
    )
    assert accept.status_code == 200
    cashier_headers = {"Authorization": f"Bearer {cashier_token}"}

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=owner_headers,
        json={"name": "Protected Item", "unit_price": "40.00", "stock_qty": 0},
    ).json()

    assert client.delete(f"/api/v1/stores/{store_id}/products/{prod['id']}", headers=cashier_headers).status_code == 403
    assert client.post(f"/api/v1/stores/{store_id}/products/{prod['id']}/restore", headers=cashier_headers).status_code == 403


def test_adjust_stock_blocked_on_archived_product(client):
    store_id, headers = _setup_store_and_owner(client, "owner-archived-adj@pasaley.np")

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Archived Coffee", "unit_price": "150.00", "stock_qty": 10},
    ).json()

    arch_res = client.delete(f"/api/v1/stores/{store_id}/products/{prod['id']}", headers=headers)
    assert arch_res.status_code == 200

    # adjust-stock on archived product returns 409 and leaves stock_qty unchanged
    adj_res = client.post(
        f"/api/v1/stores/{store_id}/products/{prod['id']}/adjust-stock",
        headers=headers,
        json={"delta_qty": 5, "note": "Should be blocked"},
    )
    assert adj_res.status_code == 409
    assert "archived" in adj_res.json()["detail"].lower()

    all_list = client.get(f"/api/v1/stores/{store_id}/products?include_inactive=true", headers=headers).json()
    archived_item = next(p for p in all_list if p["id"] == prod["id"])
    assert archived_item["stock_qty"] == 10

    # After restore, adjust-stock succeeds
    assert client.post(f"/api/v1/stores/{store_id}/products/{prod['id']}/restore", headers=headers).status_code == 200
    ok_adj = client.post(
        f"/api/v1/stores/{store_id}/products/{prod['id']}/adjust-stock",
        headers=headers,
        json={"delta_qty": 5, "note": "Restored restock"},
    )
    assert ok_adj.status_code == 200
    assert ok_adj.json()["stock_qty"] == 15


def test_list_products_pagination_and_stock_count_duplicate_rejected(client):
    store_id, headers = _setup_store_and_owner(client, "owner-page@pasaley.np")

    created_ids = []
    for name in ("Alpha", "Bravo", "Charlie", "Delta"):
        res = client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": name, "unit_price": "10.00", "stock_qty": 5},
        )
        assert res.status_code == 201
        created_ids.append(res.json()["id"])

    page1 = client.get(f"/api/v1/stores/{store_id}/products?limit=2&offset=0", headers=headers)
    page2 = client.get(f"/api/v1/stores/{store_id}/products?limit=2&offset=2", headers=headers)
    assert page1.status_code == 200
    assert page2.status_code == 200
    assert [p["name"] for p in page1.json()] == ["Alpha", "Bravo"]
    assert [p["name"] for p in page2.json()] == ["Charlie", "Delta"]

    # Out-of-bounds pagination params -> 422
    assert client.get(f"/api/v1/stores/{store_id}/products?limit=0", headers=headers).status_code == 422
    assert client.get(f"/api/v1/stores/{store_id}/products?limit=501", headers=headers).status_code == 422
    assert client.get(f"/api/v1/stores/{store_id}/products?offset=-1", headers=headers).status_code == 422

    # Duplicate product_id at POST /stock-counts creation -> 422
    dup_sc = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={
            "title": "Duplicate Check",
            "items": [
                {"product_id": created_ids[0], "counted_qty": 4},
                {"product_id": created_ids[0], "counted_qty": 6},
            ],
        },
    )
    assert dup_sc.status_code == 422

    # Whitespace-only stock count title -> 422
    blank_sc = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={"title": "   ", "items": [{"product_id": created_ids[0], "counted_qty": 4}]},
    )
    assert blank_sc.status_code == 422

    # adjust-stock exceeding PG_INT32_MAX -> 409
    overflow_adj = client.post(
        f"/api/v1/stores/{store_id}/products/{created_ids[0]}/adjust-stock",
        headers=headers,
        json={"delta_qty": 2_147_483_645, "note": "Overflow test"},
    )
    assert overflow_adj.status_code == 409
    assert "maximum" in overflow_adj.json()["detail"].lower()
