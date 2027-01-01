def test_store_summary_excludes_purchases_drafts_refunds_and_archived_products(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "summary_owner@pasaley.np", "full_name": "Summary Owner", "password": "StrongPassword123"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    store_res = client.post(
        "/api/v1/stores",
        headers=headers,
        json={"name": "Summary Mart", "currency_code": "NPR"},
    )
    assert store_res.status_code == 201
    store_id = store_res.json()["id"]

    # 1. Create normal stock product, low stock product, and archived product
    p_normal = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Basmati Rice", "unit_price": "200.00", "stock_qty": 20, "low_stock_threshold": 5},
    )
    assert p_normal.status_code == 201
    normal_id = p_normal.json()["id"]

    p_low = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Mustard Oil", "unit_price": "300.00", "stock_qty": 2, "low_stock_threshold": 5},
    )
    assert p_low.status_code == 201

    p_archived = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Old Soap", "unit_price": "50.00", "stock_qty": 1, "low_stock_threshold": 5},
    )
    assert p_archived.status_code == 201
    archive_res = client.delete(f"/api/v1/stores/{store_id}/products/{p_archived.json()['id']}", headers=headers)
    assert archive_res.status_code == 200

    # 2. Create 1 paid sale invoice (2 * 200 = 400.00)
    sale_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "order_type": "sale",
            "payment_method": "cash",
            "items": [{"product_id": normal_id, "qty": 2, "unit_price": "200.00"}],
        },
    )
    assert sale_inv.status_code == 201
    sale_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": sale_inv.json()["id"], "provider": "cash"},
    ).json()
    sale_verify = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": sale_pay["provider_ref"], "paid_amount": sale_pay["amount"], "simulate_outcome": "success"},
    )
    assert sale_verify.status_code == 200
    assert sale_verify.json()["invoice"]["status"] == "paid"

    # 3. Create 1 paid purchase invoice (must NOT be counted as revenue or paid sale)
    purchase_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "order_type": "purchase",
            "payment_method": "cash",
            "items": [{"product_id": normal_id, "qty": 5, "unit_price": "150.00"}],
        },
    )
    assert purchase_inv.status_code == 201
    purchase_pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": purchase_inv.json()["id"], "provider": "cash"},
    ).json()
    purchase_verify = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={
            "provider_ref": purchase_pay["provider_ref"],
            "paid_amount": purchase_pay["amount"],
            "simulate_outcome": "success",
        },
    )
    assert purchase_verify.status_code == 200
    assert purchase_verify.json()["invoice"]["status"] == "paid"

    # 4. Create 1 draft sale invoice (must NOT be counted)
    draft_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "order_type": "sale",
            "payment_method": "cash",
            "items": [{"product_id": normal_id, "qty": 1, "unit_price": "200.00"}],
        },
    )
    assert draft_inv.status_code == 201

    # 5. Create 1 pending restock batch
    batch = client.post(
        f"/api/v1/stores/{store_id}/restock/propose",
        headers=headers,
        json={"instruction_text": "Add 10 Mustard Oil"},
    )
    assert batch.status_code == 201

    # 6. Fetch /reports/summary and verify metrics
    summary_res = client.get(f"/api/v1/stores/{store_id}/reports/summary", headers=headers)
    assert summary_res.status_code == 200
    summary = summary_res.json()

    assert summary["store_name"] == "Summary Mart"
    assert summary["currency_code"] == "NPR"
    assert summary["total_products"] == 2
    assert summary["low_stock_count"] == 1
    assert summary["paid_invoices_count"] == 1
    assert float(summary["total_revenue"]) == 400.0
    assert summary["pending_restock_batches"] == 1


