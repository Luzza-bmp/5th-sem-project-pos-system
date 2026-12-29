from decimal import Decimal


def _register_and_create_store(client, email: str = "boundary@pasaley.np", store_name: str = "Boundary Mart"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Boundary Owner", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", headers=headers, json={"name": store_name})
    assert store.status_code == 201
    return headers, store.json()["id"]


def test_h06_patch_party_rejects_explicit_null_for_non_nullable_fields_and_allows_nullable(client):
    headers, store_id = _register_and_create_store(client, email="h06@pasaley.np")
    create_res = client.post(
        f"/api/v1/stores/{store_id}/parties",
        headers=headers,
        json={
            "party_type": "customer",
            "name": "Himalayan Traders",
            "phone": "9800000001",
            "email": "himalayan@example.com",
            "address": "Kathmandu",
            "notes": "VIP",
            "opening_balance": "100.00",
            "receivable_balance": "250.00",
            "payable_balance": "0.00",
        },
    )
    assert create_res.status_code == 201
    party_id = create_res.json()["id"]

    # Non-nullable fields must return 422 on explicit null
    for field in ("name", "opening_balance", "receivable_balance", "payable_balance"):
        res = client.patch(
            f"/api/v1/stores/{store_id}/parties/{party_id}",
            headers=headers,
            json={field: None},
        )
        assert res.status_code == 422, f"Expected 422 when {field}=null, got {res.status_code}"

    # Nullable fields can be cleared via explicit null, and name is stripped
    clear_res = client.patch(
        f"/api/v1/stores/{store_id}/parties/{party_id}",
        headers=headers,
        json={
            "name": "  Updated Traders  ",
            "phone": None,
            "email": None,
            "address": None,
            "notes": None,
        },
    )
    assert clear_res.status_code == 200
    body = clear_res.json()
    assert body["name"] == "Updated Traders"
    assert body["phone"] is None
    assert body["email"] is None
    assert body["address"] is None
    assert body["notes"] is None
    assert Decimal(body["opening_balance"]) == Decimal("100.00")
    assert Decimal(body["receivable_balance"]) == Decimal("250.00")


def test_m07_store_and_member_validation_boundaries(client):
    headers, store_id = _register_and_create_store(client, email="m07store@pasaley.np")

    # Whitespace-only store names rejected
    assert client.post("/api/v1/stores", headers=headers, json={"name": "   "}).status_code == 422
    assert client.patch(f"/api/v1/stores/{store_id}", headers=headers, json={"name": "   "}).status_code == 422

    # Explicit null for non-nullable store fields rejected
    for field in ("name", "theme_color", "currency_code", "tax_rate", "is_tax_inclusive", "setup_completed"):
        res = client.patch(f"/api/v1/stores/{store_id}", headers=headers, json={field: None})
        assert res.status_code == 422, f"Expected 422 for store {field}=null, got {res.status_code}"

    # tax_rate Numeric(5, 2) precision
    assert client.patch(f"/api/v1/stores/{store_id}", headers=headers, json={"tax_rate": "13.125"}).status_code == 422

    # salary_amount Numeric(12, 2) bounds
    members = client.get(f"/api/v1/stores/{store_id}/members", headers=headers).json()
    owner_member_id = members[0]["id"]
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/members/{owner_member_id}",
            headers=headers,
            json={"role": "owner", "is_active": True, "salary_amount": "10000000000.00"},
        ).status_code
        == 422
    )

    # Whitespace-only invite token rejected
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            headers=headers,
            json={"token": "            "},
        ).status_code
        == 422
    )


def test_m07_pos_products_and_stock_count_boundaries(client):
    headers, store_id = _register_and_create_store(client, email="m07pos@pasaley.np")

    # Whitespace-only product fields rejected
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": "   ", "unit_price": "10.00"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": "Valid", "category": "   ", "unit_price": "10.00"},
        ).status_code
        == 422
    )

    # 32-bit int and Numeric(12, 2) bounds on product
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": "OverflowQty", "unit_price": "10.00", "stock_qty": 2_147_483_648},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/products",
            headers=headers,
            json={"name": "OverflowPrice", "unit_price": "10000000000.00"},
        ).status_code
        == 422
    )

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Rice 5kg", "unit_price": "500.00", "stock_qty": 10},
    ).json()

    # Stock count whitespace title & 32-bit overflow
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/products/stock-counts",
            headers=headers,
            json={"title": "   ", "items": [{"product_id": prod["id"], "counted_qty": 5}]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/products/stock-counts",
            headers=headers,
            json={"title": "Audit", "items": [{"product_id": prod["id"], "counted_qty": 2_147_483_648}]},
        ).status_code
        == 422
    )

    # POS invoice custom item whitespace name, whitespace payment_method, whitespace return reason, whitespace provider_ref
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            headers=headers,
            json={"custom_items": [{"name": "   ", "qty": 1, "unit_price": "50.00"}]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            headers=headers,
            json={"payment_method": "   ", "items": [{"product_id": prod["id"], "qty": 1}]},
        ).status_code
        == 422
    )

    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
    ).json()
    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": inv["id"], "provider": "cash"},
    ).json()
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/payments/verify",
            headers=headers,
            json={"provider_ref": "   ", "paid_amount": pay["amount"]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/payments/verify",
            headers=headers,
            json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"], "simulate_outcome": "success"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{inv['id']}/return",
            headers=headers,
            json={"reason": "   "},
        ).status_code
        == 422
    )


