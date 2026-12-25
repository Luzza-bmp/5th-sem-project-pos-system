import csv
import io


def _setup_store_and_product(
    client,
    *,
    tax_rate: str = "13.00",
    is_tax_inclusive: bool = False,
    unit_price: str = "1000.00",
    cost_price: str = "600.00",
):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "taxowner@store.np", "full_name": "Tax Owner", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    store_res = client.post(
        "/api/v1/stores",
        json={"name": "Tax Mart"},
        headers=headers,
    )
    assert store_res.status_code == 201
    store_id = store_res.json()["id"]

    patch_res = client.patch(
        f"/api/v1/stores/{store_id}",
        json={"tax_rate": tax_rate, "is_tax_inclusive": is_tax_inclusive},
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert float(patch_res.json()["tax_rate"]) == float(tax_rate)
    assert patch_res.json()["is_tax_inclusive"] is is_tax_inclusive

    prod_res = client.post(
        f"/api/v1/stores/{store_id}/products",
        json={
            "name": "Coffee Beans",
            "sku": "CB-01",
            "unit_price": unit_price,
            "cost_price": cost_price,
            "stock_qty": 20,
        },
        headers=headers,
    )
    assert prod_res.status_code == 201
    return headers, store_id, prod_res.json()["id"]


def test_store_tax_settings_sync_in_auth_me_and_stores(client):
    headers, store_id, _ = _setup_store_and_product(client, tax_rate="13.00", is_tax_inclusive=True)

    stores_res = client.get("/api/v1/stores", headers=headers)
    assert stores_res.status_code == 200
    assert stores_res.json()[0]["is_tax_inclusive"] is True
    assert float(stores_res.json()[0]["tax_rate"]) == 13.0

    me_res = client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["stores"][0]["is_tax_inclusive"] is True
    assert float(me_res.json()["stores"][0]["tax_rate"]) == 13.0


def test_exclusive_tax_checkout_payment_and_reports(client):
    headers, store_id, product_id = _setup_store_and_product(
        client,
        tax_rate="13.00",
        is_tax_inclusive=False,
        unit_price="1000.00",
        cost_price="600.00",
    )

    inv_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "discount": "100.00",
            "order_type": "sale",
            "payment_method": "cash",
            "items": [{"product_id": product_id, "qty": 1}],
        },
        headers=headers,
    )
    assert inv_res.status_code == 201
    inv = inv_res.json()
    # (1000 - 100) * 13% = 117.00 -> total = 1017.00
    assert float(inv["subtotal"]) == 1000.00
    assert float(inv["discount"]) == 100.00
    assert float(inv["tax_rate"]) == 13.00
    assert float(inv["tax_amount"]) == 117.00
    assert inv["is_tax_inclusive"] is False
    assert float(inv["total"]) == 1017.00

    init_res = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": inv["id"], "provider": "cash"},
        headers=headers,
    )
    assert init_res.status_code == 201
    assert float(init_res.json()["amount"]) == 1017.00

    verify_res = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        json={
            "provider_ref": init_res.json()["provider_ref"],
            "paid_amount": "1017.00",
            "simulate_outcome": "success",
        },
        headers=headers,
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["invoice"]["status"] == "paid"

    # Snapshot immutability: changing store tax rate must not alter existing invoice
    client.patch(f"/api/v1/stores/{store_id}", json={"tax_rate": "5.00"}, headers=headers)
    fetched = client.get(f"/api/v1/stores/{store_id}/invoices/{inv['id']}", headers=headers).json()
    assert float(fetched["tax_rate"]) == 13.00
    assert float(fetched["tax_amount"]) == 117.00
    assert float(fetched["total"]) == 1017.00

    # Analytics excludes tax from gross_profit: net_sales_ex_tax = 900.00, cogs = 600.00 -> gross_profit = 300.00
    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers).json()
    assert analytics["kpis"]["total_sales"] == 1017.0
    assert analytics["kpis"]["total_tax"] == 117.0
    assert analytics["profit_breakdown"]["gross_sales"] == 1017.0
    assert analytics["profit_breakdown"]["total_tax"] == 117.0
    assert analytics["profit_breakdown"]["net_sales_ex_tax"] == 900.0
    assert analytics["profit_breakdown"]["cogs"] == 600.0
    assert analytics["profit_breakdown"]["gross_profit"] == 300.0

    # CSV export includes Tax Rate (%) and Tax Amount
    csv_res = client.get(f"/api/v1/stores/{store_id}/reports/export/csv?period=monthly", headers=headers)
    assert csv_res.status_code == 200
    rows = list(csv.reader(io.StringIO(csv_res.text)))
    assert rows[0] == [
        "Invoice Number",
        "Type",
        "Customer",
        "Status",
        "Payment Method",
        "Subtotal",
        "Discount",
        "Tax Rate (%)",
        "Tax Amount",
        "Total",
        "Created At",
    ]
    assert rows[1][7] == "13.00"
    assert rows[1][8] == "117.00"
    assert rows[1][9] == "1017.00"


