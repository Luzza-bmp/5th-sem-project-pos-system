import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException

from app.config import KHALTI_SANDBOX_LOOKUP_URL, Settings
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.schemas.pos import PaymentInitiateRequest, PaymentVerifyRequest
from app.services import payment_service
from app.services.payment_service import initiate_payment, verify_payment


def _make_khalti_settings(
    *,
    secret_key: str = "test_secret_key_verify_123",
    allow_sim: bool = False,
) -> Settings:
    return Settings(
        _env_file=None,
        khalti_env="sandbox",
        khalti_secret_key=secret_key,
        khalti_return_url="http://localhost:5173/",
        khalti_website_url="http://localhost:5173",
        payment_allow_sandbox_simulation=allow_sim,
    )


def _mock_httpx_response(status_code: int, json_body=None, *, text: str | None = None) -> httpx.Response:
    if text is not None:
        return httpx.Response(status_code=status_code, text=text, headers={"content-type": "text/plain"})
    return httpx.Response(status_code=status_code, json=json_body)


def _setup_initiated_khalti_payment(client, db_session, monkeypatch, *, price: str = "125.50", stock_qty: int = 5, buy_qty: int = 2, pidx: str = "PIDX_VERIFY_001"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": f"kverify-{uuid.uuid4().hex[:6]}@shop.np", "full_name": "Verify Owner", "password": "Password123!"},
    )
    assert reg.status_code == 201
    user_id = uuid.UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Verify Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Matcha", "unit_price": price, "stock_qty": stock_qty},
        headers=headers,
    ).json()
    invoice = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": buy_qty}]},
        headers=headers,
    ).json()

    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": pidx, "payment_url": f"https://test-pay.khalti.com/?pidx={pidx}"},
        ),
    )
    payment = initiate_payment(
        db_session,
        store_id=uuid.UUID(store["id"]),
        payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
    )
    return cfg, uuid.UUID(store["id"]), user_id, uuid.UUID(product["id"]), uuid.UUID(invoice["id"]), payment


def test_khalti_verify_success_uses_stored_pidx_and_finalizes_stock(client, db_session, monkeypatch):
    cfg, store_id, user_id, product_id, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="125.50", stock_qty=5, buy_qty=2, pidx="PIDX_STORED_OK"
    )
    expected_paisa = 25100
    captured: dict = {}

    def _fake_lookup(url, *, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _mock_httpx_response(
            200,
            {
                "pidx": "PIDX_STORED_OK",
                "total_amount": expected_paisa,
                "status": "Completed",
                "transaction_id": "TXN_KHALTI_999",
                "fee": 500,
                "refunded": False,
            },
        )

    monkeypatch.setattr(payment_service.httpx, "post", _fake_lookup)

    # Supply a spoofed client provider_token; backend must ignore it and use Payment.provider_ref
    verified_pay, finalized_inv = verify_payment(
        db_session,
        store_id=store_id,
        actor_user_id=user_id,
        payload=PaymentVerifyRequest(
            provider_ref="PIDX_STORED_OK",
            paid_amount=Decimal("251.00"),
            provider_token="SPOOFED_CLIENT_TOKEN",
        ),
    )

    assert captured["url"] == KHALTI_SANDBOX_LOOKUP_URL
    assert captured["headers"]["Authorization"] == f"Key {cfg.khalti_secret_key}"
    assert captured["json"] == {"pidx": "PIDX_STORED_OK"}

    assert verified_pay.status == "verified"
    assert verified_pay.verified_at is not None
    assert finalized_inv.status == "paid"
    assert finalized_inv.finalized_at is not None

    prod = db_session.query(Product).filter(Product.id == product_id).one()
    assert prod.stock_qty == 3
    movements = (
        db_session.query(StockMovement)
        .filter(StockMovement.reference_id == invoice_id)
        .all()
    )
    assert len(movements) == 1
    assert movements[0].movement_type == "sale"
    assert movements[0].delta_qty == -2
    assert movements[0].balance_after == 3


def test_khalti_verify_rejects_client_simulate_outcome_when_real_khalti_enabled(client, db_session, monkeypatch):
    _, store_id, user_id, _, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, pidx="PIDX_NO_SIM"
    )

    for outcome in ("success", "failed", "timeout"):
        with pytest.raises(HTTPException) as exc_info:
            verify_payment(
                db_session,
                store_id=store_id,
                actor_user_id=user_id,
                payload=PaymentVerifyRequest(
                    provider_ref=payment.provider_ref,
                    paid_amount=payment.amount,
                    simulate_outcome=outcome,
                ),
            )
        assert exc_info.value.status_code == 400

    db_session.expire_all()
    assert db_session.query(Invoice).filter(Invoice.id == invoice_id).one().status == "pending_payment"


