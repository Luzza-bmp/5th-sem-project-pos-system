import uuid
from decimal import Decimal
from unittest.mock import patch

from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.stock_movement import StockMovement


def _register_and_token(client, email: str, name: str) -> str:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "Password123!"},
    )
    assert res.status_code == 201
    return res.json()["access_token"]


def _setup_store_product_and_staff(client):
    owner_token = _register_and_token(client, "integrity-owner@shop.np", "Owner")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    store = client.post(
        "/api/v1/stores",
        json={"name": "Integrity Mart"},
        headers=owner_headers,
    ).json()
    store_id = store["id"]

    prod = client.post(
        f"/api/v1/stores/{store_id}/products",
        json={"name": "Basmati Rice", "unit_price": "200.00", "cost_price": "150.00", "stock_qty": 10},
        headers=owner_headers,
    ).json()

    cashier_token = _register_and_token(client, "integrity-cashier@shop.np", "Cashier")
    invite = client.post(
        f"/api/v1/stores/{store_id}/invites",
        json={"email": "integrity-cashier@shop.np", "role": "cashier"},
        headers=owner_headers,
    ).json()
    assert (
        client.post(
            "/api/v1/stores/invites/accept",
            json={"token": invite["invite_token"]},
            headers={"Authorization": f"Bearer {cashier_token}"},
        ).status_code
        == 200
    )
    cashier_headers = {"Authorization": f"Bearer {cashier_token}"}
    members = client.get(f"/api/v1/stores/{store_id}/members", headers=owner_headers).json()
    cashier_member = next(m for m in members if m["email"] == "integrity-cashier@shop.np")
    return owner_headers, cashier_headers, store_id, prod, cashier_member["id"]


def _pay_and_verify(client, headers, store_id: str, invoice_id: str, amount: str) -> dict:
    init_res = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": invoice_id, "provider": "cash"},
        headers=headers,
    )
    assert init_res.status_code == 201
    pay = init_res.json()
    ver_res = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        json={"provider_ref": pay["provider_ref"], "paid_amount": amount, "simulate_outcome": "success"},
        headers=headers,
    )
    assert ver_res.status_code == 200
    return ver_res.json()


def test_invoice_state_machine_and_pending_payment_void(client, db_session):
    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)

    # 1. Draft invoice cannot be returned (/return only allowed on paid)
    draft_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    ).json()
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{draft_inv['id']}/return",
            json={"reason": "Not paid yet"},
            headers=owner_headers,
        ).status_code
        == 409
    )

    # 2. Pending payment invoice cannot be returned, but can be voided (marking initiated payment failed)
    init_res = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": draft_inv["id"], "provider": "cash"},
        headers=owner_headers,
    )
    assert init_res.status_code == 201
    payment_id = uuid.UUID(init_res.json()["id"])

    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{draft_inv['id']}/return",
            json={"reason": "Pending payment"},
            headers=owner_headers,
        ).status_code
        == 409
    )
    void_res = client.post(
        f"/api/v1/stores/{store_id}/invoices/{draft_inv['id']}/void",
        headers=owner_headers,
    )
    assert void_res.status_code == 200
    assert void_res.json()["status"] == "cancelled"

    payment_row = db_session.get(Payment, payment_id)
    assert payment_row is not None
    assert payment_row.status == "failed"

    # Idempotent repeat void returns 200
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{draft_inv['id']}/void",
            headers=owner_headers,
        ).status_code
        == 200
    )

    # Cancelled invoice cannot transition to refunded or be finalized
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{draft_inv['id']}/return",
            json={"reason": "Try return cancelled"},
            headers=owner_headers,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{draft_inv['id']}/finalize",
            headers=owner_headers,
        ).status_code
        == 409
    )

    # 3. Paid invoice -> returned -> cannot be voided or finalized
    paid_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 2}]},
        headers=owner_headers,
    ).json()
    _pay_and_verify(client, owner_headers, store_id, paid_inv["id"], paid_inv["total"])

    ret_res = client.post(
        f"/api/v1/stores/{store_id}/invoices/{paid_inv['id']}/return",
        json={"reason": "Customer returned items"},
        headers=owner_headers,
    )
    assert ret_res.status_code == 200
    assert ret_res.json()["status"] == "refunded"

    # Idempotent repeat return returns 200 without double-restoring stock
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv['id']}/return",
            json={"reason": "Duplicate return"},
            headers=owner_headers,
        ).status_code
        == 200
    )
    products_after = client.get(f"/api/v1/stores/{store_id}/products", headers=owner_headers).json()
    assert products_after[0]["stock_qty"] == 10

    # Refunded invoice cannot transition to cancelled or be finalized
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv['id']}/void",
            headers=owner_headers,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{paid_inv['id']}/finalize",
            headers=owner_headers,
        ).status_code
        == 409
    )


