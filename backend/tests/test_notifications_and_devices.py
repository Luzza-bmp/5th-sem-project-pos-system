import uuid

from app.models.member import Member
from app.models.operations import NotificationItem


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_and_create_store(client, email: str = "notif-owner@pasaley.np"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Notif Owner", "password": "StrongPassword123"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = _auth_headers(token)

    store_res = client.post(
        "/api/v1/stores",
        headers=headers,
        json={"name": "Notif Mart", "theme_color": "#D81B60", "currency_code": "NPR"},
    )
    assert store_res.status_code == 201
    store_id = store_res.json()["id"]
    return token, headers, store_id


def _create_product(client, headers: dict[str, str], store_id: str, *, sku: str, stock_qty: int = 6, low_stock_threshold: int = 5) -> str:
    res = client.post(
        f"/api/v1/stores/{store_id}/products",
        headers=headers,
        json={
            "name": f"Product {sku}",
            "sku": sku,
            "category": "Groceries",
            "unit_type": "pcs",
            "unit_price": "100.00",
            "cost_price": "70.00",
            "stock_qty": stock_qty,
            "low_stock_threshold": low_stock_threshold,
        },
    )
    assert res.status_code == 201
    return res.json()["id"]


def _checkout(client, headers: dict[str, str], store_id: str, product_id: str, qty: int = 2) -> None:
    inv_res = client.post(
        f"/api/v1/stores/{store_id}/invoices",
        headers=headers,
        json={
            "items": [{"product_id": product_id, "qty": qty}],
            "payment_method": "cash",
        },
    )
    assert inv_res.status_code == 201
    invoice_id = inv_res.json()["id"]
    pay_res = client.post(
        f"/api/v1/stores/{store_id}/payments/initiate",
        headers=headers,
        json={"invoice_id": invoice_id, "provider": "cash"},
    )
    assert pay_res.status_code == 201
    pay = pay_res.json()
    ver_res = client.post(
        f"/api/v1/stores/{store_id}/payments/verify",
        headers=headers,
        json={"provider_ref": pay["provider_ref"], "paid_amount": pay["amount"], "simulate_outcome": "success"},
    )
    assert ver_res.status_code == 200
    assert ver_res.json()["invoice"]["status"] == "paid"


def _update_prefs(
    client,
    headers: dict[str, str],
    store_id: str,
    *,
    transaction_alerts: bool = True,
    stock_alerts: bool = True,
    in_app_enabled: bool = True,
    email_enabled: bool = False,
    sound_enabled: bool = True,
) -> None:
    res = client.put(
        f"/api/v1/stores/{store_id}/notifications/preferences",
        headers=headers,
        json={
            "transaction_alerts": transaction_alerts,
            "stock_alerts": stock_alerts,
            "in_app_enabled": in_app_enabled,
            "email_enabled": email_enabled,
            "sound_enabled": sound_enabled,
        },
    )
    assert res.status_code == 200


def _invite_and_accept_cashier(client, owner_headers: dict[str, str], store_id: str, email: str = "notif-cashier@pasaley.np"):
    inv = client.post(
        f"/api/v1/stores/{store_id}/invites",
        headers=owner_headers,
        json={"email": email, "role": "cashier"},
    )
    assert inv.status_code == 201
    invite_token = inv.json()["invite_token"]

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Notif Cashier", "password": "StrongPassword123"},
    )
    assert reg.status_code == 201
    cashier_token = reg.json()["access_token"]
    cashier_headers = _auth_headers(cashier_token)
    cashier_user_id = reg.json()["user"]["id"]

    acc = client.post(
        "/api/v1/stores/invites/accept",
        headers=cashier_headers,
        json={"token": invite_token},
    )
    assert acc.status_code == 200
    return cashier_headers, cashier_user_id