def test_khalti_verify_amount_mismatch_marks_failed_and_does_not_finalize(client, db_session, monkeypatch):
    _, store_id, user_id, product_id, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="100.00", stock_qty=5, buy_qty=2, pidx="PIDX_AMT_BAD"
    )

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_AMT_BAD", "total_amount": 19900, "status": "Completed"},
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_AMT_BAD", paid_amount=Decimal("200.00")),
        )
    assert exc_info.value.status_code == 400

    db_session.expire_all()
    assert db_session.query(Payment).filter(Payment.id == payment.id).one().status == "failed"
    assert db_session.query(Invoice).filter(Invoice.id == invoice_id).one().status == "pending_payment"
    assert db_session.query(Product).filter(Product.id == product_id).one().stock_qty == 5


def test_khalti_verify_pidx_mismatch_does_not_finalize(client, db_session, monkeypatch):
    _, store_id, user_id, product_id, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, pidx="PIDX_EXPECTED"
    )

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_OTHER", "total_amount": 25100, "status": "Completed"},
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_EXPECTED", paid_amount=payment.amount),
        )
    assert exc_info.value.status_code == 502

    db_session.expire_all()
    assert db_session.query(Invoice).filter(Invoice.id == invoice_id).one().status == "pending_payment"
    assert db_session.query(Product).filter(Product.id == product_id).one().stock_qty == 5


@pytest.mark.parametrize("pending_status", ["Pending", "Initiated"])
def test_khalti_verify_pending_and_initiated_remain_retryable_until_completed(
    client, db_session, monkeypatch, pending_status
):
    _, store_id, user_id, product_id, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="50.00", stock_qty=4, buy_qty=1, pidx=f"PIDX_{pending_status}"
    )

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": payment.provider_ref, "total_amount": 5000, "status": pending_status},
        ),
    )

    with pytest.raises(HTTPException) as exc_pending:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref=payment.provider_ref, paid_amount=Decimal("50.00")),
        )
    assert exc_pending.value.status_code == 409

    db_session.expire_all()
    assert db_session.query(Payment).filter(Payment.id == payment.id).one().status == "initiated"
    assert db_session.query(Invoice).filter(Invoice.id == invoice_id).one().status == "pending_payment"

    # Subsequent lookup returns Completed -> succeeds cleanly
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": payment.provider_ref, "total_amount": 5000, "status": "Completed"},
        ),
    )
    verified_pay, finalized_inv = verify_payment(
        db_session,
        store_id=store_id,
        actor_user_id=user_id,
        payload=PaymentVerifyRequest(provider_ref=payment.provider_ref, paid_amount=Decimal("50.00")),
    )
    assert verified_pay.status == "verified"
    assert finalized_inv.status == "paid"
    assert db_session.query(Product).filter(Product.id == product_id).one().stock_qty == 3