def test_paid_purchase_reversal_blocks_negative_stock_and_succeeds_when_sufficient(client, db_session):
    owner_headers, _, store_id, prod1, _ = _setup_store_product_and_staff(client)
    prod2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        json={"name": "Lentils", "unit_price": "150.00", "cost_price": "100.00", "stock_qty": 0},
        headers=owner_headers,
    ).json()

    # Purchase 5 units of prod1 (10 -> 15) and 4 units of prod2 (0 -> 4)
    pur_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "order_type": "purchase",
            "items": [
                {"product_id": prod1["id"], "qty": 5},
                {"product_id": prod2["id"], "qty": 4},
            ],
        },
        headers=owner_headers,
    ).json()
    _pay_and_verify(client, owner_headers, store_id, pur_inv["id"], pur_inv["total"])

    # Sell 2 units of prod2 (4 -> 2), making full reversal of pur_inv impossible
    sale_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod2["id"], "qty": 2}]},
        headers=owner_headers,
    ).json()
    _pay_and_verify(client, owner_headers, store_id, sale_inv["id"], sale_inv["total"])

    # Voiding or returning pur_inv must return 409 Conflict and leave BOTH products untouched
    ret_fail = client.post(
        f"/api/v1/stores/{store_id}/invoices/{pur_inv['id']}/return",
        json={"reason": "Supplier return"},
        headers=owner_headers,
    )
    assert ret_fail.status_code == 409

    void_fail = client.post(
        f"/api/v1/stores/{store_id}/invoices/{pur_inv['id']}/void",
        headers=owner_headers,
    )
    assert void_fail.status_code == 409

    products = {p["id"]: p for p in client.get(f"/api/v1/stores/{store_id}/products", headers=owner_headers).json()}
    assert products[prod1["id"]]["stock_qty"] == 15
    assert products[prod2["id"]]["stock_qty"] == 2

    # A smaller purchase on prod2 (qty 2) can be reversed cleanly -> stock 2 -> 0
    small_pur = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"order_type": "purchase", "items": [{"product_id": prod2["id"], "qty": 2}]},
        headers=owner_headers,
    ).json()
    _pay_and_verify(client, owner_headers, store_id, small_pur["id"], small_pur["total"])

    ret_ok = client.post(
        f"/api/v1/stores/{store_id}/invoices/{small_pur['id']}/return",
        json={"reason": "Damaged batch"},
        headers=owner_headers,
    )
    assert ret_ok.status_code == 200
    assert ret_ok.json()["status"] == "refunded"

    products_after = {
        p["id"]: p for p in client.get(f"/api/v1/stores/{store_id}/products", headers=owner_headers).json()
    }
    assert products_after[prod2["id"]]["stock_qty"] == 2

    # Verify StockMovement balance_after reflects post-update stock (4 -> 2), not stale pre-update stock
    movement = (
        db_session.query(StockMovement)
        .filter(
            StockMovement.reference_id == uuid.UUID(small_pur["id"]),
            StockMovement.movement_type == "return",
        )
        .one()
    )
    assert movement.delta_qty == -2
    assert movement.balance_after == 2