def test_notification_preferences_enforced_for_solo_owner(client, db_session):
    _, headers, store_id = _register_and_create_store(client)
    store_uuid = uuid.UUID(store_id)
    prod_id = _create_product(client, headers, store_id, sku="NP-1", stock_qty=10, low_stock_threshold=8)

    # 1. Default (no preference row): checkout triggers both transaction and low-stock notifications.
    _checkout(client, headers, store_id, prod_id, qty=3)  # stock -> 7 (<= 8)
    rows = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert sorted(r.category for r in rows) == ["stock", "transaction"]

    # 2. Disable transaction_alerts: checkout suppresses "transaction" row, keeps "stock" row.
    _update_prefs(client, headers, store_id, transaction_alerts=False, stock_alerts=True, in_app_enabled=True)
    _checkout(client, headers, store_id, prod_id, qty=2)  # stock -> 5 (<= 8)
    rows_after_tx_off = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert len(rows_after_tx_off) == 3
    assert sum(1 for r in rows_after_tx_off if r.category == "transaction") == 1
    assert sum(1 for r in rows_after_tx_off if r.category == "stock") == 2

    # 3. Disable stock_alerts: checkout & stock count suppress "stock" rows, keep "transaction" row.
    _update_prefs(client, headers, store_id, transaction_alerts=True, stock_alerts=False, in_app_enabled=True)
    _checkout(client, headers, store_id, prod_id, qty=1)  # stock -> 4 (<= 8)
    sc = client.post(
        f"/api/v1/stores/{store_id}/products/stock-counts",
        headers=headers,
        json={"title": "Count 1", "items": [{"product_id": prod_id, "counted_qty": 2}]},
    )
    assert sc.status_code == 201
    assert client.post(f"/api/v1/stores/{store_id}/products/stock-counts/{sc.json()['id']}/reconcile", headers=headers).status_code == 200

    rows_after_stock_off = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert len(rows_after_stock_off) == 4
    assert sum(1 for r in rows_after_stock_off if r.category == "transaction") == 2
    assert sum(1 for r in rows_after_stock_off if r.category == "stock") == 2

    # 4. Disable in_app_enabled: neither category creates DB rows, and GET /notifications returns [].
    _update_prefs(client, headers, store_id, transaction_alerts=True, stock_alerts=True, in_app_enabled=False)
    _checkout(client, headers, store_id, prod_id, qty=1)  # stock -> 1 (<= 8)
    rows_after_in_app_off = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert len(rows_after_in_app_off) == 4

    listed_when_disabled = client.get(f"/api/v1/stores/{store_id}/notifications", headers=headers)
    assert listed_when_disabled.status_code == 200
    assert listed_when_disabled.json() == []

    # 5. Re-enable preferences: new notifications are created and visible again.
    _update_prefs(client, headers, store_id, transaction_alerts=True, stock_alerts=True, in_app_enabled=True)
    _checkout(client, headers, store_id, prod_id, qty=1)  # stock -> 0 (<= 8)
    rows_after_reenable = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert len(rows_after_reenable) == 6

    listed_after_reenable = client.get(f"/api/v1/stores/{store_id}/notifications", headers=headers)
    assert listed_after_reenable.status_code == 200
    assert len(listed_after_reenable.json()) == 6


