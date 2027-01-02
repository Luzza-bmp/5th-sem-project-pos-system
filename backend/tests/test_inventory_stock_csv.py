import uuid
from decimal import Decimal
from sqlalchemy.exc import IntegrityError


def _register_and_create_store(client, email: str, store_name: str = "Test Mart"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Store Owner", "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post(
        "/api/v1/stores",
        json={"name": store_name, "theme_color": "#1E88E5", "currency_code": "NPR"},
        headers=headers,
    )
    assert store.status_code == 201
    return store.json()["id"], headers


def test_stock_counts_reject_missing_cross_store_and_archived_products(client, db_session):
    store_a, headers_a = _register_and_create_store(client, "sc-owner-a@pasaley.np", "Store A")
    store_b, headers_b = _register_and_create_store(client, "sc-owner-b@pasaley.np", "Store B")

    prod_a = client.post(
        f"/api/v1/stores/{store_a}/products",
        headers=headers_a,
        json={"name": "Active Item A", "unit_price": "50.00", "stock_qty": 10},
    ).json()
    prod_archived = client.post(
        f"/api/v1/stores/{store_a}/products",
        headers=headers_a,
        json={"name": "Archived Item A", "unit_price": "60.00", "stock_qty": 5},
    ).json()
    prod_b = client.post(
        f"/api/v1/stores/{store_b}/products",
        headers=headers_b,
        json={"name": "Store B Item", "unit_price": "70.00", "stock_qty": 8},
    ).json()

    # Nonexistent product_id -> 404
    res_missing = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts",
        headers=headers_a,
        json={"title": "Missing Check", "items": [{"product_id": str(uuid.uuid4()), "counted_qty": 3}]},
    )
    assert res_missing.status_code == 404

    # Cross-store product_id -> 404
    res_cross = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts",
        headers=headers_a,
        json={"title": "Cross Store Check", "items": [{"product_id": prod_b["id"], "counted_qty": 3}]},
    )
    assert res_cross.status_code == 404

    # Create a valid open count BEFORE archiving prod_archived, then archive it
    valid_sc = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts",
        headers=headers_a,
        json={
            "title": "Before Archive",
            "items": [
                {"product_id": prod_a["id"], "counted_qty": 12},
                {"product_id": prod_archived["id"], "counted_qty": 2},
            ],
        },
    )
    assert valid_sc.status_code == 201
    sc_id = valid_sc.json()["id"]

    assert client.delete(f"/api/v1/stores/{store_a}/products/{prod_archived['id']}", headers=headers_a).status_code == 200

    # Creating a new stock count with an archived product -> 409
    res_archived_create = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts",
        headers=headers_a,
        json={"title": "Archived Check", "items": [{"product_id": prod_archived["id"], "counted_qty": 2}]},
    )
    assert res_archived_create.status_code == 409
    assert "archived" in res_archived_create.json()["detail"].lower()

    # Reconciling a stock count containing an archived product -> 409, status stays open, stock_qty unchanged
    rec_archived = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts/{sc_id}/reconcile",
        headers=headers_a,
    )
    assert rec_archived.status_code == 409
    assert "archived" in rec_archived.json()["detail"].lower()

    counts = client.get(f"/api/v1/stores/{store_a}/products/stock-counts", headers=headers_a).json()
    sc_row = next(c for c in counts if c["id"] == sc_id)
    assert sc_row["status"] == "open"
    assert sc_row["reconciled_at"] is None

    prods_a = client.get(f"/api/v1/stores/{store_a}/products?include_inactive=true", headers=headers_a).json()
    assert next(p for p in prods_a if p["id"] == prod_a["id"])["stock_qty"] == 10
    assert next(p for p in prods_a if p["id"] == prod_archived["id"])["stock_qty"] == 5

    # Reconciling a stock count whose product was permanently deleted -> 409, status stays open
    temp_prod = client.post(
        f"/api/v1/stores/{store_a}/products",
        headers=headers_a,
        json={"name": "Ephemeral", "unit_price": "15.00", "stock_qty": 0},
    ).json()
    sc_del = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts",
        headers=headers_a,
        json={"title": "Before Delete", "items": [{"product_id": temp_prod["id"], "counted_qty": 4}]},
    ).json()
    # Permanent delete is blocked while product is referenced by an open stock count
    blocked_del = client.delete(
        f"/api/v1/stores/{store_a}/products/{temp_prod['id']}?permanent=true",
        headers=headers_a,
    )
    assert blocked_del.status_code == 409
    assert "open stock counts" in blocked_del.json()["detail"].lower()

    # Simulate product disappearing out-of-band; reconcile still returns 409 and keeps status open
    from app.models.product import Product

    db_session.query(Product).filter(Product.id == uuid.UUID(temp_prod["id"])).delete()
    db_session.commit()
    rec_deleted = client.post(
        f"/api/v1/stores/{store_a}/products/stock-counts/{sc_del['id']}/reconcile",
        headers=headers_a,
    )
    assert rec_deleted.status_code == 409
    counts_after = client.get(f"/api/v1/stores/{store_a}/products/stock-counts", headers=headers_a).json()
    assert next(c for c in counts_after if c["id"] == sc_del["id"])["status"] == "open"