def test_cross_tenant_party_id_validation(client):
    owner_a_headers, _, store_a_id, prod_a, _ = _setup_store_product_and_staff(client)
    owner_b_token = _register_and_token(client, "party-owner-b@shop.np", "Owner B")
    owner_b_headers = {"Authorization": f"Bearer {owner_b_token}"}
    store_b_id = client.post("/api/v1/stores", json={"name": "Store B"}, headers=owner_b_headers).json()["id"]

    party_a = client.post(
        f"/api/v1/stores/{store_a_id}/parties",
        json={"party_type": "customer", "name": "Store A Customer"},
        headers=owner_a_headers,
    ).json()
    party_b = client.post(
        f"/api/v1/stores/{store_b_id}/parties",
        json={"party_type": "customer", "name": "Store B Customer"},
        headers=owner_b_headers,
    ).json()

    # Cross-store party_id -> 404
    cross_res = client.post(
        f"/api/v1/stores/{store_a_id}/invoices",
        json={"party_id": party_b["id"], "items": [{"product_id": prod_a["id"], "qty": 1}]},
        headers=owner_a_headers,
    )
    assert cross_res.status_code == 404

    # Non-existent UUID -> 404
    missing_res = client.post(
        f"/api/v1/stores/{store_a_id}/invoices",
        json={"party_id": str(uuid.uuid4()), "items": [{"product_id": prod_a["id"], "qty": 1}]},
        headers=owner_a_headers,
    )
    assert missing_res.status_code == 404

    # Malformed UUID -> 422
    bad_uuid_res = client.post(
        f"/api/v1/stores/{store_a_id}/invoices",
        json={"party_id": "not-a-uuid", "items": [{"product_id": prod_a["id"], "qty": 1}]},
        headers=owner_a_headers,
    )
    assert bad_uuid_res.status_code == 422

    # Same-store party_id -> 201
    ok_res = client.post(
        f"/api/v1/stores/{store_a_id}/invoices",
        json={"party_id": party_a["id"], "items": [{"product_id": prod_a["id"], "qty": 1}]},
        headers=owner_a_headers,
    )
    assert ok_res.status_code == 201
    assert ok_res.json()["party_id"] == party_a["id"]


def test_cashier_rbac_on_create_invoice(client):
    owner_headers, cashier_headers, store_id, prod, cashier_member_id = _setup_store_product_and_staff(client)

    # Standard cashier blocked from purchase orders, tax_rate override, and discount > 0
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"order_type": "purchase", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"tax_rate": "0.00", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"discount": "10.00", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 403
    )

    # Standard cashier can create normal sale with discount=0 and no tax_rate override
    ok_sale = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"discount": "0.00", "items": [{"product_id": prod["id"], "qty": 1}]},
        headers=cashier_headers,
    )
    assert ok_sale.status_code == 201

    # Granting product:write allows purchase orders, but still blocks tax_rate/discount overrides
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/members/{cashier_member_id}",
            json={"role": "cashier", "custom_permissions": ["product:write"]},
            headers=owner_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"order_type": "purchase", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"discount": "10.00", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 403
    )

    # Granting orders:manage allows tax_rate and discount overrides, but not purchase orders
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/members/{cashier_member_id}",
            json={"role": "cashier", "custom_permissions": ["orders:manage"]},
            headers=owner_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"discount": "10.00", "tax_rate": "5.00", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"order_type": "purchase", "items": [{"product_id": prod["id"], "qty": 1}]},
            headers=cashier_headers,
        ).status_code
        == 403
    )


def test_immutable_financials_on_patch_invoice(client):
    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)

    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 2}]},
        headers=owner_headers,
    ).json()

    # Draft invoice allows discount edit
    draft_edit = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
        json={"discount": "20.00", "notes": "Draft note"},
        headers=owner_headers,
    )
    assert draft_edit.status_code == 200
    assert Decimal(draft_edit.json()["total"]) == Decimal("380.00")

    # Initiate payment -> pending_payment: discount edit blocked (409), metadata edit allowed (200)
    pay = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": inv["id"], "provider": "cash"},
        headers=owner_headers,
    ).json()
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
            json={"discount": "50.00"},
            headers=owner_headers,
        ).status_code
        == 409
    )
    pending_meta = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
        json={"customer_name": "Pending Customer", "notes": "Updated while pending"},
        headers=owner_headers,
    )
    assert pending_meta.status_code == 200
    assert pending_meta.json()["customer_name"] == "Pending Customer"
    assert Decimal(pending_meta.json()["total"]) == Decimal("380.00")

    # Verify payment -> paid: discount edit blocked (409), metadata edit allowed (200)
    ver = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        json={"provider_ref": pay["provider_ref"], "paid_amount": "380.00", "simulate_outcome": "success"},
        headers=owner_headers,
    )
    assert ver.status_code == 200
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
            json={"discount": "0.00"},
            headers=owner_headers,
        ).status_code
        == 409
    )
    paid_meta = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
        json={"customer_name": "Paid Customer", "notes": "Receipt note"},
        headers=owner_headers,
    )
    assert paid_meta.status_code == 200
    assert paid_meta.json()["customer_name"] == "Paid Customer"
    assert paid_meta.json()["notes"] == "Receipt note"
    assert Decimal(paid_meta.json()["total"]) == Decimal("380.00")


