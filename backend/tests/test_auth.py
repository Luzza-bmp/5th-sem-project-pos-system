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


def test_httponly_cookie_refresh_rotation_and_logout(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cookie@pasaley.np", "full_name": "Cookie User", "password": "Password123"},
    )
    assert reg.status_code == 201
    set_cookie_header = reg.headers.get("set-cookie", "")
    assert "pasaley_refresh_token=" in set_cookie_header
    assert "httponly" in set_cookie_header.lower()
    assert "samesite=lax" in set_cookie_header.lower()

    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"]
    assert "pasaley_refresh_token=" in refreshed.headers.get("set-cookie", "")

    logged_out = client.post("/api/v1/auth/logout")
    assert logged_out.status_code == 204
    assert "pasaley_refresh_token=" in logged_out.headers.get("set-cookie", "")

    after_logout = client.post("/api/v1/auth/refresh")
    assert after_logout.status_code == 401


def test_verification_code_gating_in_debug_and_production(client, monkeypatch):
    from app.config import Settings

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "verify@pasaley.np", "full_name": "Verify User", "password": "Password123"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    debug_resend = client.post("/api/v1/auth/resend-verification", headers=headers)
    assert debug_resend.status_code == 200
    dev_code = debug_resend.json().get("dev_code")
    assert dev_code is not None and len(dev_code) == 6 and dev_code.isdigit()

    monkeypatch.setattr("app.routes.auth.get_settings", lambda: Settings(debug=False))
    prod_resend = client.post("/api/v1/auth/resend-verification", headers=headers)
    assert prod_resend.status_code == 200
    assert "dev_code" not in prod_resend.json()

    bypass_attempt = client.post("/api/v1/auth/verify-email", headers=headers, json={"code": "123456"})
    assert bypass_attempt.status_code == 400


def test_production_config_rejects_unsafe_defaults():
    import pytest
    from app.config import Settings

    with pytest.raises(ValueError) as exc_info:
        Settings(_env_file=None, app_env="production")
    msg = str(exc_info.value)
    assert "JWT_SECRET_KEY" in msg
    assert "PAYMENT_ALLOW_SANDBOX_SIMULATION" in msg
    assert "DEBUG" in msg

    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            payment_allow_sandbox_simulation=False,
            jwt_secret_key="short",
        )

    valid = Settings(
        _env_file=None,
        app_env="production",
        debug=False,
        payment_allow_sandbox_simulation=False,
        jwt_secret_key="a" * 40,
    )
    assert valid.app_env == "production"