def test_khalti_verify_expired_and_user_canceled_and_unknown_statuses(client, db_session, monkeypatch):
    # Expired
    _, store_id, user_id, _, inv_exp, pay_exp = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, pidx="PIDX_EXPIRED"
    )
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_EXPIRED", "total_amount": 25100, "status": "Expired"},
        ),
    )
    with pytest.raises(HTTPException) as exc_exp:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_EXPIRED", paid_amount=pay_exp.amount),
        )
    assert exc_exp.value.status_code == 400
    assert db_session.query(Payment).filter(Payment.id == pay_exp.id).one().status == "expired"
    assert db_session.query(Invoice).filter(Invoice.id == inv_exp).one().status == "pending_payment"

    # User canceled
    _, store_id2, user_id2, _, inv_can, pay_can = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, pidx="PIDX_CANCELED"
    )
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_CANCELED", "total_amount": 25100, "status": "User canceled"},
        ),
    )
    with pytest.raises(HTTPException) as exc_can:
        verify_payment(
            db_session,
            store_id=store_id2,
            actor_user_id=user_id2,
            payload=PaymentVerifyRequest(provider_ref="PIDX_CANCELED", paid_amount=pay_can.amount),
        )
    assert exc_can.value.status_code == 402
    assert db_session.query(Payment).filter(Payment.id == pay_can.id).one().status == "failed"
    assert db_session.query(Invoice).filter(Invoice.id == inv_can).one().status == "pending_payment"

    # Unknown status
    _, store_id3, user_id3, _, inv_unk, pay_unk = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, pidx="PIDX_UNKNOWN"
    )
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_UNKNOWN", "total_amount": 25100, "status": "WeirdUnknownState"},
        ),
    )
    with pytest.raises(HTTPException) as exc_unk:
        verify_payment(
            db_session,
            store_id=store_id3,
            actor_user_id=user_id3,
            payload=PaymentVerifyRequest(provider_ref="PIDX_UNKNOWN", paid_amount=pay_unk.amount),
        )
    assert exc_unk.value.status_code == 502
    assert db_session.query(Invoice).filter(Invoice.id == inv_unk).one().status == "pending_payment"


def test_khalti_verify_provider_errors_timeouts_and_invalid_json(client, db_session, monkeypatch):
    cfg, store_id, user_id, _, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, pidx="PIDX_NET_ERR"
    )

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ReadTimeout("timeout")),
    )
    with pytest.raises(HTTPException) as exc_to:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref=payment.provider_ref, paid_amount=payment.amount),
        )
    assert exc_to.value.status_code == 504

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ConnectError("refused")),
    )
    with pytest.raises(HTTPException) as exc_conn:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref=payment.provider_ref, paid_amount=payment.amount),
        )
    assert exc_conn.value.status_code == 502

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(500, {"detail": f"bad {cfg.khalti_secret_key}"}),
    )
    with pytest.raises(HTTPException) as exc_http:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref=payment.provider_ref, paid_amount=payment.amount),
        )
    assert exc_http.value.status_code == 502
    assert cfg.khalti_secret_key not in exc_http.value.detail

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(200, text="<html>invalid</html>"),
    )
    with pytest.raises(HTTPException) as exc_json:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref=payment.provider_ref, paid_amount=payment.amount),
        )
    assert exc_json.value.status_code == 502

    db_session.expire_all()
    assert db_session.query(Payment).filter(Payment.id == payment.id).one().status == "initiated"
    assert db_session.query(Invoice).filter(Invoice.id == invoice_id).one().status == "pending_payment"


def test_khalti_verify_concurrent_duplicate_rejected_and_stock_deducted_once(client, db_session, monkeypatch):
    _, store_id, user_id, product_id, _, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="100.00", stock_qty=5, buy_qty=2, pidx="PIDX_CONCUR"
    )
    lookup_calls = 0

    def _fake_lookup(*args, **kwargs):
        nonlocal lookup_calls
        lookup_calls += 1
        return _mock_httpx_response(
            200,
            {"pidx": "PIDX_CONCUR", "total_amount": 20000, "status": "Completed"},
        )

    monkeypatch.setattr(payment_service.httpx, "post", _fake_lookup)

    verify_payment(
        db_session,
        store_id=store_id,
        actor_user_id=user_id,
        payload=PaymentVerifyRequest(provider_ref="PIDX_CONCUR", paid_amount=Decimal("200.00")),
    )

    with pytest.raises(HTTPException) as exc_dup:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_CONCUR", paid_amount=Decimal("200.00")),
        )
    assert exc_dup.value.status_code == 409
    assert lookup_calls == 1
    assert db_session.query(Product).filter(Product.id == product_id).one().stock_qty == 3