def test_notification_preferences_multi_user_store(client, db_session):
    _, owner_headers, store_id = _register_and_create_store(client, email="multi-owner@pasaley.np")
    store_uuid = uuid.UUID(store_id)
    cashier_headers, cashier_user_id = _invite_and_accept_cashier(client, owner_headers, store_id)
    prod_id = _create_product(client, owner_headers, store_id, sku="NP-MULTI", stock_qty=20, low_stock_threshold=2)

    # Owner disables transaction_alerts; cashier keeps defaults (enabled).
    _update_prefs(client, owner_headers, store_id, transaction_alerts=False, stock_alerts=True, in_app_enabled=True)

    # Cashier rings up a sale that triggers both "transaction" and "stock" (stock 20 -> 19? Wait: use qty=19 so stock=1 <= 2).
    _checkout(client, cashier_headers, store_id, prod_id, qty=19)
    rows = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert sorted(r.category for r in rows) == ["stock", "transaction"]

    # Cashier sees both notifications; owner sees only "stock" (selective category filtering).
    cashier_list = client.get(f"/api/v1/stores/{store_id}/notifications", headers=cashier_headers)
    assert cashier_list.status_code == 200
    assert sorted(n["category"] for n in cashier_list.json()) == ["stock", "transaction"]

    owner_list = client.get(f"/api/v1/stores/{store_id}/notifications", headers=owner_headers)
    assert owner_list.status_code == 200
    assert [n["category"] for n in owner_list.json()] == ["stock"]

    # Cashier also disables transaction_alerts -> now ALL active members opted out for "transaction",
    # so next sale (without low-stock trigger, using a second high-stock product) creates 0 rows.
    high_stock_prod_id = _create_product(client, owner_headers, store_id, sku="NP-HIGH", stock_qty=50, low_stock_threshold=2)
    _update_prefs(client, cashier_headers, store_id, transaction_alerts=False, stock_alerts=True, in_app_enabled=True)
    _checkout(client, cashier_headers, store_id, high_stock_prod_id, qty=1)
    rows_after_all_off = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert len(rows_after_all_off) == 2

    # Re-enable cashier's transaction_alerts, then disable the cashier membership:
    # disabled members must not keep store notifications alive when active owner opted out.
    _update_prefs(client, cashier_headers, store_id, transaction_alerts=True, stock_alerts=True, in_app_enabled=True)
    cashier_member = (
        db_session.query(Member)
        .filter(Member.store_id == store_uuid, Member.user_id == uuid.UUID(cashier_user_id))
        .first()
    )
    assert cashier_member is not None
    cashier_member.status = "inactive"
    db_session.commit()

    _checkout(client, owner_headers, store_id, high_stock_prod_id, qty=1)
    rows_after_disable = db_session.query(NotificationItem).filter(NotificationItem.store_id == store_uuid).all()
    assert len(rows_after_disable) == 2


def test_device_registration_and_cloud_checkin_rbac(client):
    _, owner_headers, store_id = _register_and_create_store(client, email="dev-owner@pasaley.np")
    cashier_headers, _ = _invite_and_accept_cashier(client, owner_headers, store_id, email="dev-cashier@pasaley.np")

    # Cashier without devices:manage cannot register or check in
    denied = client.post(
        f"/api/v1/stores/{store_id}/devices",
        headers=cashier_headers,
        json={"device_name": "Counter 1", "device_type": "pos_terminal", "sync_mode": "cloud"},
    )
    assert denied.status_code == 403

    # Owner can register and check in with sync_mode=cloud
    created = client.post(
        f"/api/v1/stores/{store_id}/devices",
        headers=owner_headers,
        json={"device_name": "Counter 1", "device_type": "pos_terminal", "sync_mode": "cloud"},
    )
    assert created.status_code == 201
    device_id = created.json()["id"]

    checked_in = client.post(
        f"/api/v1/stores/{store_id}/devices/{device_id}/sync?sync_mode=cloud",
        headers=owner_headers,
    )
    assert checked_in.status_code == 200
    assert checked_in.json()["sync_mode"] == "cloud"
    assert checked_in.json()["is_online"] is True

    # Offline registration sets is_online=False and logs audit events for both register and sync
    offline_dev = client.post(
        f"/api/v1/stores/{store_id}/devices",
        headers=owner_headers,
        json={"device_name": "Backup Tablet", "device_type": "tablet", "sync_mode": "offline"},
    )
    assert offline_dev.status_code == 201
    assert offline_dev.json()["is_online"] is False

    audit = client.get(f"/api/v1/stores/{store_id}/audit?limit=10", headers=owner_headers)
    assert audit.status_code == 200
    actions = [item["action"] for item in audit.json()["items"]]
    assert "device.register" in actions
    assert "device.sync" in actions


