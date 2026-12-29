import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException

from app.config import (
    KHALTI_PRODUCTION_INITIATE_URL,
    KHALTI_PRODUCTION_LOOKUP_URL,
    KHALTI_SANDBOX_INITIATE_URL,
    KHALTI_SANDBOX_LOOKUP_URL,
    Settings,
)
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.schemas.pos import PaymentInitiateRequest
from app.services import payment_service
from app.services.payment_service import _npr_to_paisa, initiate_payment


def _make_khalti_settings(
    *,
    env: str = "sandbox",
    secret_key: str = "test_secret_key_dummy_123",
    allow_sim: bool = False,
    return_url: str = "http://localhost:5173/pos",
    website_url: str = "http://localhost:5173",
) -> Settings:
    kwargs: dict = dict(
        _env_file=None,
        khalti_env=env,
        khalti_secret_key=secret_key,
        khalti_return_url=return_url,
        khalti_website_url=website_url,
        payment_allow_sandbox_simulation=allow_sim,
    )
    if env == "production":
        kwargs.update(
            app_env="production",
            debug=False,
            jwt_secret_key="x" * 40,
        )
    return Settings(**kwargs)


def _create_store_and_invoice(client, *, price: str = "120.50", qty: int = 1, customer_name: str | None = "Sita Sharma"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": f"khalti-{uuid.uuid4().hex[:6]}@shop.np", "full_name": "Khalti Owner", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Khalti Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Item", "unit_price": price, "stock_qty": 10},
        headers=headers,
    ).json()
    inv_body = {"items": [{"product_id": product["id"], "qty": qty}]}
    if customer_name is not None:
        inv_body["customer_name"] = customer_name
    invoice = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json=inv_body,
        headers=headers,
    ).json()
    return headers, store, invoice


def _mock_httpx_response(status_code: int, json_body=None, *, text: str | None = None) -> httpx.Response:
    if text is not None:
        return httpx.Response(status_code=status_code, text=text, headers={"content-type": "text/plain"})
    return httpx.Response(status_code=status_code, json=json_body)


def test_khalti_config_env_defaults_and_aliases():
    sandbox = Settings(_env_file=None, khalti_env=" SANDBOX ")
    assert sandbox.khalti_env == "sandbox"
    assert sandbox.khalti_initiate_url == KHALTI_SANDBOX_INITIATE_URL
    assert sandbox.khalti_lookup_url == KHALTI_SANDBOX_LOOKUP_URL
    assert sandbox.khalti_verify_url == KHALTI_SANDBOX_LOOKUP_URL

    prod = Settings(_env_file=None, khalti_env="Production", khalti_lookup_url=KHALTI_PRODUCTION_LOOKUP_URL)
    assert prod.khalti_env == "production"
    assert prod.khalti_initiate_url == KHALTI_PRODUCTION_INITIATE_URL
    assert prod.khalti_lookup_url == KHALTI_PRODUCTION_LOOKUP_URL
    assert prod.khalti_verify_url == KHALTI_PRODUCTION_LOOKUP_URL


def test_khalti_config_rejects_mismatched_credentials_and_urls():
    with pytest.raises(ValueError, match="Live Khalti secret key"):
        Settings(_env_file=None, khalti_env="sandbox", khalti_secret_key="live_secret_key_abc123")

    with pytest.raises(ValueError, match="Sandbox/test Khalti secret key"):
        Settings(_env_file=None, khalti_env="production", khalti_secret_key="test_secret_key_abc123")

    with pytest.raises(ValueError, match="production Khalti host"):
        Settings(_env_file=None, khalti_env="sandbox", khalti_initiate_url=KHALTI_PRODUCTION_INITIATE_URL)

    with pytest.raises(ValueError, match="sandbox Khalti host"):
        Settings(_env_file=None, khalti_env="production", khalti_initiate_url=KHALTI_SANDBOX_INITIATE_URL)

    with pytest.raises(ValueError, match="sandbox Khalti host"):
        Settings(_env_file=None, khalti_env="production", khalti_lookup_url="https://a.khalti.com/api/v2/epayment/lookup/")

    with pytest.raises(ValueError, match="https://"):
        Settings(_env_file=None, khalti_env="sandbox", khalti_initiate_url="http://dev.khalti.com/api/v2/epayment/initiate/")


def test_khalti_config_validate_requires_secret_and_valid_callback_urls():
    missing_secret = Settings(_env_file=None, khalti_env="sandbox", khalti_secret_key="")
    with pytest.raises(ValueError, match="KHALTI_SECRET_KEY"):
        missing_secret.validate_khalti_config()

    bad_prod_return = _make_khalti_settings(
        env="production",
        secret_key="live_secret_key_dummy_123",
        return_url="http://example.com/pos",
        website_url="https://example.com",
    )
    with pytest.raises(ValueError, match="KHALTI_RETURN_URL"):
        bad_prod_return.validate_khalti_config()