def test_m07_parties_devices_and_accounting_boundaries(client):
    headers, store_id = _register_and_create_store(client, email="m07ops@pasaley.np")

    # Parties whitespace & Numeric(12, 2) bounds
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/parties",
            headers=headers,
            json={"party_type": "supplier", "name": "   "},
        ).status_code
        == 422
    )
    for bad_bal in ("10000000000.00", "-10000000000.00", "10.123"):
        assert (
            client.post(
                f"/api/v1/stores/{store_id}/parties",
                headers=headers,
                json={"party_type": "customer", "name": "BadBal", "opening_balance": bad_bal},
            ).status_code
            == 422
        )
    # Valid negative opening_balance succeeds
    ok_party = client.post(
        f"/api/v1/stores/{store_id}/parties",
        headers=headers,
        json={"party_type": "customer", "name": "Credit Customer", "opening_balance": "-500.25"},
    )
    assert ok_party.status_code == 201
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/parties/{ok_party.json()['id']}",
            headers=headers,
            json={"name": "   "},
        ).status_code
        == 422
    )

    # Devices whitespace & search whitespace & audit extreme page
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/devices",
            headers=headers,
            json={"device_name": "   "},
        ).status_code
        == 422
    )
    assert client.get(f"/api/v1/stores/{store_id}/search?q=%20%20%20", headers=headers).status_code == 422
    assert client.get(f"/api/v1/stores/{store_id}/audit?page=2147483648", headers=headers).status_code == 422

    # Accounting whitespace & Numeric(12, 2) bounds & balance overflow
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/accounting/categories",
            headers=headers,
            json={"name": "   ", "kind": "expense"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/accounting/accounts",
            headers=headers,
            json={"name": "   "},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/accounting/accounts",
            headers=headers,
            json={"name": "Overflow Vault", "balance": "10000000000.00"},
        ).status_code
        == 422
    )
    acc = client.post(
        f"/api/v1/stores/{store_id}/accounting/accounts",
        headers=headers,
        json={"name": "Near Limit Vault", "balance": "9999999999.00"},
    )
    assert acc.status_code == 201
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/accounting/entries",
            headers=headers,
            json={"entry_type": "income", "amount": "10.00", "description": "   "},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/accounting/entries",
            headers=headers,
            json={
                "entry_type": "income",
                "cash_account_id": acc.json()["id"],
                "amount": "5.00",
                "description": "Overflowing deposit",
            },
        ).status_code
        == 422
    )


def test_m09_search_excludes_archived_products_and_includes_restored(client):
    headers, store_id = _register_and_create_store(client, email="m09@pasaley.np")
    p1 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Mustang Apple Active", "unit_price": "250.00"},
    ).json()
    p2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "Mustang Apple Archived", "unit_price": "260.00"},
    ).json()

    # Archive p2
    assert client.delete(f"/api/v1/stores/{store_id}/products/{p2['id']}", headers=headers).status_code == 200

    res = client.get(f"/api/v1/stores/{store_id}/search?q=Mustang", headers=headers)
    assert res.status_code == 200
    found_ids = [item["id"] for item in res.json()["products"]]
    assert p1["id"] in found_ids
    assert p2["id"] not in found_ids

    # Restore p2 and verify it reappears
    assert client.post(f"/api/v1/stores/{store_id}/products/{p2['id']}/restore", headers=headers).status_code == 200
    res_after = client.get(f"/api/v1/stores/{store_id}/search?q=Mustang", headers=headers)
    assert res_after.status_code == 200
    found_ids_after = [item["id"] for item in res_after.json()["products"]]
    assert p1["id"] in found_ids_after
    assert p2["id"] in found_ids_after


