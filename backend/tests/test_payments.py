from datetime import datetime, timedelta, timezone

from app.models.payment import Payment


def _setup_invoice(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pay@shop.np", "full_name": "Pay Owner", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Pay Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Coke 500ml", "unit_price": "60.00", "stock_qty": 10},
        headers=headers,
    ).json()
    invoice = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 2}]},
        headers=headers,
    ).json()
    return headers, store, invoice


def test_payment_verification_failures_expiry_timeout_and_duplicate(client, db_session):
    headers, store, invoice = _setup_invoice(client)

    # 1. Amount mismatch
    p1 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "esewa_test"},
        headers=headers,
    ).json()
    mismatch = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p1["provider_ref"], "paid_amount": "100.00"},
        headers=headers,
    )
    assert mismatch.status_code == 400

    # 2. Provider timeout then failed
    p2 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    timeout_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p2["provider_ref"], "paid_amount": "120.00", "simulate_outcome": "timeout"},
        headers=headers,
    )
    assert timeout_res.status_code == 504

    failed_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p2["provider_ref"], "paid_amount": "120.00", "simulate_outcome": "failed"},
        headers=headers,
    )
    assert failed_res.status_code == 402

    # 3. Expired payment
    p3 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "esewa_test"},
        headers=headers,
    ).json()
    db_payment = db_session.query(Payment).filter(Payment.provider_ref == p3["provider_ref"]).one()
    db_payment.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    expired_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p3["provider_ref"], "paid_amount": "120.00"},
        headers=headers,
    )
    assert expired_res.status_code == 400

    # 4. Valid verification + duplicate callback rejection
    p4 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    assert "provider_ref" in p4["qr_payload"]
    ok_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p4["provider_ref"], "paid_amount": "120.00"},
        headers=headers,
    )
    assert ok_res.status_code == 200

    dup_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": p4["provider_ref"], "paid_amount": "120.00"},
        headers=headers,
    )
    assert dup_res.status_code == 409