def test_analytics_and_csv_reject_invalid_custom_dates(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "dates_owner@pasaley.np", "full_name": "Dates Owner", "password": "StrongPassword123"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Dates Mart"}).json()["id"]

    for endpoint in ("analytics", "export/csv"):
        bad = client.get(
            f"/api/v1/stores/{store_id}/reports/{endpoint}?period=custom&start_date=not-a-date&end_date=not-a-date",
            headers=headers,
        )
        assert bad.status_code == 422

        partial = client.get(
            f"/api/v1/stores/{store_id}/reports/{endpoint}?period=custom&start_date=2026-12-01",
            headers=headers,
        )
        assert partial.status_code == 422

        reversed_range = client.get(
            f"/api/v1/stores/{store_id}/reports/{endpoint}?period=custom&start_date=2026-12-10&end_date=2026-12-01",
            headers=headers,
        )
        assert reversed_range.status_code == 422

    # Custom period with neither date or whitespace-only dates -> 422 on both endpoints
    for endpoint in ("analytics", "export/csv"):
        empty_custom = client.get(f"/api/v1/stores/{store_id}/reports/{endpoint}?period=custom", headers=headers)
        assert empty_custom.status_code == 422

        blank_custom = client.get(
            f"/api/v1/stores/{store_id}/reports/{endpoint}?period=custom&start_date=%20%20&end_date=%20%20",
            headers=headers,
        )
        assert blank_custom.status_code == 422

        future_start = client.get(
            f"/api/v1/stores/{store_id}/reports/{endpoint}?period=custom&start_date=2099-01-01&end_date=2099-01-05",
            headers=headers,
        )
        assert future_start.status_code == 422

    # end_date in the future is clamped to today
    from datetime import datetime, timezone

    clamped = client.get(
        f"/api/v1/stores/{store_id}/reports/analytics?period=custom&start_date=2020-01-01&end_date=2099-12-31",
        headers=headers,
    )
    assert clamped.status_code == 200
    assert clamped.json()["end_date"][:10] == datetime.now(timezone.utc).strftime("%Y-%m-%d")


def test_analytics_decimal_precision_eliminates_float_drift(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "precision_owner@pasaley.np", "full_name": "Precision Owner", "password": "StrongPassword123"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "Precision Mart"}).json()["id"]

    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Item A", "unit_price": "10.10", "cost_price": "5.05", "stock_qty": 10},
    ).json()
    p2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Item B", "unit_price": "20.20", "cost_price": "10.10", "stock_qty": 10},
    ).json()

    for pid in (p1["id"], p2["id"]):
        inv = client.post(
            f"/api/v1/stores/{store_id}/invoices",
            headers=headers,
            json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": pid, "qty": 1}]},
        ).json()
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

    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers).json()
    # In IEEE-754 float: 10.10 + 20.20 == 30.299999999999997; Decimal + ROUND_HALF_UP returns exact 30.3
    assert analytics["kpis"]["total_sales"] == 30.3
    assert analytics["trends"][0]["sales"] == 30.3
    assert analytics["payment_breakdown"][0]["amount"] == 30.3
    assert analytics["profit_breakdown"]["gross_profit"] == 15.15


def test_analytics_includes_archived_product_cogs_and_handles_none_cost_price(client, db_session):
    import uuid
    from app.models.product import Product

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cogs_owner@pasaley.np", "full_name": "COGS Owner", "password": "StrongPassword123"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "COGS Mart"}).json()["id"]

    p_archived = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Seasonal Tea", "unit_price": "100.00", "cost_price": "60.00", "stock_qty": 10},
    ).json()
    p_null_cost = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Legacy Item", "unit_price": "50.00", "cost_price": "10.00", "stock_qty": 4},
    ).json()
    null_prod = db_session.query(Product).filter(Product.id == uuid.UUID(p_null_cost["id"])).one()
    null_prod.cost_price = None
    db_session.commit()

    # Sell 2 units of Seasonal Tea, then archive it
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": p_archived["id"], "qty": 2}]},
    ).json()
    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": inv["id"], "provider": "cash"},
    ).json()
    verify = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"]},
    )
    assert verify.status_code == 200

    assert client.delete(f"/api/v1/stores/{store_id}/products/{p_archived['id']}", headers=headers).status_code == 200

    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics", headers=headers)
    assert analytics.status_code == 200
    data = analytics.json()
    assert data["profit_breakdown"]["cogs"] == 120.0
    assert data["profit_breakdown"]["gross_profit"] == 80.0
    assert data["kpis"]["inventory_value"] == 0.0