def test_csv_import_case_insensitive_headers_and_partial_column_updates(client):
    store_id, headers = _register_and_create_store(client, "csv-partial@pasaley.np")

    # Case-insensitive uppercase headers create product with full fields
    create_csv = (
        "NAME,SKU,CATEGORY,UNIT_TYPE,UNIT_PRICE,COST_PRICE,MRP,STOCK_QTY\n"
        "Masala Tea,TEA-100,Beverages,pkt,120.00,85.00,140.00,25\n"
    )
    res1 = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": create_csv},
    )
    assert res1.status_code == 200
    assert res1.json() == {"created": 1, "updated": 0, "errors": []}

    # Partial update CSV (only name, sku, unit_price) preserves category, unit_type, cost_price, mrp, stock_qty
    partial_csv = "Name,SKU,Unit_Price\nMasala Tea Gold,TEA-100,135.00\n"
    res2 = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": partial_csv},
    )
    assert res2.status_code == 200
    assert res2.json() == {"created": 0, "updated": 1, "errors": []}

    # Blank cell in present column on update preserves existing value
    blank_col_csv = "name,sku,unit_price,cost_price,mrp,stock_qty\nMasala Tea Gold,TEA-100,138.00,,,\n"
    res3 = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": blank_col_csv},
    )
    assert res3.status_code == 200
    assert res3.json() == {"created": 0, "updated": 1, "errors": []}

    prods = client.get(f"/api/v1/stores/{store_id}/products", headers=headers).json()
    tea = next(p for p in prods if p["sku"] == "TEA-100")
    assert tea["name"] == "Masala Tea Gold"
    assert tea["category"] == "Beverages"
    assert tea["unit_type"] == "pkt"
    assert Decimal(str(tea["unit_price"])) == Decimal("138.00")
    assert Decimal(str(tea["cost_price"])) == Decimal("85.00")
    assert Decimal(str(tea["mrp"])) == Decimal("140.00")
    assert tea["stock_qty"] == 25

    # Only the initial opening restock movement exists (no spurious adjustment movement)
    movements = client.get(f"/api/v1/stores/{store_id}/products/movements", headers=headers).json()
    assert len(movements) == 1
    assert movements[0]["movement_type"] == "restock"

    # Duplicate normalized headers or conflicting alias headers -> 422
    dup_header_csv = "Name,name,unit_price\nDup,Dup2,10.00\n"
    res_dup = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": dup_header_csv},
    )
    assert res_dup.status_code == 422

    alias_conflict_csv = "name,unit_price,price\nConflict,10.00,12.00\n"
    res_alias = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": alias_conflict_csv},
    )
    assert res_alias.status_code == 422


def test_product_json_notes_limits_ilike_escaping_and_delete_fk_conflict(client, monkeypatch):
    store_id, headers = _register_and_create_store(client, "schema-harden@pasaley.np")

    # Invalid JSON rejected on create and update
    bad_variants = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Bad Variants", "unit_price": "10.00", "variants_json": "{not-json"},
    )
    assert bad_variants.status_code == 422

    bad_metadata = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Bad Meta", "unit_price": "10.00", "metadata_json": "Brand: CG"},
    )
    assert bad_metadata.status_code == 422

    # Oversized JSON (> 16,384 chars) rejected
    huge_json = '{"notes":"' + ("a" * 16_400) + '"}'
    oversized = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Huge Meta", "unit_price": "10.00", "metadata_json": huge_json},
    )
    assert oversized.status_code == 422

    # Valid JSON accepted & blank normalized to None; ILIKE wildcards escaped literally
    p_percent = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": "100% Pure Honey",
            "sku": "HNY_100",
            "unit_price": "500.00",
            "variants_json": '["250g", "500g"]',
            "metadata_json": '{"origin": "Nepal"}',
        },
    )
    assert p_percent.status_code == 201
    p_other = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "1000 Pure Water", "sku": "WTR-1000", "unit_price": "20.00"},
    )
    assert p_other.status_code == 201

    search_percent = client.get(f"/api/v1/stores/{store_id}/products?q=100%25", headers=headers).json()
    assert [p["name"] for p in search_percent] == ["100% Pure Honey"]

    search_underscore = client.get(f"/api/v1/stores/{store_id}/products?q=HNY_", headers=headers).json()
    assert [p["name"] for p in search_underscore] == ["100% Pure Honey"]

    # StockCountCreateRequest.notes > 1000 chars rejected
    long_notes = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={
            "title": "Long Notes",
            "notes": "x" * 1001,
            "items": [{"product_id": p_other.json()["id"], "counted_qty": 1}],
        },
    )
    assert long_notes.status_code == 422

    # Concurrent FK IntegrityError on permanent DELETE returns 409 Conflict instead of 500
    from sqlalchemy.orm import Session

    def _raise_fk_error(self):
        raise IntegrityError("DELETE FROM products", {}, Exception("FOREIGN KEY constraint failed"))

    monkeypatch.setattr(Session, "commit", _raise_fk_error)
    del_conflict = client.delete(
        f"/api/v1/stores/{store_id}/products/{p_other.json()['id']}?permanent=true",
        headers=headers,
    )
    assert del_conflict.status_code == 409