def test_l07_list_parties_pagination_and_bounds(client):
    headers, store_id = _register_and_create_store(client, email="l07@pasaley.np")
    created_ids = []
    for name in ("Alpha", "Bravo", "Bravo", "Charlie", "Delta"):
        res = client.post(
            f"/api/v1/stores/{store_id}/parties",
            headers=headers,
            json={"party_type": "customer", "name": name},
        )
        assert res.status_code == 201
        created_ids.append(res.json()["id"])

    page1 = client.get(f"/api/v1/stores/{store_id}/parties?limit=2&offset=0", headers=headers)
    page2 = client.get(f"/api/v1/stores/{store_id}/parties?limit=2&offset=2", headers=headers)
    page3 = client.get(f"/api/v1/stores/{store_id}/parties?limit=2&offset=4", headers=headers)
    assert page1.status_code == 200
    assert page2.status_code == 200
    assert page3.status_code == 200
    assert len(page1.json()) == 2
    assert len(page2.json()) == 2
    assert len(page3.json()) == 1

    all_paged = page1.json() + page2.json() + page3.json()
    assert [p["id"] for p in all_paged] == [
        p["id"]
        for p in sorted(all_paged, key=lambda item: (item["name"], item["id"]))
    ]
    assert set(p["id"] for p in all_paged) == set(created_ids)

    # Boundary rejections
    assert client.get(f"/api/v1/stores/{store_id}/parties?limit=0", headers=headers).status_code == 422
    assert client.get(f"/api/v1/stores/{store_id}/parties?limit=501", headers=headers).status_code == 422
    assert client.get(f"/api/v1/stores/{store_id}/parties?offset=-1", headers=headers).status_code == 422
    assert client.get(f"/api/v1/stores/{store_id}/parties?offset=2147483648", headers=headers).status_code == 422


def test_search_and_audit_escape_like_wildcards_and_audit_tie_breaker(client, db_session):
    from datetime import datetime, timezone
    import uuid
    from app.models.operations import AuditEvent

    headers, store_id = _register_and_create_store(client, email="wild@pasaley.np")
    p_percent = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "100% Pure Honey", "sku": "HNY-1", "category": "Food", "unit_type": "pcs", "unit_price": "200.00", "cost_price": "100.00", "stock_qty": 5},
    )
    p_plain = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={"name": "100Pure Sugar", "sku": "SUG-1", "category": "Food", "unit_type": "pcs", "unit_price": "80.00", "cost_price": "50.00", "stock_qty": 5},
    )
    assert p_percent.status_code == 201 and p_plain.status_code == 201

    search_pct = client.get(f"/api/v1/stores/{store_id}/search?q=100%25", headers=headers)
    assert search_pct.status_code == 200
    names = [p["name"] for p in search_pct.json()["products"]]
    assert names == ["100% Pure Honey"]

    # Audit events with identical created_at paginate deterministically via id tie-breaker
    ts = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)
    for i in range(4):
        db_session.add(
            AuditEvent(
                store_id=uuid.UUID(store_id),
                actor_name="Owner",
                device_name="POS_100%",
                action="test.event",
                entity_type="test",
                summary=f"Evt {i}",
                created_at=ts,
            )
        )
    db_session.add(
        AuditEvent(
            store_id=uuid.UUID(store_id),
            actor_name="Owner",
            device_name="POSX1000",
            action="test.event",
            entity_type="test",
            summary="Other device",
            created_at=ts,
        )
    )
    db_session.commit()

    # Wildcard escaping on ?device=POS_100%
    filtered = client.get(f"/api/v1/stores/{store_id}/audit?device=POS_100%25", headers=headers)
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 4

    # Whitespace-only ?device= is treated as empty (returns all 5)
    blank_dev = client.get(f"/api/v1/stores/{store_id}/audit?device=%20%20%20", headers=headers)
    assert blank_dev.status_code == 200
    assert blank_dev.json()["total"] >= 5

    # Deterministic page 1 + page 2 without overlap
    pg1 = client.get(f"/api/v1/stores/{store_id}/audit?device=POS_100%25&page=1&limit=2", headers=headers).json()["items"]
    pg2 = client.get(f"/api/v1/stores/{store_id}/audit?device=POS_100%25&page=2&limit=2", headers=headers).json()["items"]
    ids1 = {x["id"] for x in pg1}
    ids2 = {x["id"] for x in pg2}
    assert len(ids1) == 2 and len(ids2) == 2 and ids1.isdisjoint(ids2)