def test_invoice_number_collision_retry_and_numeric_overflow_guards(client):
    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)

    first = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    )
    assert first.status_code == 201
    existing_number = first.json()["invoice_number"]

    # Simulate concurrent collision where _generate_invoice_number returns an existing number
    with patch("app.services.pos_service._generate_invoice_number", return_value=existing_number):
        retried = client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={"items": [{"product_id": prod["id"], "qty": 1}]},
            headers=owner_headers,
        )
    assert retried.status_code == 201
    assert retried.json()["invoice_number"] != existing_number

    # Numeric(12, 2) line_total overflow (5,000,000,000.00 * 3 > 9,999,999,999.99) -> 422
    overflow_line = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 3, "unit_price": "5000000000.00"}]},
        headers=owner_headers,
    )
    assert overflow_line.status_code == 422

    # Numeric(12, 2) total overflow with exclusive tax (9,999,999,999.00 + 13% tax) -> 422
    overflow_tax = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "tax_rate": "13.00",
            "items": [{"product_id": prod["id"], "qty": 1, "unit_price": "9999999999.00"}],
        },
        headers=owner_headers,
    )
    assert overflow_tax.status_code == 422


def test_list_invoices_offset_pagination_and_patch_null_fields(client):
    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)
    prod2 = client.post(
        f"/api/v1/stores/{store_id}/products",
        json={"name": "Masala Tea", "unit_price": "120.00", "cost_price": "80.00", "stock_qty": 10},
        headers=owner_headers,
    ).json()

    created_ids: list[str] = []
    for idx in range(3):
        res = client.post(
            f"/api/v1/stores/{store_id}/invoices",
            json={
                "customer_name": f"Customer {idx}",
                "notes": f"Note {idx}",
                "items": [
                    {"product_id": prod["id"], "qty": 1},
                    {"product_id": prod2["id"], "qty": 1},
                ],
            },
            headers=owner_headers,
        )
        assert res.status_code == 201
        created_ids.append(res.json()["id"])

    page1 = client.get(f"/api/v1/stores/{store_id}/invoices?limit=2&offset=0", headers=owner_headers)
    page2 = client.get(f"/api/v1/stores/{store_id}/invoices?limit=2&offset=2", headers=owner_headers)
    assert page1.status_code == 200
    assert page2.status_code == 200
    p1_ids = [row["id"] for row in page1.json()]
    p2_ids = [row["id"] for row in page2.json()]
    assert len(p1_ids) == 2
    assert len(p2_ids) == 1
    assert set(p1_ids).isdisjoint(set(p2_ids))
    assert set(p1_ids) | set(p2_ids) == set(created_ids)

    target_id = created_ids[0]
    # Omitted customer_name and notes must preserve existing values when updating discount
    keep_res = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{target_id}",
        json={"discount": "5.00"},
        headers=owner_headers,
    )
    assert keep_res.status_code == 200
    assert keep_res.json()["customer_name"] == "Customer 0"
    assert keep_res.json()["notes"] == "Note 0"

    # Explicit null clears customer_name and notes
    clear_res = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{target_id}",
        json={"customer_name": None, "notes": None},
        headers=owner_headers,
    )
    assert clear_res.status_code == 200
    assert clear_res.json()["customer_name"] is None
    assert clear_res.json()["notes"] is None

    # Whitespace-only strings also clear to None
    client.patch(
        f"/api/v1/stores/{store_id}/invoices/{target_id}",
        json={"customer_name": "Restored", "notes": "Restored Note"},
        headers=owner_headers,
    )
    ws_res = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{target_id}",
        json={"customer_name": "   ", "notes": "   "},
        headers=owner_headers,
    )
    assert ws_res.status_code == 200
    assert ws_res.json()["customer_name"] is None
    assert ws_res.json()["notes"] is None

    # Explicit null discount is rejected
    null_discount = client.patch(
        f"/api/v1/stores/{store_id}/invoices/{target_id}",
        json={"discount": None},
        headers=owner_headers,
    )
    assert null_discount.status_code == 400