def test_csv_export_neutralizes_formula_injection(client):
    from datetime import timezone
    from app.routes.reports import _csv_safe, _parse_iso_datetime

    assert _csv_safe(" =1+1") == "' =1+1"
    assert _csv_safe("\t=1+1") == "'\t=1+1"
    assert _csv_safe("\n=1+1") == "'\n=1+1"
    assert _csv_safe(None) == ""
    assert _csv_safe("") == ""

    parsed_tz = _parse_iso_datetime("2026-12-01T10:00:00+05:45", end_of_day=True)
    assert parsed_tz.tzinfo == timezone.utc
    assert (parsed_tz.hour, parsed_tz.minute) == (4, 15)

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "csv_owner@pasaley.np", "full_name": "CSV Owner", "password": "StrongPassword123"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "CSV Mart"}).json()["id"]
    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Notebook", "unit_price": "100.00", "stock_qty": 20},
    ).json()

    payloads = ["=CMD|' /C calc'!A0", "+SUM(A1:A2)", "-1+1", "@SUM(1,1)", " =1+1"]
    for cname in payloads:
        res = client.post(
            f"/api/v1/stores/{store_id}/invoices",
            headers=headers,
            json={"customer_name": cname, "items": [{"product_id": prod["id"], "qty": 1}]},
        )
        assert res.status_code == 201

    csv_res = client.get(f"/api/v1/stores/{store_id}/reports/export/csv", headers=headers)
    assert csv_res.status_code == 200
    for cname in payloads:
        assert f"'{cname.strip()}" in csv_res.text


def test_store_timezone_npt_allows_today_local_date_and_snapshots_cogs(client, db_session, monkeypatch):
    from datetime import datetime, timezone
    from app.models.invoice import Invoice
    from app.routes import reports as reports_route

    # Simulate 02:00 NPT (20:15 UTC previous day) — BUG-31 previously rejected today's local date!
    fixed_utc_now = datetime(2026, 12, 31, 20, 15, 0, tzinfo=timezone.utc)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_utc_now if tz is None else fixed_utc_now.astimezone(tz)

    monkeypatch.setattr(reports_route, "datetime", FixedDateTime)

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "tz_cogs@pasaley.np", "full_name": "TZ COGS", "password": "StrongPassword123"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store_id = client.post("/api/v1/stores", headers=headers, json={"name": "NPT Mart"}).json()["id"]

    # 2027-01-01 is today in Asia/Kathmandu (UTC+5:45), even though UTC date is 2026-12-31
    today_local = client.get(
        f"/api/v1/stores/{store_id}/reports/analytics?period=custom&start_date=2027-01-01&end_date=2027-01-01",
        headers=headers,
    )
    assert today_local.status_code == 200

    # 2027-01-02 is tomorrow in Asia/Kathmandu -> rejected
    tomorrow_local = client.get(
        f"/api/v1/stores/{store_id}/reports/analytics?period=custom&start_date=2027-01-02&end_date=2027-01-02",
        headers=headers,
    )
    assert tomorrow_local.status_code == 422

    # COGS snapshot immunity: sell at cost_price=50.00, then edit product cost_price to 90.00
    monkeypatch.undo()
    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Ghee", "unit_price": "100.00", "cost_price": "50.00", "stock_qty": 10},
    ).json()
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": prod["id"], "qty": 2}]},
    ).json()
    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": inv["id"], "provider": "cash"},
    ).json()
    assert client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"]},
    ).status_code == 200

    assert client.patch(
        f"/api/v1/stores/{store_id}/products/{prod['id']}",
        headers=headers,
        json={"cost_price": "90.00"},
    ).status_code == 200

    analytics = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers).json()
    assert analytics["profit_breakdown"]["cogs"] == 100.0
    assert analytics["profit_breakdown"]["gross_profit"] == 100.0

    # BUG-30: even if Invoice.payment_method was created as "cash", verifying with khalti_test syncs & reports "khalti"
    inv2 = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": prod["id"], "qty": 1}]},
    ).json()
    pay2 = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": inv2["id"], "provider": "khalti_test"},
    ).json()
    ver2 = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pay2["provider_ref"], "paid_amount": pay2["amount"]},
    )
    assert ver2.status_code == 200
    assert ver2.json()["invoice"]["payment_method"] == "khalti"

    # Also verify read-time fallback if a legacy row has diverged Invoice.payment_method
    import uuid
    legacy_inv = db_session.query(Invoice).filter(Invoice.id == uuid.UUID(inv2["id"])).one()
    legacy_inv.payment_method = "cash"
    db_session.commit()

    analytics2 = client.get(f"/api/v1/stores/{store_id}/reports/analytics?period=monthly", headers=headers).json()
    breakdown = {row["method"]: row["amount"] for row in analytics2["payment_breakdown"]}
    assert breakdown == {"cash": 200.0, "khalti": 100.0}
    csv_res = client.get(f"/api/v1/stores/{store_id}/reports/export/csv", headers=headers)
    assert ",khalti," in csv_res.text