def test_party_email_validation_and_store_optional_trimming(client):
    headers, store_id = _register_and_create_store(client, email="partyemail@pasaley.np")

    bad_party = client.post(
        f"/api/v1/stores/{store_id}/parties",
        headers=headers,
        json={"party_type": "customer", "name": "Bad Email", "email": "not-an-email"},
    )
    assert bad_party.status_code == 422

    blank_email_party = client.post(
        f"/api/v1/stores/{store_id}/parties",
        headers=headers,
        json={"party_type": "customer", "name": "Trimmed Party", "phone": "  9800000000  ", "email": "   "},
    )
    assert blank_email_party.status_code == 201
    assert blank_email_party.json()["email"] is None
    assert blank_email_party.json()["phone"] == "9800000000"

    party_id = blank_email_party.json()["id"]
    bad_patch = client.patch(
        f"/api/v1/stores/{store_id}/parties/{party_id}",
        headers=headers,
        json={"email": "invalid@@example"},
    )
    assert bad_patch.status_code == 422

    good_patch = client.patch(
        f"/api/v1/stores/{store_id}/parties/{party_id}",
        headers=headers,
        json={"email": "  valid@example.com  "},
    )
    assert good_patch.status_code == 200
    assert good_patch.json()["email"] == "valid@example.com"

    # create_store trims optional fields and converts whitespace-only to None
    new_store = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "  Trimmed Mart  ",
            "theme_color": "#1E88E5",
            "currency_code": "NPR",
            "address": "   ",
            "phone": "  01-555000  ",
            "business_category": "  Grocery  ",
        },
    )
    assert new_store.status_code == 201
    assert new_store.json()["name"] == "Trimmed Mart"
    assert new_store.json()["address"] is None
    assert new_store.json()["phone"] == "01-555000"
    assert new_store.json()["business_category"] == "Grocery"


def test_accept_invite_clears_custom_permissions_on_role_change_and_handles_integrity_error(client, db_session, monkeypatch):
    import uuid
    from sqlalchemy.exc import IntegrityError
    from app.models.member import Member

    owner_headers, store_id = _register_and_create_store(client, email="invclear-owner@pasaley.np")
    staff_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "invclear-staff@pasaley.np", "full_name": "Staff User", "password": "StrongPassword123"},
    )
    assert staff_reg.status_code == 201
    staff_headers = {"Authorization": f"Bearer {staff_reg.json()['access_token']}"}
    staff_user_id = staff_reg.json()["user"]["id"]

    # Invite as cashier and accept
    inv1 = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "invclear-staff@pasaley.np", "role": "cashier"},
    )
    assert inv1.status_code == 201
    acc1 = client.post(
        "/api/v1/stores/invites/accept",
        headers=staff_headers,
        json={"token": inv1.json()["invite_token"]},
    )
    assert acc1.status_code == 200

    # Grant custom permission while cashier
    member = db_session.query(Member).filter(Member.store_id == uuid.UUID(store_id), Member.user_id == uuid.UUID(staff_user_id)).first()
    assert member is not None
    patch = client.patch(
        f"/api/v1/stores/{store_id}/members/{member.id}",
        headers=owner_headers,
        json={"role": "cashier", "is_active": True, "custom_permissions": ["audit:read"]},
    )
    assert patch.status_code == 200

    # Invite same user as manager -> accepting must clear stale custom_permissions_json
    inv2 = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "invclear-staff@pasaley.np", "role": "manager"},
    )
    assert inv2.status_code == 201
    acc2 = client.post(
        "/api/v1/stores/invites/accept",
        headers=staff_headers,
        json={"token": inv2.json()["invite_token"]},
    )
    assert acc2.status_code == 200
    db_session.refresh(member)
    assert member.role == "manager"
    assert member.custom_permissions_json == "[]"

    # Concurrent IntegrityError on accept_invite returns 409 cleanly
    inv3 = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": "invclear-staff@pasaley.np", "role": "cashier"},
    )
    assert inv3.status_code == 201
    orig_commit = db_session.commit

    def _boom_commit():
        raise IntegrityError("stmt", {}, Exception("duplicate key"))

    monkeypatch.setattr(db_session, "commit", _boom_commit)
    conflict = client.post(
        "/api/v1/stores/invites/accept",
        headers=staff_headers,
        json={"token": inv3.json()["invite_token"]},
    )
    monkeypatch.setattr(db_session, "commit", orig_commit)
    assert conflict.status_code == 409