def test_mark_all_notifications_read_is_per_user(client):
    _, owner_headers, store_id = _register_and_create_store(client, email="readall-owner@pasaley.np")
    cashier_headers, _ = _invite_and_accept_cashier(client, owner_headers, store_id, email="readall-cashier@pasaley.np")
    prod_id = _create_product(client, owner_headers, store_id, sku="RA-01", stock_qty=6, low_stock_threshold=5)
    _checkout(client, owner_headers, store_id, prod_id, qty=2)

    owner_before = client.get(f"/api/v1/stores/{store_id}/notifications", headers=owner_headers)
    cashier_before = client.get(f"/api/v1/stores/{store_id}/notifications", headers=cashier_headers)
    assert len(owner_before.json()) == 2
    assert all(not n["is_read"] for n in owner_before.json())
    assert all(not n["is_read"] for n in cashier_before.json())

    mark = client.post(f"/api/v1/stores/{store_id}/notifications/read-all", headers=owner_headers)
    assert mark.status_code == 200

    # Idempotent repeat call
    mark2 = client.post(f"/api/v1/stores/{store_id}/notifications/read-all", headers=owner_headers)
    assert mark2.status_code == 200

    owner_after = client.get(f"/api/v1/stores/{store_id}/notifications", headers=owner_headers)
    cashier_after = client.get(f"/api/v1/stores/{store_id}/notifications", headers=cashier_headers)
    assert all(n["is_read"] for n in owner_after.json())
    assert all(not n["is_read"] for n in cashier_after.json())


def test_mark_all_notifications_read_handles_partial_conflict_on_sqlite(client, db_session):
    from app.models.operations import NotificationRead
    from app.models.user import User

    _, owner_headers, store_id = _register_and_create_store(client, email="readall-partial@pasaley.np")
    prod_id = _create_product(client, owner_headers, store_id, sku="RAP-01", stock_qty=6, low_stock_threshold=5)
    _checkout(client, owner_headers, store_id, prod_id, qty=2)

    notifs = client.get(f"/api/v1/stores/{store_id}/notifications", headers=owner_headers).json()
    assert len(notifs) == 2

    user = db_session.query(User).filter(User.email == "readall-partial@pasaley.np").one()
    db_session.add(
        NotificationRead(
            notification_id=uuid.UUID(notifs[0]["id"]),
            user_id=user.id,
            store_id=uuid.UUID(store_id),
        )
    )
    db_session.commit()

    mark = client.post(f"/api/v1/stores/{store_id}/notifications/read-all", headers=owner_headers)
    assert mark.status_code == 200

    after = client.get(f"/api/v1/stores/{store_id}/notifications", headers=owner_headers).json()
    assert all(n["is_read"] for n in after)


def test_update_notification_preferences_recovers_from_first_insert_race(client, db_session, monkeypatch):
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session
    from app.models.operations import NotificationPreference
    from app.models.user import User

    _, owner_headers, store_id = _register_and_create_store(client, email="pref-race@pasaley.np")
    user = db_session.query(User).filter(User.email == "pref-race@pasaley.np").one()
    store_uuid = uuid.UUID(store_id)

    orig_commit = Session.commit
    simulated = {"done": False}

    def _race_commit(self):
        if not simulated["done"]:
            simulated["done"] = True
            with Session(bind=db_session.get_bind()) as other_session:
                other_session.add(
                    NotificationPreference(
                        store_id=store_uuid,
                        user_id=user.id,
                        transaction_alerts=True,
                        stock_alerts=True,
                        in_app_enabled=True,
                        email_enabled=False,
                        sound_enabled=True,
                    )
                )
                orig_commit(other_session)
            raise IntegrityError("INSERT INTO notification_preferences", {}, Exception("UNIQUE constraint failed"))
        return orig_commit(self)

    monkeypatch.setattr(Session, "commit", _race_commit)
    res = client.put(
        f"/api/v1/stores/{store_id}/notifications/preferences",
        headers=owner_headers,
        json={
            "transaction_alerts": False,
            "stock_alerts": True,
            "in_app_enabled": True,
            "email_enabled": False,
            "sound_enabled": False,
        },
    )
    monkeypatch.setattr(Session, "commit", orig_commit)
    assert res.status_code == 200
    assert res.json()["transaction_alerts"] is False
    assert res.json()["sound_enabled"] is False

    fetched = client.get(f"/api/v1/stores/{store_id}/notifications/preferences", headers=owner_headers)
    assert fetched.status_code == 200
    assert fetched.json()["transaction_alerts"] is False
    assert fetched.json()["sound_enabled"] is False
