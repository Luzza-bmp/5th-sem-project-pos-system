"""Tests for server-side search, pagination bounds, party summary, stock overflow guards, and global search."""

import uuid

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.accounting import LedgerCategory
from app.models.invoice import Invoice
from app.models.member import Member
from app.models.party import Party
from app.models.product import Product
from app.models.restock import RestockBatch, RestockLine
from app.models.store import Store
from app.models.user import User
from app.schemas.ai import RestockBatchReviewRequest, RestockLineDecision
from app.schemas.common import PG_INT32_MAX
from app.security import create_access_token, hash_password
from app.services.ai_restock_service import review_restock_batch


def _setup_app():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return engine, TestingSession


def _seed_owner_and_store(db):
    user = User(
        email=f"owner-{uuid.uuid4().hex[:6]}@example.com",
        password_hash=hash_password("StrongPass123!"),
        full_name="Owner User",
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    db.flush()

    store = Store(name="Scale Store", currency_code="NPR", theme_color="#d97706")
    db.add(store)
    db.flush()

    db.add(Member(store_id=store.id, user_id=user.id, role="owner", is_active=True))
    db.commit()
    db.refresh(user)
    db.refresh(store)

    token = create_access_token(
        str(user.id),
        extra_claims={"email": user.email, "tv": user.token_version},
    )
    headers = {"Authorization": f"Bearer {token}"}
    return user.id, store.id, headers


def test_all_paginated_routes_enforce_int32_offset_bound():
    """Meta-test: every GET route with an 'offset' query parameter must enforce le <= PG_INT32_MAX."""
    unbounded = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for param in route.dependant.query_params:
            if param.name == "offset":
                le_val = None
                for meta in getattr(param.field_info, "metadata", []):
                    if hasattr(meta, "le"):
                        le_val = meta.le
                if le_val is None or le_val > PG_INT32_MAX:
                    unbounded.append(f"{route.path} (le={le_val})")
    assert unbounded == [], f"Routes with unbounded offset: {unbounded}"


def test_invoices_server_search_filters_and_offset_bound():
    engine, TestingSession = _setup_app()
    try:
        db = TestingSession()
        user_id, store_id, headers = _seed_owner_and_store(db)
        db.add_all(
            [
                Invoice(
                    store_id=store_id,
                    cashier_user_id=user_id,
                    invoice_number="INV-00001",
                    customer_name="Alpha Walkin",
                    status="paid",
                    order_type="sale",
                    subtotal=100,
                    discount=0,
                    total=100,
                ),
                Invoice(
                    store_id=store_id,
                    cashier_user_id=user_id,
                    invoice_number="PUR-00051",
                    customer_name="Himalayan Supply",
                    status="pending",
                    order_type="purchase",
                    subtotal=250,
                    discount=0,
                    total=250,
                ),
                Invoice(
                    store_id=store_id,
                    cashier_user_id=user_id,
                    invoice_number="INV-00052",
                    customer_name="Beta 100% Corp",
                    status="pending_payment",
                    order_type="sale",
                    subtotal=300,
                    discount=0,
                    total=300,
                ),
            ]
        )
        db.commit()
        db.close()

        client = TestClient(app)

        r_q = client.get(f"/api/v1/stores/{store_id}/invoices?q=PUR-00051", headers=headers)
        assert r_q.status_code == 200
        assert [row["invoice_number"] for row in r_q.json()] == ["PUR-00051"]

        r_escape = client.get(f"/api/v1/stores/{store_id}/invoices?q=100%25", headers=headers)
        assert r_escape.status_code == 200
        assert [row["invoice_number"] for row in r_escape.json()] == ["INV-00052"]

        r_pending = client.get(f"/api/v1/stores/{store_id}/invoices?status=pending_payment", headers=headers)
        assert r_pending.status_code == 200
        assert {row["invoice_number"] for row in r_pending.json()} == {"PUR-00051", "INV-00052"}

        r_type = client.get(f"/api/v1/stores/{store_id}/invoices?order_type=purchase", headers=headers)
        assert r_type.status_code == 200
        assert [row["invoice_number"] for row in r_type.json()] == ["PUR-00051"]

        r_overflow = client.get(
            f"/api/v1/stores/{store_id}/invoices?offset={PG_INT32_MAX + 1}",
            headers=headers,
        )
        assert r_overflow.status_code == 422
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_products_downloadable_and_stock_status_filters_and_offset_bounds():
    engine, TestingSession = _setup_app()
    try:
        db = TestingSession()
        _, store_id, headers = _seed_owner_and_store(db)
        db.add_all(
            [
                Product(
                    store_id=store_id,
                    name="Out Item",
                    sku="OUT-1",
                    unit_price=10,
                    stock_qty=0,
                    low_stock_threshold=5,
                    is_active=True,
                ),
                Product(
                    store_id=store_id,
                    name="Low Item",
                    sku="LOW-1",
                    unit_price=20,
                    stock_qty=3,
                    low_stock_threshold=5,
                    is_active=True,
                ),
                Product(
                    store_id=store_id,
                    name="Digital Guide",
                    sku="DIG-1",
                    unit_price=50,
                    stock_qty=50,
                    low_stock_threshold=5,
                    is_active=True,
                    is_downloadable=True,
                    download_url="https://example.com/guide.pdf",
                ),
                Product(
                    store_id=store_id,
                    name="Archived Digital Guide",
                    sku="DIG-2",
                    unit_price=50,
                    stock_qty=50,
                    low_stock_threshold=5,
                    is_active=False,
                    is_downloadable=True,
                    download_url="https://example.com/archived.pdf",
                ),
            ]
        )
        db.commit()
        db.close()

        client = TestClient(app)

        r_out = client.get(f"/api/v1/stores/{store_id}/products?stock_status=out", headers=headers)
        assert r_out.status_code == 200
        assert [p["name"] for p in r_out.json()] == ["Out Item"]

        r_low = client.get(f"/api/v1/stores/{store_id}/products?stock_status=low", headers=headers)
        assert r_low.status_code == 200
        assert [p["name"] for p in r_low.json()] == ["Low Item"]

        r_alert = client.get(f"/api/v1/stores/{store_id}/products?stock_status=alert", headers=headers)
        assert r_alert.status_code == 200
        assert {p["name"] for p in r_alert.json()} == {"Out Item", "Low Item"}

        r_dl = client.get(
            f"/api/v1/stores/{store_id}/products?downloadable_only=true&include_inactive=true",
            headers=headers,
        )
        assert r_dl.status_code == 200
        assert [p["name"] for p in r_dl.json()] == ["Digital Guide"]

        assert (
            client.get(f"/api/v1/stores/{store_id}/products?offset={PG_INT32_MAX + 1}", headers=headers).status_code
            == 422
        )
        assert (
            client.get(
                f"/api/v1/stores/{store_id}/products/movements?offset={PG_INT32_MAX + 1}",
                headers=headers,
            ).status_code
            == 422
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_parties_search_summary_and_text_bounds():
    engine, TestingSession = _setup_app()
    try:
        db = TestingSession()
        _, store_id, headers = _seed_owner_and_store(db)
        db.close()

        client = TestClient(app)

        r_summary = client.get(f"/api/v1/stores/{store_id}/parties/summary", headers=headers)
        assert r_summary.status_code == 200
        assert r_summary.json() == {
            "total_receivable": "0.00",
            "total_payable": "0.00",
            "customer_count": 0,
            "supplier_count": 0,
        }

        db = TestingSession()
        db.add_all(
            [
                Party(
                    store_id=store_id,
                    party_type="customer",
                    name="Asha Kirana",
                    phone="9811111111",
                    email="asha@example.com",
                    receivable_balance=1250.50,
                    payable_balance=0,
                ),
                Party(
                    store_id=store_id,
                    party_type="supplier",
                    name="Himalayan Supply",
                    phone="9800000000",
                    email="supply@example.com",
                    receivable_balance=0,
                    payable_balance=3400.25,
                ),
            ]
        )
        db.commit()
        db.close()

        client = TestClient(app)

        r_summary = client.get(f"/api/v1/stores/{store_id}/parties/summary", headers=headers)
        assert r_summary.status_code == 200
        assert r_summary.json() == {
            "total_receivable": "1250.50",
            "total_payable": "3400.25",
            "customer_count": 1,
            "supplier_count": 1,
        }

        r_search = client.get(f"/api/v1/stores/{store_id}/parties?party_type=customer&q=9811", headers=headers)
        assert r_search.status_code == 200
        assert [p["name"] for p in r_search.json()] == ["Asha Kirana"]

        r_bad_addr = client.post(
            f"/api/v1/stores/{store_id}/parties",
            headers=headers,
            json={"party_type": "supplier", "name": "Long Addr", "address": "x" * 501},
        )
        assert r_bad_addr.status_code == 422

        r_bad_notes = client.post(
            f"/api/v1/stores/{store_id}/parties",
            headers=headers,
            json={"party_type": "supplier", "name": "Long Notes", "notes": "y" * 1001},
        )
        assert r_bad_notes.status_code == 422

        r_bad_cat = client.post(
            f"/api/v1/stores/{store_id}/accounting/categories",
            headers=headers,
            json={"name": "Utilities", "kind": "expense", "description": "z" * 501},
        )
        assert r_bad_cat.status_code == 422
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_stock_increment_int32_overflow_guards_in_purchase_return_and_ai_restock():
    engine, TestingSession = _setup_app()
    try:
        db = TestingSession()
        user_id, store_id, headers = _seed_owner_and_store(db)
        near_max = Product(
            store_id=store_id,
            name="Max Stock Widget",
            sku="MAX-1",
            unit_price=10,
            cost_price=5,
            stock_qty=PG_INT32_MAX - 1,
            low_stock_threshold=5,
            is_active=True,
        )
        db.add(near_max)
        db.flush()

        batch = RestockBatch(
            store_id=store_id,
            created_by_user_id=user_id,
            instruction_text="Add 5 Max Stock Widget",
            status="pending_review",
        )
        db.add(batch)
        db.flush()
        line = RestockLine(
            batch_id=batch.id,
            store_id=store_id,
            raw_item_name="Max Stock Widget",
            requested_qty=5,
            matched_product_id=near_max.id,
            match_confidence=100.0,
            status="pending",
        )
        db.add(line)
        db.commit()
        product_id = near_max.id
        batch_id = batch.id
        line_id = line.id
        db.close()

        client = TestClient(app)

        # 1. Purchase create_invoice rejects stock overflow early with 409
        r_purchase = client.post(
            f"/api/v1/stores/{store_id}/invoices",
            headers=headers,
            json={
                "order_type": "purchase",
                "payment_method": "cash",
                "items": [{"product_id": str(product_id), "qty": 5}],
            },
        )
        assert r_purchase.status_code == 409

        # 2. Sale -> Pay -> Return when stock was raised to PG_INT32_MAX - 1 in the meantime
        r_sale = client.post(
            f"/api/v1/stores/{store_id}/invoices",
            headers=headers,
            json={"order_type": "sale", "payment_method": "cash", "items": [{"product_id": str(product_id), "qty": 2}]},
        )
        assert r_sale.status_code == 201
        inv_id = r_sale.json()["id"]
        r_init = client.post(
            f"/api/v1/stores/{store_id}/payments/initiate",
            headers=headers,
            json={"invoice_id": inv_id, "provider": "cash"},
        )
        assert r_init.status_code == 201
        r_ver = client.post(
            f"/api/v1/stores/{store_id}/payments/verify",
            headers=headers,
            json={"provider_ref": r_init.json()["provider_ref"], "paid_amount": "20.00"},
        )
        assert r_ver.status_code == 200
        r_fin = client.post(f"/api/v1/stores/{store_id}/invoices/{inv_id}/finalize", headers=headers)
        assert r_fin.status_code == 200

        r_adj = client.post(
            f"/api/v1/stores/{store_id}/products/{product_id}/adjust-stock",
            headers=headers,
            json={"delta_qty": 2, "note": "Manual top-up"},
        )
        assert r_adj.status_code == 200

        r_ret = client.post(
            f"/api/v1/stores/{store_id}/invoices/{inv_id}/return",
            headers=headers,
            json={"reason": "Customer returned"},
        )
        assert r_ret.status_code == 409

        # 3. AI restock approval rejects overflow with 409
        db2 = TestingSession()
        try:
            import pytest
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc_info:
                review_restock_batch(
                    db2,
                    store_id=store_id,
                    batch_id=batch_id,
                    reviewer_user_id=user_id,
                    payload=RestockBatchReviewRequest(
                        decisions=[RestockLineDecision(line_id=line_id, action="approve", final_quantity=5)]
                    ),
                )
            assert exc_info.value.status_code == 409
        finally:
            db2.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_global_search_deterministic_ordering():
    engine, TestingSession = _setup_app()
    try:
        db = TestingSession()
        _, store_id, headers = _seed_owner_and_store(db)
        db.add_all(
            [
                Product(store_id=store_id, name="Zebra Tea", sku="T-2", unit_price=10, stock_qty=5),
                Product(store_id=store_id, name="Alpha Tea", sku="T-1", unit_price=10, stock_qty=5),
                Party(store_id=store_id, party_type="supplier", name="Zeta Tea Traders"),
                Party(store_id=store_id, party_type="customer", name="Beta Tea House"),
            ]
        )
        db.commit()
        db.close()

        client = TestClient(app)
        res = client.get(f"/api/v1/stores/{store_id}/search?q=Tea", headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert [p["name"] for p in body["products"]] == ["Alpha Tea", "Zebra Tea"]
        assert [pt["name"] for pt in body["parties"]] == ["Beta Tea House", "Zeta Tea Traders"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