def test_pos_audit_logs_record_real_actor_names_and_no_hardcoded_placeholders(client, db_session):
    """BUG-28: POS/order/payment audit logs record the real authenticated user, not placeholders."""
    import ast
    from pathlib import Path
    from app.models.operations import AuditEvent

    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)

    # 1. Create & finalize via payment verify
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    ).json()
    _pay_and_verify(client, owner_headers, store_id, inv["id"], inv["total"])

    # 2. Edit & return
    assert (
        client.patch(
            f"/api/v1/stores/{store_id}/invoices/{inv['id']}",
            json={"notes": "Updated note"},
            headers=owner_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{inv['id']}/return",
            json={"reason": "Customer return"},
            headers=owner_headers,
        ).status_code
        == 200
    )

    # 3. Draft & cancel-draft
    draft = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    ).json()
    assert (
        client.post(
            f"/api/v1/stores/{store_id}/invoices/{draft['id']}/cancel-draft",
            headers=owner_headers,
        ).status_code
        == 200
    )

    events = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.store_id == uuid.UUID(store_id))
        .all()
    )
    invoice_actions = {e.action: e.actor_name for e in events if e.entity_type == "invoice"}
    assert invoice_actions["invoice.finalize.sale"] == "Owner"
    assert invoice_actions["invoice.edit"] == "Owner"
    assert invoice_actions["invoice.refunded"] == "Owner"
    assert invoice_actions["invoice.cancelled"] == "Owner"

    # Repo-wide AST meta-test: no log_audit() call in backend/app/ may pass hardcoded placeholder actors.
    forbidden_actors = {"POS Cashier", "Staff", "Admin", "User"}
    app_root = Path(__file__).resolve().parents[1] / "app"
    for py_file in app_root.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else None
                )
                if func_name == "log_audit":
                    for kw in node.keywords:
                        if kw.arg == "actor_name" and isinstance(kw.value, ast.Constant):
                            assert kw.value.value not in forbidden_actors, (
                                f"Hardcoded actor_name {kw.value.value!r} in {py_file}:{node.lineno}"
                            )