def test_khalti_verify_rolls_back_verified_status_if_finalization_fails(client, db_session, monkeypatch):
    _, store_id, user_id, product_id, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="100.00", stock_qty=2, buy_qty=2, pidx="PIDX_FIN_FAIL"
    )
    # Reduce stock below invoice qty after invoice creation so finalize_invoice fails atomically
    prod = db_session.query(Product).filter(Product.id == product_id).one()
    prod.stock_qty = 1
    db_session.commit()

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_FIN_FAIL", "total_amount": 20000, "status": "Completed"},
        ),
    )

    with pytest.raises(HTTPException) as exc_fin:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_FIN_FAIL", paid_amount=Decimal("200.00")),
        )
    assert exc_fin.value.status_code == 409

    # Payment MUST NOT stay 'verified' when finalization failed!
    db_session.expire_all()
    persisted_payment = db_session.query(Payment).filter(Payment.id == payment.id).one()
    persisted_invoice = db_session.query(Invoice).filter(Invoice.id == invoice_id).one()
    assert persisted_payment.status == "initiated"
    assert persisted_invoice.status == "pending_payment"
    assert db_session.query(Product).filter(Product.id == product_id).one().stock_qty == 1
    assert (
        db_session.query(StockMovement)
        .filter(StockMovement.reference_id == invoice_id)
        .count()
        == 0
    )