def test_npr_to_paisa_uses_exact_decimal_arithmetic():
    assert _npr_to_paisa(Decimal("120.00")) == 12000
    assert _npr_to_paisa(Decimal("19.99")) == 1999
    assert _npr_to_paisa(Decimal("0.10") + Decimal("0.20")) == 30
    assert _npr_to_paisa(Decimal("1.005")) == 101

    with pytest.raises(HTTPException) as exc_info:
        _npr_to_paisa(Decimal("-1.00"))
    assert exc_info.value.status_code == 400


def test_real_khalti_initiation_success_persists_pidx_and_payment_url(client, db_session, monkeypatch):
    _, store, invoice = _create_store_and_invoice(client, price="19.99", qty=3, customer_name="Sita Sharma")
    cfg = _make_khalti_settings(
        env="sandbox",
        secret_key="test_secret_key_super_secret",
        allow_sim=False,
        return_url="http://localhost:5173/pos/callback",
        website_url="http://localhost:5173",
    )
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)

    expected_expiry = (datetime.now(timezone.utc) + timedelta(minutes=30)).replace(microsecond=0)
    captured: dict = {}

    def _fake_post(url, *, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        return _mock_httpx_response(
            200,
            {
                "pidx": "PIDX_REAL_001",
                "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_REAL_001",
                "expires_at": expected_expiry.isoformat(),
                "expires_in": 1800,
            },
        )

    monkeypatch.setattr(payment_service.httpx, "post", _fake_post)

    payment = initiate_payment(
        db_session,
        store_id=uuid.UUID(store["id"]),
        payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
    )

    assert captured["url"] == KHALTI_SANDBOX_INITIATE_URL
    assert captured["headers"]["Authorization"] == "Key test_secret_key_super_secret"
    assert captured["headers"]["Content-Type"] == "application/json"
    assert captured["timeout"] is not None

    req_body = captured["json"]
    assert req_body["return_url"] == "http://localhost:5173/pos/callback"
    assert req_body["website_url"] == "http://localhost:5173"
    assert req_body["amount"] == 5997
    assert isinstance(req_body["amount"], int)
    assert req_body["purchase_order_id"].startswith(invoice["invoice_number"])
    assert req_body["purchase_order_name"] == f"Invoice {invoice['invoice_number']}"
    assert req_body["customer_info"] == {"name": "Sita Sharma"}

    assert payment.provider_ref == "PIDX_REAL_001"
    assert payment.checkout_url == "https://test-pay.khalti.com/?pidx=PIDX_REAL_001"
    assert payment.qr_payload == "https://test-pay.khalti.com/?pidx=PIDX_REAL_001"
    assert payment.status == "initiated"
    assert payment.raw_response is not None
    assert "test_secret_key_super_secret" not in payment.raw_response
    parsed_raw = json.loads(payment.raw_response)
    assert parsed_raw["pidx"] == "PIDX_REAL_001"
    assert parsed_raw["amount_paisa"] == 5997
    assert parsed_raw["environment"] == "sandbox"

    db_session.expire_all()
    persisted_inv = db_session.query(Invoice).filter(Invoice.id == uuid.UUID(invoice["id"])).one()
    assert persisted_inv.status == "pending_payment"


def test_real_khalti_initiation_omits_customer_info_when_absent(client, db_session, monkeypatch):
    _, store, invoice = _create_store_and_invoice(client, price="50.00", qty=1, customer_name=None)
    cfg = _make_khalti_settings()
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)

    captured: dict = {}

    def _fake_post(url, *, headers, json, timeout):
        captured["json"] = json
        return _mock_httpx_response(
            200,
            {"pidx": "PIDX_NO_CUST", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_NO_CUST"},
        )

    monkeypatch.setattr(payment_service.httpx, "post", _fake_post)

    initiate_payment(
        db_session,
        store_id=uuid.UUID(store["id"]),
        payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
    )
    assert "customer_info" not in captured["json"]


def test_real_khalti_initiation_rejects_zero_total_and_missing_config(client, db_session, monkeypatch):
    _, store, invoice = _create_store_and_invoice(client, price="0.00", qty=1)

    no_secret_cfg = _make_khalti_settings(secret_key="", allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: no_secret_cfg)
    with pytest.raises(HTTPException) as exc_cfg:
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )
    assert exc_cfg.value.status_code == 503

    valid_cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: valid_cfg)
    with pytest.raises(HTTPException) as exc_zero:
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )
    assert exc_zero.value.status_code == 400
    assert db_session.query(Payment).filter(Payment.invoice_id == uuid.UUID(invoice["id"])).count() == 0


def test_real_khalti_rejection_redacts_secret_and_keeps_invoice_draft(client, db_session, monkeypatch):
    _, store, invoice = _create_store_and_invoice(client, price="100.00", qty=1)
    secret = "test_secret_key_should_not_leak"
    cfg = _make_khalti_settings(secret_key=secret, allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(401, {"detail": f"Invalid key {secret}"}),
    )

    with pytest.raises(HTTPException) as exc_info:
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )
    assert exc_info.value.status_code == 502
    assert secret not in exc_info.value.detail
    assert "[REDACTED]" in exc_info.value.detail

    db_session.expire_all()
    persisted_inv = db_session.query(Invoice).filter(Invoice.id == uuid.UUID(invoice["id"])).one()
    assert persisted_inv.status == "draft"
    assert db_session.query(Payment).filter(Payment.invoice_id == persisted_inv.id).count() == 0


