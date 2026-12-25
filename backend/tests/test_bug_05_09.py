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
