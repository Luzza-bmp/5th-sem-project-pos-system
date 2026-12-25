"""Regression tests for BUG-05, BUG-06, BUG-07, BUG-08, and BUG-09."""

import json
import uuid

from app.dependencies import resolve_member_permissions
from app.models.accounting import CashAccount, LedgerCategory
from app.models.member import StockMember
from app.models.user import User


def _register_and_create_store(client, email: str, password: str = "StrongPass123"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Test Owner", "password": password},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    refresh = reg.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {token}"}
    store_res = client.post(
        "/api/v1/stores",
        headers=headers,
        json={"name": "Regression Mart", "theme_color": "#D81B60", "currency_code": "NPR"},
    )
    assert store_res.status_code == 201
    return token, refresh, headers, store_res.json()["id"], reg.json()["user"]["id"]


def test_bug05_url_scheme_validation_blocks_xss_and_allows_safe_urls(client):
    _, _, headers, store_id, _ = _register_and_create_store(client, "bug05@pasaley.np")

    # javascript: in download_url -> 422
    bad_dl = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": "Bad Download",
            "unit_price": "10.00",
            "is_downloadable": True,
            "download_url": "javascript:alert(1)",
        },
    )
    assert bad_dl.status_code == 422

    # data:text/html and data:image/svg+xml in photo_url -> 422
    for bad_photo in ("javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "data:image/svg+xml;base64,PHN2Zz4="):
        res = client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": "Bad Photo", "unit_price": "10.00", "photo_url": bad_photo},
        )
        assert res.status_code == 422

    # javascript: in store_photo_url -> 422
    bad_store = client.patch(
        f"/api/v1/stores/{store_id}",
        headers=headers,
        json={"store_photo_url": "javascript:alert(document.cookie)"},
    )
    assert bad_store.status_code == 422

    # Valid https:// and raster data:image/png;base64,... -> 201
    good_prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": "Good Digital Product",
            "unit_price": "25.00",
            "is_downloadable": True,
            "download_url": "https://cdn.example.com/file.pdf",
            "photo_url": "data:image/png;base64,iVBORw0KGgo=",
        },
    )
    assert good_prod.status_code == 201
    assert good_prod.json()["download_url"] == "https://cdn.example.com/file.pdf"


def test_bug06_duplicate_sku_and_csv_validation_never_crash_500(client):
    _, _, headers, store_id, _ = _register_and_create_store(client, "bug06@pasaley.np")

    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Wai Wai", "sku": "WAI-01", "unit_price": "20.00"},
    )
    assert p1.status_code == 201

    # Duplicate SKU on create -> 409 Conflict
    p_dup = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Wai Wai Copy", "sku": "WAI-01", "unit_price": "20.00"},
    )
    assert p_dup.status_code == 409

    # Two products with whitespace-only SKUs normalize to NULL (no unique conflict)
    p2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Blank One", "sku": "   ", "unit_price": "10.00"},
    )
    p3 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Blank Two", "sku": "", "unit_price": "15.00"},
    )
    assert p2.status_code == 201 and p2.json()["sku"] is None
    assert p3.status_code == 201 and p3.json()["sku"] is None

    # Updating p2 to duplicate SKU -> 409 Conflict
    upd_dup = client.patch(
        f"/api/v1/stores/{store_id}/products/{p2.json()['id']}",
        headers=headers,
        json={"sku": "WAI-01"},
    )
    assert upd_dup.status_code == 409

    # CSV import with negative price, negative stock, NaN, and duplicate in-batch SKU -> 200 with row errors
    csv_res = client.post(
        f"/api/v1/stores/{store_id}/products/import-csv",
        headers=headers,
        json={
            "csv_text": (
                "name,sku,unit_price,cost_price,stock_qty\n"
                "BadPrice,BAD-1,-10,5,5\n"
                "BadStock,BAD-2,10,5,-3\n"
                "NanPrice,BAD-3,NaN,5,5\n"
                "GoodOne,DUP-1,10,5,5\n"
                "DupInCsv,DUP-1,12,6,2\n"
            )
        },
    )
    assert csv_res.status_code == 200
    body = csv_res.json()
    assert body["created"] == 1
    assert len(body["errors"]) == 4


def test_bug07_accounting_defaults_never_duplicate(client, db_session):
    _, _, headers, store_id, _ = _register_and_create_store(client, "bug07@pasaley.np")

    # Call endpoints multiple times
    for _ in range(3):
        assert client.get(f"/api/v1/stores/{store_id}/accounting/categories", headers=headers).status_code == 200
        assert client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).status_code == 200
        assert client.get(f"/api/v1/stores/{store_id}/accounting/statement", headers=headers).status_code == 200

    cats = client.get(f"/api/v1/stores/{store_id}/accounting/categories", headers=headers).json()
    accs = client.get(f"/api/v1/stores/{store_id}/accounting/accounts", headers=headers).json()
    assert len(accs) == 1
    assert len(cats) == 5

    # Duplicate manual account/category -> 409
    dup_acc = client.post(
        f"/api/v1/stores/{store_id}/accounting/accounts",
        headers=headers,
        json={"name": "Main Cash Drawer", "account_type": "cash", "balance": "0"},
    )
    assert dup_acc.status_code == 409
    assert db_session.query(CashAccount).count() == 1
    assert db_session.query(LedgerCategory).count() == 5