def test_real_khalti_timeout_and_network_error_leave_no_payment(client, db_session, monkeypatch):
    _, store, invoice = _create_store_and_invoice(client, price="100.00", qty=1)
    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)

    def _timeout(*args, **kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(payment_service.httpx, "post", _timeout)
    with pytest.raises(HTTPException) as exc_to:
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )
    assert exc_to.value.status_code == 504

    def _conn_err(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(payment_service.httpx, "post", _conn_err)
    with pytest.raises(HTTPException) as exc_net:
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )
    assert exc_net.value.status_code == 502

    db_session.expire_all()
    persisted_inv = db_session.query(Invoice).filter(Invoice.id == uuid.UUID(invoice["id"])).one()
    assert persisted_inv.status == "draft"
    assert db_session.query(Payment).filter(Payment.invoice_id == persisted_inv.id).count() == 0


@pytest.mark.parametrize(
    "response",
    [
        _mock_httpx_response(200, text="<html>not json</html>"),
        _mock_httpx_response(200, json_body=["unexpected", "list"]),
        _mock_httpx_response(200, json_body={"payment_url": "https://test-pay.khalti.com/?pidx=1"}),
        _mock_httpx_response(200, json_body={"pidx": "   ", "payment_url": "https://test-pay.khalti.com/?pidx=1"}),
        _mock_httpx_response(200, json_body={"pidx": "PIDX_1"}),
        _mock_httpx_response(200, json_body={"pidx": "PIDX_1", "payment_url": "http://insecure.khalti.com/pay"}),
        _mock_httpx_response(200, json_body={"pidx": "PIDX_1", "payment_url": "javascript:alert(1)"}),
    ],
)
def test_real_khalti_invalid_or_incomplete_responses_rejected(client, db_session, monkeypatch, response):
    _, store, invoice = _create_store_and_invoice(client, price="75.00", qty=1)
    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(payment_service.httpx, "post", lambda *args, **kwargs: response)

    with pytest.raises(HTTPException) as exc_info:
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )
    assert exc_info.value.status_code == 502

    db_session.expire_all()
    persisted_inv = db_session.query(Invoice).filter(Invoice.id == uuid.UUID(invoice["id"])).one()
    assert persisted_inv.status == "draft"
    assert db_session.query(Payment).filter(Payment.invoice_id == persisted_inv.id).count() == 0


def test_real_khalti_db_failure_after_gateway_success_rolls_back(client, db_session, monkeypatch):
    _, store, invoice = _create_store_and_invoice(client, price="150.00", qty=1)
    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_DB_FAIL", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_DB_FAIL"},
        ),
    )

    def _boom():
        raise RuntimeError("db commit failed")

    monkeypatch.setattr(db_session, "commit", _boom)

    with pytest.raises(RuntimeError, match="db commit failed"):
        initiate_payment(
            db_session,
            store_id=uuid.UUID(store["id"]),
            payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
        )

    db_session.expire_all()
    persisted_inv = db_session.query(Invoice).filter(Invoice.id == uuid.UUID(invoice["id"])).one()
    assert persisted_inv.status == "draft"
    assert db_session.query(Payment).filter(Payment.invoice_id == persisted_inv.id).count() == 0


def test_real_khalti_uses_postgres_security_definer_function(monkeypatch):
    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_PG_1", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_PG_1"},
        ),
    )

    store_id = uuid.uuid4()
    inv_id = uuid.uuid4()
    fake_invoice = Invoice(
        id=inv_id,
        store_id=store_id,
        cashier_user_id=uuid.uuid4(),
        invoice_number="INV-PG-1",
        subtotal=Decimal("200.00"),
        discount=Decimal("0.00"),
        tax_rate=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        is_tax_inclusive=False,
        total=Decimal("200.00"),
        status="draft",
    )

    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"
    mock_db.query.return_value.filter.return_value.first.return_value = fake_invoice

    payment = initiate_payment(
        mock_db,
        store_id=store_id,
        payload=PaymentInitiateRequest(invoice_id=inv_id, provider="khalti_test"),
    )

    assert payment.provider_ref == "PIDX_PG_1"
    assert payment.checkout_url == "https://test-pay.khalti.com/?pidx=PIDX_PG_1"
    assert payment.qr_payload == "https://test-pay.khalti.com/?pidx=PIDX_PG_1"
    mock_db.flush.assert_called_once()
    executed_sql = str(mock_db.execute.call_args[0][0])
    assert "public.mark_invoice_pending_payment" in executed_sql
    executed_params = mock_db.execute.call_args[0][1]
    assert executed_params == {"store_id": store_id, "invoice_id": inv_id}
    mock_db.expire.assert_called_once_with(fake_invoice, ["status", "updated_at"])
    mock_db.commit.assert_called_once()