def test_khalti_verify_uses_for_update_and_postgres_finalize_function(monkeypatch):
    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_PG_VER", "total_amount": 15000, "status": "Completed"},
        ),
    )

    store_id = uuid.uuid4()
    user_id = uuid.uuid4()
    inv_id = uuid.uuid4()
    fake_payment = Payment(
        id=uuid.uuid4(),
        store_id=store_id,
        invoice_id=inv_id,
        provider="khalti_test",
        provider_ref="PIDX_PG_VER",
        amount=Decimal("150.00"),
        status="initiated",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    fake_invoice = Invoice(
        id=inv_id,
        store_id=store_id,
        cashier_user_id=user_id,
        invoice_number="INV-PG-V1",
        subtotal=Decimal("150.00"),
        discount=Decimal("0.00"),
        tax_rate=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        is_tax_inclusive=False,
        total=Decimal("150.00"),
        status="pending_payment",
    )

    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"

    # Mock query chains: Payment(...).with_for_update().first(), Invoice(...).with_for_update().first(),
    # and finalize_invoice's Payment/Invoice queries.
    payment_q = MagicMock()
    payment_q.filter.return_value.with_for_update.return_value.first.return_value = fake_payment

    invoice_q = MagicMock()
    invoice_q.filter.return_value.with_for_update.return_value.first.return_value = fake_invoice

    finalize_inv_q = MagicMock()
    finalize_inv_q.filter.return_value.with_for_update.return_value.first.return_value = fake_invoice
    finalize_inv_q.options.return_value.filter.return_value.one.return_value = fake_invoice

    finalize_pay_q = MagicMock()
    finalize_pay_q.filter.return_value.first.return_value = fake_payment

    finalize_items_q = MagicMock()
    finalize_items_q.filter.return_value.all.return_value = []

    notif_pref_q = MagicMock()
    notif_pref_q.filter.return_value.first.return_value = None

    ordered_queries = [payment_q, invoice_q, finalize_inv_q, finalize_pay_q, finalize_items_q, finalize_inv_q]

    def _query_dispatch(model):
        if getattr(model, "__name__", None) == "NotificationPreference":
            return notif_pref_q
        return ordered_queries.pop(0) if ordered_queries else finalize_inv_q

    mock_db.query.side_effect = _query_dispatch

    verify_payment(
        mock_db,
        store_id=store_id,
        actor_user_id=user_id,
        payload=PaymentVerifyRequest(provider_ref="PIDX_PG_VER", paid_amount=Decimal("150.00")),
    )

    payment_q.filter.return_value.with_for_update.assert_called_once()
    invoice_q.filter.return_value.with_for_update.assert_called_once()
    executed_sql = [str(call[0][0]) for call in mock_db.execute.call_args_list]
    mark_idx = next(i for i, sql in enumerate(executed_sql) if "public.mark_payment_verified" in sql)
    fin_idx = next(i for i, sql in enumerate(executed_sql) if "public.finalize_verified_invoice" in sql)
    assert mark_idx < fin_idx
    mock_db.commit.assert_called_once()


def test_khalti_verify_purchase_order_increases_stock_and_repeated_finalize_is_idempotent(
    client, db_session, monkeypatch
):
    from app.services.pos_service import finalize_invoice

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": f"kpurch-{uuid.uuid4().hex[:6]}@shop.np", "full_name": "Purch Owner", "password": "Password123!"},
    )
    user_id = uuid.UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Purchase Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Sugar", "unit_price": "100.00", "cost_price": "80.00", "stock_qty": 5},
        headers=headers,
    ).json()
    invoice = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"order_type": "purchase", "items": [{"product_id": product["id"], "qty": 4}]},
        headers=headers,
    ).json()

    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_PURCH_1", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_PURCH_1"},
        ),
    )
    initiate_payment(
        db_session,
        store_id=uuid.UUID(store["id"]),
        payload=PaymentInitiateRequest(invoice_id=invoice["id"], provider="khalti_test"),
    )

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_PURCH_1", "total_amount": 32000, "status": "Completed"},
        ),
    )
    _, finalized_inv = verify_payment(
        db_session,
        store_id=uuid.UUID(store["id"]),
        actor_user_id=user_id,
        payload=PaymentVerifyRequest(provider_ref="PIDX_PURCH_1", paid_amount=Decimal("320.00")),
    )
    assert finalized_inv.status == "paid"
    assert db_session.query(Product).filter(Product.id == uuid.UUID(product["id"])).one().stock_qty == 9
    movements = (
        db_session.query(StockMovement)
        .filter(StockMovement.reference_id == uuid.UUID(invoice["id"]))
        .all()
    )
    assert len(movements) == 1
    assert movements[0].movement_type == "restock"
    assert movements[0].delta_qty == 4
    assert movements[0].balance_after == 9

    # Repeated finalization must be idempotent and never increase/deduct stock again
    finalize_invoice(
        db_session,
        store_id=uuid.UUID(store["id"]),
        invoice_id=uuid.UUID(invoice["id"]),
        actor_user_id=user_id,
    )
    assert db_session.query(Product).filter(Product.id == uuid.UUID(product["id"])).one().stock_qty == 9


def test_finalize_invoice_rejects_unsupported_order_type_and_preserves_stock(
    client, db_session, monkeypatch
):
    _, store_id, user_id, product_id, invoice_id, _ = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="100.00", stock_qty=5, buy_qty=2, pidx="PIDX_BAD_TYPE"
    )
    inv = db_session.query(Invoice).filter(Invoice.id == invoice_id).one()
    inv.order_type = "return"
    db_session.commit()

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_BAD_TYPE", "total_amount": 20000, "status": "Completed"},
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_BAD_TYPE", paid_amount=Decimal("200.00")),
        )
    assert exc_info.value.status_code == 409
    db_session.expire_all()
    assert db_session.query(Product).filter(Product.id == product_id).one().stock_qty == 5
    assert db_session.query(Invoice).filter(Invoice.id == invoice_id).one().status == "pending_payment"
    assert db_session.query(StockMovement).filter(StockMovement.reference_id == invoice_id).count() == 0


