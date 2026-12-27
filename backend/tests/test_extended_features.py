def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_extended_pos_accounting_reports_and_operations_flow(client):
    # 1. Register + PIN Lock + Store Setup
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner2@pasaley.np", "full_name": "Owner Two", "password": "StrongPassword123"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = _auth_headers(token)

    pin_res = client.post(
        "/api/v1/auth/pin",
        headers=headers,
        json={"pin": "4321", "app_lock_enabled": True, "current_password": "StrongPassword123"},
    )
    assert pin_res.status_code == 200
    assert pin_res.json()["app_lock_enabled"] is True
    assert client.post("/api/v1/auth/pin/verify", headers=headers, json={"pin": "4321"}).status_code == 200
    assert client.post("/api/v1/auth/pin/verify", headers=headers, json={"pin": "0000"}).status_code == 401

    store_res = client.post(
        "/api/v1/stores",
        headers=headers,
        json={"name": "Himalaya Mart", "theme_color": "#1E88E5", "currency_code": "NPR"},
    )
    assert store_res.status_code == 201
    store_id = store_res.json()["id"]

    # 2. CSV Product Import + Stock Count Reconcile
    csv_res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={"csv_text": "name,sku,category,unit_type,unit_price,cost_price,mrp,stock_qty\nChiura 1kg,CH-1,Grains,pkt,120,90,130,20"},
    )
    assert csv_res.status_code == 200
    assert csv_res.json()["created"] == 1

    prods = client.get(f"/api/v1/stores/{store_id}/products", headers=headers).json()
    prod_id = prods[0]["id"]

    sc = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={"title": "Cycle Count", "items": [{"product_id": prod_id, "counted_qty": 18}]},
    )
    assert sc.status_code == 201
    reconcile = client.post(f"/api/v1/stores/{store_id}/products/stock-counts/{sc.json()['id']}/reconcile", headers=headers)
    assert reconcile.status_code == 200
    assert reconcile.json()["status"] == "reconciled"

    # 3. POS Custom Item + Cash Payment + Return
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "customer_name": "Ram",
            "order_type": "sale",
            "payment_method": "cash",
            "items": [{"product_id": prod_id, "qty": 2, "unit_price": "115.00"}],
            "custom_items": [{"name": "Carry Bag", "qty": 1, "unit_price": "10.00"}],
        },
    )
    assert inv.status_code == 201
    inv_id = inv.json()["id"]
    assert float(inv.json()["total"]) == 240.0

    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": inv_id, "provider": "cash"},
    ).json()
    ver = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"], "simulate_outcome": "success"},
    )
    assert ver.status_code == 200
    assert ver.json()["invoice"]["status"] == "paid"

    ret = client.post(
        f"/api/v1/stores/{store_id}/invoices/{inv_id}/return",
        headers=headers,
        json={"reason": "Customer changed mind"},
    )
    assert ret.status_code == 200
    assert ret.json()["status"] == "refunded"

    # 4. Parties + Accounting + Reports + AI + Search + Audit + Devices + Support
    party = client.post(
        f"/api/v1/stores/{store_id}/parties",
        headers=headers,
        json={"party_type": "supplier", "name": "CG Distributors", "payable_balance": 5000},
    )
    assert party.status_code == 201

    entry = client.post(
        f"/api/v1/stores/{store_id}/accounting/entries",
        headers=headers,
        json={"entry_type": "expense", "amount": 500, "description": "Electricity Bill"},
    )
    assert entry.status_code == 201

    stmt = client.get(f"/api/v1/stores/{store_id}/accounting/statement", headers=headers)
    assert stmt.status_code == 200
    assert stmt.json()["expenses"]["operating_expenses"] == 500.0

    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers)
    assert analytics.status_code == 200
    assert analytics.json()["kpis"]["returned_orders"] == 1

    csv_export = client.get(f"/api/v1/stores/{store_id}/reports/export/csv?period=monthly", headers=headers)
    assert csv_export.status_code == 200
    assert "Invoice Number" in csv_export.text

    ai_ask = client.post(f"/api/v1/stores/{store_id}/ai/ask", headers=headers, json={"question": "How is my stock?"})
    assert ai_ask.status_code == 200

    search = client.get(f"/api/v1/stores/{store_id}/search?q=Chiura", headers=headers)
    assert search.status_code == 200
    assert len(search.json()["products"]) == 1

    audit = client.get(f"/api/v1/stores/{store_id}/audit", headers=headers)
    assert audit.status_code == 200
    assert audit.json()["total"] >= 1

    dev = client.post(
        f"/api/v1/stores/{store_id}/devices",
        headers=headers,
        json={"device_name": "Counter 1", "device_type": "pos_terminal", "sync_mode": "lan"},
    )
    assert dev.status_code == 201
    assert client.post(f"/api/v1/stores/{store_id}/devices/{dev.json()['id']}/sync", headers=headers).status_code == 200


