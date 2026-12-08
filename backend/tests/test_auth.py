def test_register_normalizes_email_and_blocks_duplicates(client):
    r1 = client.post(
        "/api/v1/auth/register",
        json={"email": "  Owner@Pasaley.NP ", "full_name": "Pujan Shrestha", "password": "StrongPassword123"},
    )
    assert r1.status_code == 201
    data = r1.json()
    assert data["user"]["email"] == "owner@pasaley.np"
    assert data["access_token"]

    r2 = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@pasaley.np", "full_name": "Duplicate User", "password": "StrongPassword123"},
    )
    assert r2.status_code == 409


def test_login_rejects_wrong_credentials_and_accepts_valid(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "cashier@pasaley.np", "full_name": "Cashier One", "password": "ValidPassword123"},
    )

    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "cashier@pasaley.np", "password": "WrongPassword"},
    )
    assert bad.status_code == 401

    good = client.post(
        "/api/v1/auth/login",
        json={"email": "CASHIER@PASALEY.NP", "password": "ValidPassword123"},
    )
    assert good.status_code == 200
    body = good.json()
    assert body["user"]["email"] == "cashier@pasaley.np"
    assert body["refresh_token"]
    assert body["expires_in"] > 0
    assert body["user"]["last_login_at"] is not None


def test_signup_alias_and_password_strength(client):
    weak = client.post(
        "/api/v1/auth/signup",
        json={"email": "weak@pasaley.np", "full_name": "Weak User", "password": "onlylowercase"},
    )
    assert weak.status_code == 422

    ok = client.post(
        "/api/v1/auth/signup",
        json={"email": "signup@pasaley.np", "full_name": "Signup User", "password": "StrongPassword123"},
    )
    assert ok.status_code == 201
    data = ok.json()
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["expires_in"] > 0
    assert data["user"]["last_login_at"] is not None


def test_refresh_token_rotation_and_logout_revocation(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "rotate@pasaley.np", "full_name": "Rotate User", "password": "StrongPassword123"},
    )
    assert reg.status_code == 201
    first_refresh = reg.json()["refresh_token"]

    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert rotated.status_code == 200
    second_refresh = rotated.json()["refresh_token"]
    assert second_refresh != first_refresh

    reused = client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert reused.status_code == 401

    logged_out = client.post("/api/v1/auth/logout", json={"refresh_token": second_refresh})
    assert logged_out.status_code == 204

    after_logout = client.post("/api/v1/auth/refresh", json={"refresh_token": second_refresh})
    assert after_logout.status_code == 401


def test_change_password_revokes_refresh_tokens_and_updates_credentials(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pw@pasaley.np", "full_name": "PW User", "password": "OldPassword123"},
    )
    assert reg.status_code == 201
    access_token = reg.json()["access_token"]
    refresh_token = reg.json()["refresh_token"]

    wrong = client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"current_password": "WrongPassword123", "new_password": "NewPassword123"},
    )
    assert wrong.status_code == 401

    changed = client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"current_password": "OldPassword123", "new_password": "NewPassword123"},
    )
    assert changed.status_code == 204

    stale_refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert stale_refresh.status_code == 401

    old_login = client.post(
        "/api/v1/auth/login",
        json={"email": "pw@pasaley.np", "password": "OldPassword123"},
    )
    assert old_login.status_code == 401

    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "pw@pasaley.np", "password": "NewPassword123"},
    )
    assert new_login.status_code == 200
