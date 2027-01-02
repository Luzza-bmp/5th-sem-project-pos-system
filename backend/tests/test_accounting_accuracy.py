import uuid
from datetime import datetime, timezone


def test_accounting_statement_excludes_collected_tax_and_exposes_tax_collected(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "stmt_tax@pasaley.np", "full_name": "Stmt Tax", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Tax Stmt Mart"}).json()["id"]

    # Configure 13% exclusive tax
    assert client.patch(
        f"/api/v1/stores/{store_id}",
        headers=headers,
        json={"tax_rate": "13.00", "is_tax_inclusive": False},
    ).status_code == 200

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Tea", "unit_price": "1000.00", "cost_price": "600.00", "stock_qty": 10},
    ).json()

    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": prod["id"], "qty": 1}]},
    ).json()
    assert float(inv["tax_amount"]) == 130.0
    assert float(inv["total"]) == 1130.0

    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": inv["id"], "provider": "cash"},
    ).json()
    ver = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"]},
    )
    assert ver.status_code == 200

    # Add manual income 50.00 and expense 200.00
    assert client.post(
        f"/api/v1/stores/{store_id}/accounting/entries",
        headers=headers,
        json={"entry_type": "income", "amount": "50.00", "description": "Delivery fee"},
    ).status_code == 201
    assert client.post(
        f"/api/v1/stores/{store_id}/accounting/entries",
        headers=headers,
        json={"entry_type": "expense", "amount": "200.00", "description": "Rent"},
    ).status_code == 201

    stmt = client.get(f"/api/v1/stores/{store_id}/accounting/statement", headers=headers).json()
    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers).json()
    assert stmt["income"]["gross_pos_sales"] == 1130.0
    assert stmt["income"]["tax_collected"] == 130.0
    assert stmt["income"]["pos_sales"] == 1000.0
    assert stmt["income"]["other_income"] == 50.0
    assert stmt["income"]["total_income"] == 1050.0
    assert stmt["cogs"] == 600.0
    assert stmt["gross_profit"] == 400.0
    assert stmt["expenses"]["cogs"] == 600.0
    assert stmt["expenses"]["operating_expenses"] == 200.0
    assert stmt["expenses"]["total_expenses"] == 800.0
    assert stmt["net_profit"] == 250.0
    assert stmt["net_profit"] == analytics["profit_breakdown"]["net_profit"]