def test_accounting_entry_validates_category_kind_and_store_ownership(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "acct_owner@pasaley.np", "full_name": "Acct Owner", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_a = client.post("/api/v1/stores", headers=headers, json={"name": "Store A"}).json()["id"]
    store_b = client.post("/api/v1/stores", headers=headers, json={"name": "Store B"}).json()["id"]

    cats_a = client.get(f"/api/v1/stores/{store_a}/accounting/categories", headers=headers).json()
    expense_cat_a = next(c for c in cats_a if c["kind"] == "expense")
    cats_b = client.get(f"/api/v1/stores/{store_b}/accounting/categories", headers=headers).json()
    income_cat_b = next(c for c in cats_b if c["kind"] == "income")

    # Mismatched kind (expense category used on income entry) -> 422
    mismatch = client.post(
        f"/api/v1/stores/{store_a}/accounting/entries",
        headers=headers,
        json={
            "entry_type": "income",
            "category_id": expense_cat_a["id"],
            "amount": 100,
            "description": "Mismatched",
        },
    )
    assert mismatch.status_code == 422

    # Cross-store category_id -> 404
    cross_store = client.post(
        f"/api/v1/stores/{store_a}/accounting/entries",
        headers=headers,
        json={
            "entry_type": "income",
            "category_id": income_cat_b["id"],
            "amount": 100,
            "description": "Cross store",
        },
    )
    assert cross_store.status_code == 404


def test_accounting_read_only_cashier_does_not_seed_on_get(client, db_session):
    import uuid
    from app.models.accounting import CashAccount, LedgerCategory
    from app.models.member import StockMember

    owner_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "acct_ro_owner@pasaley.np", "full_name": "RO Owner", "password": "Password123!"},
    )
    owner_headers = _auth_headers(owner_reg.json()["access_token"])
    store_id = client.post("/api/v1/stores", headers=owner_headers, json={"name": "RO Store"}).json()["id"]
    store_uuid = uuid.UUID(store_id)

    # Simulate an unseeded legacy store
    db_session.query(CashAccount).filter(CashAccount.store_id == store_uuid).delete()
    db_session.query(LedgerCategory).filter(LedgerCategory.store_id == store_uuid).delete()
    db_session.commit()

    invite = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "acct_ro_cashier@pasaley.np", "role": "cashier"},
    ).json()
    cashier_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "acct_ro_cashier@pasaley.np", "full_name": "RO Cashier", "password": "Password123!"},
    )
    cashier_headers = _auth_headers(cashier_reg.json()["access_token"])
    client.post("/api/v1/stores/invites/accept", headers=cashier_headers, json={"token": invite["invite_token"]})

    member = db_session.query(StockMember).filter(StockMember.store_id == store_uuid, StockMember.role == "cashier").one()
    client.patch(
        f"/api/v1/stores/{store_id}/members/{member.id}",
        headers=owner_headers,
        json={"role": "cashier", "is_active": True, "custom_permissions": ["accounting:read"]},
    )

    cats = client.get(f"/api/v1/stores/{store_id}/accounting/categories", headers=cashier_headers)
    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=cashier_headers)
    assert cats.status_code == 200
    assert accounts.status_code == 200
    assert cats.json() == []
    assert accounts.json() == []