def test_csv_import_flush_integrity_error_returns_409(client, monkeypatch):
    store_id, headers = _register_and_create_store(client, "csv-flush-race@pasaley.np")
    from sqlalchemy.orm import Session

    orig_flush = Session.flush

    def _race_flush(self, objects=None):
        raise IntegrityError(
            "INSERT INTO products",
            {},
            Exception("UNIQUE constraint failed: products.store_id, products.sku"),
        )

    monkeypatch.setattr(Session, "flush", _race_flush)
    res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": "name,sku,unit_price\nRace Item,RACE-1,50.00\n"},
    )
    monkeypatch.setattr(Session, "flush", orig_flush)
    assert res.status_code == 409


def test_product_create_update_adjust_audit_logs_and_low_stock_notifications(client, db_session):
    from app.models.operations import AuditEvent, NotificationItem

    store_id, headers = _register_and_create_store(client, "prod-audit-notif@pasaley.np")
    store_uuid = uuid.UUID(store_id)

    create_res = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Audit Coffee", "sku": "AUD-1", "unit_price": "100.00", "stock_qty": 10, "low_stock_threshold": 5},
    )
    assert create_res.status_code == 201
    prod_id = create_res.json()["id"]

    patch_res = client.patch(
        f"/api/v1/stores/{store_id}/products/{prod_id}",
        headers=headers,
        json={"name": "Audit Coffee Gold"},
    )
    assert patch_res.status_code == 200

    # Positive adjustment -> audit logged, no low-stock notification
    pos_adj = client.post(
        f"/api/v1/stores/{store_id}/products/{prod_id}/adjust-stock",
        headers=headers,
        json={"delta_qty": 5, "note": "Restock batch"},
    )
    assert pos_adj.status_code == 200
    assert (
        db_session.query(NotificationItem)
        .filter(NotificationItem.store_id == store_uuid, NotificationItem.category == "stock")
        .count()
        == 0
    )

    # Negative adjustment below threshold -> audit logged + low-stock notification
    neg_adj = client.post(
        f"/api/v1/stores/{store_id}/products/{prod_id}/adjust-stock",
        headers=headers,
        json={"delta_qty": -12, "note": "Damaged units"},
    )
    assert neg_adj.status_code == 200
    assert neg_adj.json()["stock_qty"] == 3

    audits = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.store_id == store_uuid)
        .order_by(AuditEvent.created_at.asc())
        .all()
    )
    actions = [a.action for a in audits]
    assert "product.create" in actions
    assert "product.update" in actions
    assert "product.adjust_stock" in actions

    stock_notifs = (
        db_session.query(NotificationItem)
        .filter(NotificationItem.store_id == store_uuid, NotificationItem.category == "stock")
        .all()
    )
    assert len(stock_notifs) == 1
    assert "Audit Coffee Gold" in stock_notifs[0].message

    # CSV import <= 3 low-stock items -> individual alerts; > 3 -> single summary alert
    csv_small = "name,sku,unit_price,stock_qty\nLow A,LOW-A,10.00,2\nHealthy B,OK-B,10.00,20\n"
    assert client.post(f"/api/v1/stores/{store_id}/products/import-csv", headers=headers, json={"csv_text": csv_small}).status_code == 200
    notifs_after_small = (
        db_session.query(NotificationItem)
        .filter(NotificationItem.store_id == store_uuid, NotificationItem.category == "stock")
        .all()
    )
    assert len(notifs_after_small) == 2
    assert any("Low A" in n.message for n in notifs_after_small)

    csv_bulk = (
        "name,sku,unit_price,stock_qty\n"
        "Bulk 1,BLK-1,10.00,1\n"
        "Bulk 2,BLK-2,10.00,2\n"
        "Bulk 3,BLK-3,10.00,3\n"
        "Bulk 4,BLK-4,10.00,4\n"
    )
    assert client.post(f"/api/v1/stores/{store_id}/products/import-csv", headers=headers, json={"csv_text": csv_bulk}).status_code == 200
    notifs_after_bulk = (
        db_session.query(NotificationItem)
        .filter(NotificationItem.store_id == store_uuid, NotificationItem.category == "stock")
        .all()
    )
    assert len(notifs_after_bulk) == 3
    assert notifs_after_bulk[-1].title == "Low Stock Alert (CSV Import)"
