import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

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
        json={"invoice_id": invoice["id"], "provider": "khalti_test"},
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
        json={"invoice_id": invoice["id"], "provider": "khalti_test"},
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


def test_zero_total_invoice_can_be_verified_and_finalized(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "zero-pay@shop.np", "full_name": "Zero Owner", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Zero Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Free Sample", "unit_price": "50.00", "stock_qty": 5},
        headers=headers,
    ).json()

    # Non-zero invoice must still reject paid_amount=0.00 with 400 (amount mismatch)
    nonzero_inv = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 1}]},
        headers=headers,
    ).json()
    nonzero_pay = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": nonzero_inv["id"], "provider": "cash"},
        headers=headers,
    ).json()
    mismatch = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": nonzero_pay["provider_ref"], "paid_amount": "0.00"},
        headers=headers,
    )
    assert mismatch.status_code == 400

    # 100% discounted (0.00) invoice works with cash and Khalti
    for provider in ("cash", "khalti_test"):
        zero_inv = client.post(
            f"/api/v1/stores/{store['id']}/invoices",
            json={"items": [{"product_id": product["id"], "qty": 1}], "discount": "50.00"},
            headers=headers,
        ).json()
        assert zero_inv["total"] == "0.00"

        zero_pay = client.post(
            f"/api/v1/stores/{store['id']}/payments/initiate",
            json={"invoice_id": zero_inv["id"], "provider": provider},
            headers=headers,
        ).json()
        assert zero_pay["amount"] == "0.00"

        verified = client.post(
            f"/api/v1/stores/{store['id']}/payments/verify",
            json={"provider_ref": zero_pay["provider_ref"], "paid_amount": "0.00"},
            headers=headers,
        )
        assert verified.status_code == 200
        assert verified.json()["payment"]["status"] == "verified"
        assert verified.json()["invoice"]["status"] == "paid"

    products = client.get(f"/api/v1/stores/{store['id']}/products", headers=headers).json()
    assert products[0]["stock_qty"] == 3


def test_cash_initiate_has_no_qr_and_cancelled_invoice_cannot_be_verified(client, db_session):
    headers, store, invoice = _setup_invoice(client)

    cash_pay = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "cash"},
        headers=headers,
    )
    assert cash_pay.status_code == 201
    assert cash_pay.json()["qr_payload"] is None

    qr_pay = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    assert qr_pay["qr_payload"] is not None

    void_res = client.post(f"/api/v1/stores/{store['id']}/invoices/{invoice['id']}/void", headers=headers)
    assert void_res.status_code == 200
    assert void_res.json()["status"] == "cancelled"

    verify_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": qr_pay["provider_ref"], "paid_amount": "120.00"},
        headers=headers,
    )
    assert verify_res.status_code == 409

    db_payment = db_session.query(Payment).filter(Payment.provider_ref == qr_pay["provider_ref"]).one()
    assert db_payment.status != "verified"


def test_unsupported_payment_provider_and_method_rejected(client, db_session):
    headers, store, invoice = _setup_invoice(client)

    for bad_method in ("unsupported_method", "   "):
        bad_invoice = client.post(
            f"/api/v1/stores/{store['id']}/invoices",
            json={"payment_method": bad_method, "items": []},
            headers=headers,
        )
        assert bad_invoice.status_code == 422

    normalized_khalti = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={
            "payment_method": "  KHALTI ",
            "custom_items": [{"name": "Bag", "qty": 1, "unit_price": "10.00"}],
        },
        headers=headers,
    )
    assert normalized_khalti.status_code == 201
    assert normalized_khalti.json()["payment_method"] == "khalti"

    bad_init = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "unsupported_provider"},
        headers=headers,
    )
    assert bad_init.status_code == 422

    legacy_payment = Payment(
        store_id=uuid.UUID(store["id"]),
        invoice_id=uuid.UUID(invoice["id"]),
        provider="unsupported_provider",
        provider_ref="LEGACY-REF-1",
        amount=Decimal("120.00"),
        status="initiated",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
    )
    db_session.add(legacy_payment)
    db_session.commit()

    bad_verify = client.post(
        f"/api/v1/stores/{store['id']}/payments/verify",
        json={"provider_ref": "LEGACY-REF-1", "paid_amount": "120.00"},
        headers=headers,
    )
    assert bad_verify.status_code == 400
    assert "Unsupported payment provider" in bad_verify.json()["detail"]

    db_session.refresh(legacy_payment)
    assert legacy_payment.status != "verified"
    inv_res = client.get(f"/api/v1/stores/{store['id']}/invoices/{invoice['id']}", headers=headers)
    assert inv_res.status_code == 200
    assert inv_res.json()["status"] == "draft"