def test_inclusive_tax_calculation_and_discount_recalculation(client):
    headers, store_id, product_id = _setup_store_and_product(
        client,
        tax_rate="13.00",
        is_tax_inclusive=True,
        unit_price="1130.00",
        cost_price="700.00",
    )

    inv_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "discount": "0.00",
            "order_type": "sale",
            "payment_method": "cash",
            "items": [{"product_id": product_id, "qty": 1}],
        },
        headers=headers,
    )
    assert inv_res.status_code == 201
    inv = inv_res.json()
    # 1130 / 1.13 = 1000.00 -> tax = 130.00, total = 1130.00
    assert float(inv["tax_rate"]) == 13.00
    assert float(inv["tax_amount"]) == 130.00
    assert inv["is_tax_inclusive"] is True
    assert float(inv["total"]) == 1130.00

    # Editing discount recalculates tax_amount and total using snapshotted tax_rate & is_tax_inclusive
    edit_res = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
        json={"discount": "113.00"},
        headers=headers,
    )
    assert edit_res.status_code == 200
    edited = edit_res.json()
    # 1130 - 113 = 1017.00; 1017 / 1.13 = 900.00 -> tax = 117.00, total = 1017.00
    assert float(edited["tax_amount"]) == 117.00
    assert float(edited["total"]) == 1017.00


def test_per_cart_tax_override_and_purchase_default(client):
    headers, store_id, product_id = _setup_store_and_product(
        client,
        tax_rate="13.00",
        is_tax_inclusive=False,
        unit_price="500.00",
        cost_price="300.00",
    )

    # Tax-exempt override (0%)
    exempt_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "tax_rate": "0.00",
            "order_type": "sale",
            "items": [{"product_id": product_id, "qty": 1}],
        },
        headers=headers,
    )
    assert exempt_res.status_code == 201
    assert float(exempt_res.json()["tax_rate"]) == 0.00
    assert float(exempt_res.json()["tax_amount"]) == 0.00
    assert float(exempt_res.json()["total"]) == 500.00

    # Custom 5% override
    custom_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "tax_rate": "5.00",
            "order_type": "sale",
            "items": [{"product_id": product_id, "qty": 1}],
        },
        headers=headers,
    )
    assert custom_res.status_code == 201
    assert float(custom_res.json()["tax_rate"]) == 5.00
    assert float(custom_res.json()["tax_amount"]) == 25.00
    assert float(custom_res.json()["total"]) == 525.00

    # Purchase defaults to 0% tax unless overridden
    purchase_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "order_type": "purchase",
            "items": [{"product_id": product_id, "qty": 2}],
        },
        headers=headers,
    )
    assert purchase_res.status_code == 201
    assert float(purchase_res.json()["tax_rate"]) == 0.00
    assert float(purchase_res.json()["tax_amount"]) == 0.00
    assert float(purchase_res.json()["total"]) == 600.00


def test_purchase_order_handles_none_cost_price(client, db_session):
    import uuid
    from app.models.product import Product

    headers, store_id, product_id = _setup_store_and_product(
        client,
        unit_price="250.00",
        cost_price="120.00",
    )
    prod = db_session.query(Product).filter(Product.id == uuid.UUID(product_id)).one()
    prod.cost_price = None
    db_session.commit()

    purchase_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "order_type": "purchase",
            "items": [{"product_id": product_id, "qty": 2}],
        },
        headers=headers,
    )
    assert purchase_res.status_code == 201
    assert float(purchase_res.json()["total"]) == 500.00

    list_res = client.get(f"/api/v1/stores/{store_id}/products", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()[0]["cost_price"] == "0.00"