def test_khalti_verify_rejects_second_payment_on_already_paid_invoice(client, db_session, monkeypatch):
    _, store_id, user_id, _, invoice_id, payment = _setup_initiated_khalti_payment(
        client, db_session, monkeypatch, price="100.00", stock_qty=5, buy_qty=1, pidx="PIDX_PAID_1"
    )
    second_payment = Payment(
        store_id=store_id,
        invoice_id=invoice_id,
        provider="khalti_test",
        provider_ref="PIDX_PAID_2",
        amount=Decimal("100.00"),
        status="initiated",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db_session.add(second_payment)
    db_session.commit()

    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_PAID_1", "total_amount": 10000, "status": "Completed"},
        ),
    )
    verify_payment(
        db_session,
        store_id=store_id,
        actor_user_id=user_id,
        payload=PaymentVerifyRequest(provider_ref="PIDX_PAID_1", paid_amount=Decimal("100.00")),
    )

    with pytest.raises(HTTPException) as exc_second:
        verify_payment(
            db_session,
            store_id=store_id,
            actor_user_id=user_id,
            payload=PaymentVerifyRequest(provider_ref="PIDX_PAID_2", paid_amount=Decimal("100.00")),
        )
    assert exc_second.value.status_code == 409
    db_session.expire_all()
    assert db_session.query(Payment).filter(Payment.provider_ref == "PIDX_PAID_2").one().status == "initiated"


def test_migration_a3d1f8c2e4b9_contains_hardened_sql_and_correct_columns():
    from pathlib import Path

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "a3d1f8c2e4b9_add_finalize_verified_invoice_function.py"
    )
    sql = migration_path.read_text(encoding="utf-8")
    assert "stock_qty" not in sql
    assert "SET stock = stock + v_item.qty" in sql
    assert "SET stock = stock - v_item.qty" in sql
    assert "updated_at = pg_catalog.now()" in sql
    assert "IF v_order_type NOT IN ('sale', 'purchase') THEN" in sql
    assert "IF v_verified_amount <> v_invoice_total THEN" in sql
    assert "IF v_payment_amount <> v_invoice_total THEN" in sql
    assert "REVOKE UPDATE ON TABLE public.payments FROM pasaley_app" in sql
    assert "GRANT UPDATE (status, raw_response) ON TABLE public.payments TO pasaley_app" in sql
    assert "uq_payments_one_verified_per_invoice" in sql
    assert "public.mark_payment_verified" in sql
    assert "AND status IN ('pending', 'initiated')" in sql


def test_payment_check_endpoint_handles_pending_completed_duplicate_and_read_only_get(
    client, db_session, monkeypatch
):
    from app.routes import payments as payments_route

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": f"kchk-{uuid.uuid4().hex[:6]}@shop.np", "full_name": "Check Owner", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Check Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Khalti Tea", "unit_price": "150.00", "stock_qty": 6},
        headers=headers,
    ).json()
    invoice = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 2}]},
        headers=headers,
    ).json()

    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_CHK_1", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_CHK_1"},
        ),
    )
    init_res = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": invoice["id"], "provider": "khalti_test"},
        headers=headers,
    )
    assert init_res.status_code == 201
    pay_id = init_res.json()["id"]
    assert init_res.json()["checkout_url"] == "https://test-pay.khalti.com/?pidx=PIDX_CHK_1"

    # GET /{payment_id} must be strictly read-only and never call Khalti Lookup
    get_calls = 0

    def _fail_if_called(*args, **kwargs):
        nonlocal get_calls
        get_calls += 1
        raise AssertionError("GET endpoint must not call Khalti")

    monkeypatch.setattr(payment_service.httpx, "post", _fail_if_called)
    get_res = client.get(f"/api/v1/stores/{store['id']}/payments/{pay_id}", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["status"] == "initiated"
    assert get_calls == 0

    # 1. Pending lookup -> 200 with status="pending", invoice=None, stock untouched
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_CHK_1", "total_amount": 30000, "status": "Pending"},
        ),
    )
    pending_res = client.post(f"/api/v1/stores/{store['id']}/payments/{pay_id}/check", headers=headers)
    assert pending_res.status_code == 200
    assert pending_res.json()["status"] == "pending"
    assert pending_res.json()["invoice"] is None
    assert pending_res.json()["payment"]["status"] == "initiated"
    assert db_session.query(Product).filter(Product.id == uuid.UUID(product["id"])).one().stock_qty == 6

    # 2. Temporary timeout -> 504, payment stays initiated for retry
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ReadTimeout("timeout")),
    )
    to_res = client.post(f"/api/v1/stores/{store['id']}/payments/{pay_id}/check", headers=headers)
    assert to_res.status_code == 504
    db_session.expire_all()
    assert db_session.query(Payment).filter(Payment.id == uuid.UUID(pay_id)).one().status == "initiated"

    # 3. Completed lookup -> verifies payment, finalizes invoice, deducts stock once
    lookup_count = 0

    def _completed_lookup(*args, **kwargs):
        nonlocal lookup_count
        lookup_count += 1
        return _mock_httpx_response(
            200,
            {"pidx": "PIDX_CHK_1", "total_amount": 30000, "status": "Completed"},
        )

    monkeypatch.setattr(payment_service.httpx, "post", _completed_lookup)
    ok_res = client.post(f"/api/v1/stores/{store['id']}/payments/{pay_id}/check", headers=headers)
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "verified"
    assert ok_res.json()["payment"]["status"] == "verified"
    assert ok_res.json()["invoice"]["status"] == "paid"
    assert db_session.query(Product).filter(Product.id == uuid.UUID(product["id"])).one().stock_qty == 4

    # 4. Duplicate /check poll is idempotent and does not call Khalti or deduct stock again
    dup_res = client.post(f"/api/v1/stores/{store['id']}/payments/{pay_id}/check", headers=headers)
    assert dup_res.status_code == 200
    assert dup_res.json()["status"] == "verified"
    assert dup_res.json()["invoice"]["status"] == "paid"
    assert lookup_count == 1
    assert db_session.query(Product).filter(Product.id == uuid.UUID(product["id"])).one().stock_qty == 4