def test_single_default_cash_account_per_store_and_audit_entity_ids(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "acct_audit@pasaley.np", "full_name": "Acct Audit", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Audit Mart"}).json()["id"]

    # Default seeded account exists
    accounts_before = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert len([a for a in accounts_before if a["is_default"]]) == 1

    # Create a new default bank account -> must unset previous default
    acc_res = client.post(
        f"/api/v1/stores/{store_id}/accounting/accounts",
        headers=headers,
        json={"name": "Nabil Bank", "account_type": "bank", "balance": "5000.00", "is_default": True},
    )
    assert acc_res.status_code == 201
    new_acc_id = acc_res.json()["id"]
    assert acc_res.json()["is_default"] is True

    accounts_after = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    defaults = [a for a in accounts_after if a["is_default"]]
    assert len(defaults) == 1
    assert defaults[0]["id"] == new_acc_id

    cat_res = client.post(
        f"/api/v1/stores/{store_id}/accounting/categories",
        headers=headers,
        json={"name": "Marketing", "kind": "expense"},
    )
    assert cat_res.status_code == 201
    cat_id = cat_res.json()["id"]

    ent_res = client.post(
        f"/api/v1/stores/{store_id}/accounting/entries",
        headers=headers,
        json={
            "entry_type": "expense",
            "category_id": cat_id,
            "cash_account_id": new_acc_id,
            "amount": "150.00",
            "description": "Flyers",
        },
    )
    assert ent_res.status_code == 201
    ent_id = ent_res.json()["id"]

    audit_events = client.get(f"/api/v1/stores/{store_id}/audit", headers=headers).json()["items"]
    by_action = {ev["action"]: ev for ev in audit_events}
    assert by_action["accounting.account_created"]["entity_id"] == new_acc_id
    assert by_action["accounting.category_created"]["entity_id"] == cat_id
    assert by_action["accounting.expense"]["entity_id"] == ent_id


def test_list_entries_uses_id_tie_breaker_for_identical_timestamps(client, db_session):
    from app.models.accounting import FinancialEntry

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "order_tie@pasaley.np", "full_name": "Order Tie", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Tie Mart"}).json()["id"]

    fixed_dt = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    id_low = uuid.UUID("00000000-0000-0000-0000-000000000001")
    id_high = uuid.UUID("00000000-0000-0000-0000-000000000002")

    db_session.add_all([
        FinancialEntry(
            id=id_low,
            store_id=uuid.UUID(store_id),
            entry_type="expense",
            amount="10.00",
            description="Low ID",
            entry_date=fixed_dt,
        ),
        FinancialEntry(
            id=id_high,
            store_id=uuid.UUID(store_id),
            entry_type="expense",
            amount="20.00",
            description="High ID",
            entry_date=fixed_dt,
        ),
    ])
    db_session.commit()

    entries = client.get(f"/api/v1/stores/{store_id}/accounting/entries", headers=headers).json()
    assert [e["id"] for e in entries[:2]] == [str(id_high), str(id_low)]


def test_pos_cash_sync_void_refund_khalti_and_purchase_tax(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cash_sync@pasaley.np", "full_name": "Cash Sync", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Cash Sync Mart"}).json()["id"]

    # Default cash drawer starts at 0.00
    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert float(accounts[0]["balance"]) == 0.0

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Sugar", "unit_price": "1200.00", "cost_price": "1116.00", "stock_qty": 10},
    ).json()

    # 1. Cash sale of 1200.00 -> Main Cash Drawer +1200.00
    sale_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": prod["id"], "qty": 1}]},
    ).json()
    sale_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": sale_inv["id"], "provider": "cash"},
    ).json()
    assert client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": sale_pay["provider_ref"], "paid_amount": sale_pay["amount"]},
    ).status_code == 200

    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert float(accounts[0]["balance"]) == 1200.0

    # 2. Manual expense of 100.00 on Main Cash Drawer -> 1100.00
    assert client.post(
        f"/api/v1/stores/{store_id}/accounting/entries",
        headers=headers,
        json={
            "entry_type": "expense",
            "cash_account_id": accounts[0]["id"],
            "amount": "100.00",
            "description": "Bags",
        },
    ).status_code == 201

    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert float(accounts[0]["balance"]) == 1100.0

    # 3. BUG-14 parity check: 1200 sale, 1116 COGS, 100 expense -> net_profit == -16.00 on BOTH endpoints
    stmt = client.get(f"/api/v1/stores/{store_id}/accounting/statement", headers=headers).json()
    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers).json()
    assert stmt["net_profit"] == -16.0
    assert analytics["profit_breakdown"]["net_profit"] == -16.0

    # 4. Khalti sale must NOT modify Main Cash Drawer
    khalti_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"order_type": "sale", "payment_method": "khalti", "items": [{"product_id": prod["id"], "qty": 1}]},
    ).json()
    khalti_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": khalti_inv["id"], "provider": "khalti_test"},
    ).json()
    assert client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": khalti_pay["provider_ref"], "paid_amount": khalti_pay["amount"]},
    ).status_code == 200
    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert float(accounts[0]["balance"]) == 1100.0

    # 5. Return the Khalti sale -> Cash Drawer stays 1100.00; return the Cash sale -> Cash Drawer drops by 1200.00 to -100.00
    assert client.post(
        f"/api/v1/stores/{store_id}/invoices/{khalti_inv['id']}/return",
        headers=headers,
        json={"reason": "Customer changed mind"},
    ).status_code == 200
    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert float(accounts[0]["balance"]) == 1100.0

    assert client.post(
        f"/api/v1/stores/{store_id}/invoices/{sale_inv['id']}/return",
        headers=headers,
        json={"reason": "Damaged bag"},
    ).status_code == 200
    accounts = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert float(accounts[0]["balance"]) == -100.0

    # 6. Purchase with 13% tax override -> purchase tax separated from ex-tax purchases
    pur_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "order_type": "purchase",
            "payment_method": "cash",
            "tax_rate": "13.00",
            "items": [{"product_id": prod["id"], "qty": 1, "unit_price": "100.00"}],
        },
    ).json()
    pur_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": pur_inv["id"], "provider": "cash"},
    ).json()
    assert client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pur_pay["provider_ref"], "paid_amount": pur_pay["amount"]},
    ).status_code == 200
    stmt_after_pur = client.get(f"/api/v1/stores/{store_id}/accounting/statement", headers=headers).json()
    assert stmt_after_pur["expenses"]["pos_purchases"] == 100.0
    assert stmt_after_pur["expenses"]["pos_purchases_gross"] == 113.0
    assert stmt_after_pur["expenses"]["purchase_tax_paid"] == 13.0


def test_entries_pagination_joined_names_and_category_conflict(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "entries_pg@pasaley.np", "full_name": "Entries PG", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Entries Mart"}).json()["id"]

    cats = client.get(f"/api/v1/stores/{store_id}/accounting/categories?kind=expense", headers=headers).json()
    accs = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    cat_id, cat_name = cats[0]["id"], cats[0]["name"]
    acc_id, acc_name = accs[0]["id"], accs[0]["name"]

    for idx in range(3):
        res = client.post(
            f"/api/v1/stores/{store_id}/accounting/entries",
            headers=headers,
            json={
                "entry_type": "expense",
                "category_id": cat_id,
                "cash_account_id": acc_id,
                "amount": "10.00",
                "description": f"Item {idx}",
            },
        )
        assert res.status_code == 201
        assert res.json()["category_name"] == cat_name
        assert res.json()["cash_account_name"] == acc_name

    page1 = client.get(f"/api/v1/stores/{store_id}/accounting/entries?limit=2&offset=0", headers=headers).json()
    page2 = client.get(f"/api/v1/stores/{store_id}/accounting/entries?limit=2&offset=2", headers=headers).json()
    assert len(page1) == 2
    assert len(page2) == 1
    assert page1[0]["category_name"] == cat_name
    assert page1[0]["cash_account_name"] == acc_name

    dup_cat = client.post(
        f"/api/v1/stores/{store_id}/accounting/categories",
        headers=headers,
        json={"name": cat_name, "kind": "expense"},
    )
    assert dup_cat.status_code == 409
    assert "already exists" in dup_cat.json()["detail"]