def test_void_and_return_reverse_payment_status_and_cancel_draft_supports_pending(client, db_session):
    """BUG-29: Void/return marks verified payments as refunded and cancel-draft accepts 'pending'."""
    from app.models.invoice import Invoice
    from app.models.payment import Payment

    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)

    # 1. Paid invoice -> return -> Payment.status becomes 'refunded' (raw_response preserved), /check returns 'refunded'
    inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    ).json()
    init_res = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": inv["id"], "provider": "cash"},
        headers=owner_headers,
    )
    assert init_res.status_code == 201
    payment_id = init_res.json()["id"]
    provider_ref = init_res.json()["provider_ref"]

    verify_res = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        json={"provider_ref": provider_ref, "paid_amount": inv["total"], "simulate_outcome": "success"},
        headers=owner_headers,
    )
    assert verify_res.status_code == 200
    payment_row = db_session.get(Payment, uuid.UUID(payment_id))
    assert payment_row is not None
    raw_before = payment_row.raw_response

    ret_res = client.post(
        f"/api/v1/stores/{store_id}/invoices/{inv['id']}/return",
        json={"reason": "Defective unit"},
        headers=owner_headers,
    )
    assert ret_res.status_code == 200
    assert ret_res.json()["status"] == "refunded"

    db_session.expire_all()
    payment_after = db_session.get(Payment, uuid.UUID(payment_id))
    assert payment_after is not None
    assert payment_after.status == "refunded"
    assert payment_after.raw_response == raw_before

    check_res = client.post(
        f"/api/v1/stores/{store_id}/payments/{payment_id}/check",
        headers=owner_headers,
    )
    assert check_res.status_code == 200
    assert check_res.json()["status"] == "refunded"

    # 2. Paid invoice -> void -> Payment.status becomes 'refunded'
    inv2 = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    ).json()
    init2 = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        json={"invoice_id": inv2["id"], "provider": "cash"},
        headers=owner_headers,
    ).json()
    client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        json={"provider_ref": init2["provider_ref"], "paid_amount": inv2["total"], "simulate_outcome": "success"},
        headers=owner_headers,
    )
    void_res = client.post(
        f"/api/v1/stores/{store_id}/invoices/{inv2['id']}/void",
        headers=owner_headers,
    )
    assert void_res.status_code == 200
    assert void_res.json()["status"] == "cancelled"
    db_session.expire_all()
    assert db_session.get(Payment, uuid.UUID(init2["id"])).status == "refunded"

    # 3. cancel-draft accepts invoice in 'pending' status
    pending_inv = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={"items": [{"product_id": prod["id"], "qty": 1}]},
        headers=owner_headers,
    ).json()
    inv_row = db_session.get(Invoice, uuid.UUID(pending_inv["id"]))
    assert inv_row is not None
    inv_row.status = "pending"
    db_session.commit()

    cancel_res = client.post(
        f"/api/v1/stores/{store_id}/invoices/{pending_inv['id']}/cancel-draft",
        headers=owner_headers,
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"


def test_duplicate_product_preserves_distinct_price_overrides_and_aggregates_identical_prices(client, db_session):
    """BUG-33: Duplicate product_id with different unit_price creates distinct lines; identical price aggregates."""
    owner_headers, _, store_id, prod, _ = _setup_store_product_and_staff(client)
    # prod has unit_price=100.00, stock_qty=10

    # Combined qty exceeds stock (6 + 5 = 11 > 10) -> 409
    over_stock = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "items": [
                {"product_id": prod["id"], "qty": 6, "unit_price": "90.00"},
                {"product_id": prod["id"], "qty": 5},
            ]
        },
        headers=owner_headers,
    )
    assert over_stock.status_code == 409

    # Distinct prices: 2x @ 200.00 (default), 3x @ 80.00 (override), + 1x @ 80.00 (aggregates with 80.00 line -> 4x @ 80.00)
    res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        json={
            "items": [
                {"product_id": prod["id"], "qty": 2},
                {"product_id": prod["id"], "qty": 3, "unit_price": "80.00"},
                {"product_id": prod["id"], "qty": 1, "unit_price": "80.00"},
            ]
        },
        headers=owner_headers,
    )
    assert res.status_code == 201
    data = res.json()
    assert len(data["items"]) == 2
    lines_by_price = {item["unit_price"]: item for item in data["items"]}
    assert lines_by_price["200.00"]["qty"] == 2
    assert lines_by_price["200.00"]["line_total"] == "400.00"
    assert lines_by_price["80.00"]["qty"] == 4
    assert lines_by_price["80.00"]["line_total"] == "320.00"
    assert data["subtotal"] == "720.00"
    assert data["total"] == "720.00"

    # Finalize -> stock goes 10 -> 4 and both StockMovement balance_after values are distinct & accurate (8 then 4)
    _pay_and_verify(client, owner_headers, store_id, data["id"], data["total"])
    products = client.get(f"/api/v1/stores/{store_id}/products", headers=owner_headers).json()
    assert products[0]["stock_qty"] == 4

    movements = (
        db_session.query(StockMovement)
        .filter(StockMovement.reference_id == uuid.UUID(data["id"]), StockMovement.movement_type == "sale")
        .order_by(StockMovement.balance_after.desc())
        .all()
    )
    assert len(movements) == 2
    assert sorted([m.balance_after for m in movements]) == [4, 8]