def test_payment_check_endpoint_returns_terminal_failed_and_expired_states(client, db_session, monkeypatch):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": f"kterm-{uuid.uuid4().hex[:6]}@shop.np", "full_name": "Term Owner", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Term Mart"}, headers=headers).json()
    product = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Khalti Coffee", "unit_price": "100.00", "stock_qty": 5},
        headers=headers,
    ).json()

    cfg = _make_khalti_settings(allow_sim=False)
    monkeypatch.setattr(payment_service, "get_settings", lambda: cfg)

    # Canceled payment
    inv1 = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 1}]},
        headers=headers,
    ).json()
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_TERM_CAN", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_TERM_CAN"},
        ),
    )
    pay1 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": inv1["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_TERM_CAN", "total_amount": 10000, "status": "User canceled"},
        ),
    )
    can_res = client.post(f"/api/v1/stores/{store['id']}/payments/{pay1['id']}/check", headers=headers)
    assert can_res.status_code == 200
    assert can_res.json()["status"] == "failed"
    assert can_res.json()["invoice"] is None

    # Expired payment
    inv2 = client.post(
        f"/api/v1/stores/{store['id']}/invoices",
        json={"items": [{"product_id": product["id"], "qty": 1}]},
        headers=headers,
    ).json()
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_TERM_EXP", "payment_url": "https://test-pay.khalti.com/?pidx=PIDX_TERM_EXP"},
        ),
    )
    pay2 = client.post(
        f"/api/v1/stores/{store['id']}/payments/initiate",
        json={"invoice_id": inv2["id"], "provider": "khalti_test"},
        headers=headers,
    ).json()
    monkeypatch.setattr(
        payment_service.httpx,
        "post",
        lambda *args, **kwargs: _mock_httpx_response(
            200,
            {"pidx": "PIDX_TERM_EXP", "total_amount": 10000, "status": "Expired"},
        ),
    )
    exp_res = client.post(f"/api/v1/stores/{store['id']}/payments/{pay2['id']}/check", headers=headers)
    assert exp_res.status_code == 200
    assert exp_res.json()["status"] == "expired"
    assert exp_res.json()["invoice"] is None
    assert db_session.query(Product).filter(Product.id == uuid.UUID(product["id"])).one().stock_qty == 5
